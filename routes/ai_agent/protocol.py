"""
Pure helpers: parsing agent output, and formatting query results back into the model's context.

No I/O here. No Gemini calls. No Mongo. Easy to unit-test.
"""

import json
import math
import re

from .schema import ALLOWED_COLLECTIONS


# ── Agent envelope parsing ─────────────────────────────────────────────

def _strip_fence(text: str) -> str:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", text)
    if fence:
        return fence.group(1).strip()
    return text


class EnvelopeError(Exception):
    pass


MAX_QUERIES_PER_ROUND = 5
MAX_RESULT_DOCS = 500


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _rows(value) -> bool:
    return (isinstance(value, list) and 0 < len(value) <= MAX_RESULT_DOCS
            and all(isinstance(row, dict) for row in value))


def _validate_final(final: dict) -> None:
    """Only accept payloads that the dashboard can render."""
    if not isinstance(final, dict) or not all(_text(final.get(key)) for key in ("title", "summary")):
        raise EnvelopeError("Expected a title and summary")
    kind = final.get("type")
    if kind == "text":
        return
    if kind not in ("table", "pie_chart", "bar_chart"):
        raise EnvelopeError("Unknown answer format")
    rows = final.get("rows" if kind == "table" else "data")
    if not _rows(rows):
        raise EnvelopeError("Expected non-empty rows")
    if kind == "pie_chart":
        if any(not _text(row.get("name")) or not _number(row.get("value"))
               or row["value"] < 0 for row in rows):
            raise EnvelopeError("Invalid pie slice")
        return
    columns = final.get("columns" if kind == "table" else "bars")
    if not _rows(columns) or not all(_text(c.get("key")) and _text(c.get("label")) for c in columns):
        raise EnvelopeError("Expected labelled series")
    keys = [c["key"] for c in columns]
    if len(set(keys)) != len(keys) or any(key not in row for row in rows for key in keys):
        raise EnvelopeError("Column mismatch")
    if kind == "bar_chart":
        axis = final.get("xKey")
        if not _text(axis) or any(axis not in row or not all(_number(row[k]) for k in keys)
                                  for row in rows):
            raise EnvelopeError("Invalid bar chart data")


def _invalid_number(value: str):
    raise EnvelopeError("Non-finite number")


def parse_agent_envelope(text: str) -> dict:
    """
    Parse agent output into one of:
        {"queries": [{...real query dict...}, ...]}
        {"final": {...}}
        {"give_up": "reason"}

    Raises EnvelopeError on parse / shape failure.
    """
    raw = _strip_fence(text)
    try:
        parsed = json.loads(raw, parse_constant=_invalid_number)
    except (ValueError, RecursionError) as exc:
        raise EnvelopeError(f"agent output is not valid JSON: {exc}")

    if not isinstance(parsed, dict):
        raise EnvelopeError("agent output must be a JSON object")

    keys = set(parsed.keys())
    primary = keys & {"queries", "final", "give_up"}
    if len(primary) != 1 or len(keys) != 1:
        raise EnvelopeError(
            f"envelope must contain exactly one of queries/final/give_up; got {sorted(keys)}"
        )

    if "queries" in parsed:
        qs = parsed["queries"]
        if not isinstance(qs, list) or not 1 <= len(qs) <= MAX_QUERIES_PER_ROUND:
            raise EnvelopeError("Expected one to five queries")

        cleaned = []
        for i, q in enumerate(qs):
            if not isinstance(q, dict):
                raise EnvelopeError(f"queries[{i}] must be an object")

            intent = q.get("intent")
            if not _text(intent):
                raise EnvelopeError(f"queries[{i}].intent is required")

            collection = q.get("collection")
            if not isinstance(collection, str) or collection not in ALLOWED_COLLECTIONS:
                raise EnvelopeError(
                    f"queries[{i}].collection must be one of {sorted(ALLOWED_COLLECTIONS)}"
                )

            op = q.get("op")
            if op not in ("find", "aggregate"):
                raise EnvelopeError(f"queries[{i}].op must be 'find' or 'aggregate'")

            cleaned_query = {
                "intent": intent,
                "collection": collection,
                "op": op,
            }

            if op == "find":
                filt = q.get("filter", {})
                if filt is None:
                    filt = {}
                if not isinstance(filt, dict):
                    raise EnvelopeError(f"queries[{i}].filter must be an object")
                cleaned_query["filter"] = filt

                proj = q.get("projection")
                if proj is not None:
                    if not isinstance(proj, dict):
                        raise EnvelopeError(f"queries[{i}].projection must be an object")
                    cleaned_query["projection"] = proj

                sort = q.get("sort")
                if sort is not None:
                    if not isinstance(sort, dict):
                        raise EnvelopeError(f"queries[{i}].sort must be an object")
                    cleaned_query["sort"] = sort

                limit = q.get("limit")
                if limit is not None:
                    if type(limit) is not int or limit < 1:
                        raise EnvelopeError(f"queries[{i}].limit must be a positive integer")
                    cleaned_query["limit"] = min(limit, MAX_RESULT_DOCS)

            else:
                pipeline = q.get("pipeline")
                if not isinstance(pipeline, list) or not pipeline:
                    raise EnvelopeError(f"queries[{i}].pipeline must be a non-empty list")
                cleaned_query["pipeline"] = pipeline

            cleaned.append(cleaned_query)

        return {"queries": cleaned}

    if "final" in parsed:
        final = parsed["final"]
        _validate_final(final)
        return {"final": final}

    if not _text(parsed["give_up"]):
        raise EnvelopeError("Missing explanation")
    return {"give_up": parsed["give_up"].strip()}


# ── Feeding results back to the model ─────────────────────────────────

def _truncate_json(obj, char_budget: int = 4000) -> str:
    text = json.dumps(obj, default=str, ensure_ascii=False)
    if len(text) <= char_budget:
        return text
    return text[:char_budget] + f"... (truncated; full length {len(text)} chars)"


def format_query_result_block(idx: int, result_entry: dict) -> str:
    """
    Single block per query. `result_entry` shape:
        {"intent": str, "real": dict|None, "outcome": {"ok": bool, "data": [...] | "error": str}}
    """
    intent = result_entry.get("intent", "")
    real = result_entry.get("real")
    outcome = result_entry.get("outcome", {})

    if outcome.get("ok"):
        data = outcome.get("data", [])
        outcome_line = f"outcome: ok, {len(data)} docs"
        if outcome.get("truncated"):
            outcome_line += " (truncated, use an aggregate for totals)"
        data_line = "data: " + _truncate_json(data)
    else:
        outcome_line = f"outcome: error: {outcome.get('error', 'unknown')}"
        data_line = "data: (none)"

    real_line = "executed: " + _truncate_json(real if real else {"error": "no query produced"}, char_budget=1000)

    return (
        f"[{idx}] intent: {intent}\n"
        f"    {real_line}\n"
        f"    {outcome_line}\n"
        f"    {data_line}"
    )


def format_query_result_message_batch(results: list) -> str:
    """Combines per-query blocks into one user-turn payload."""
    if not results:
        return "QUERY RESULTS\n(none)"
    blocks = [format_query_result_block(i + 1, r) for i, r in enumerate(results)]
    return "QUERY RESULTS\n" + "\n\n".join(blocks)
