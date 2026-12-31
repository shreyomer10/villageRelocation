"""Run the analytics assistant for one chat request."""

from concurrent.futures import ThreadPoolExecutor

from google.genai import types

from .agent import call_agent
from .protocol import EnvelopeError, format_query_result_message_batch
from .query import execute_query

MAX_QUERY_ROUNDS = 4


def _run_query_batch(db, queries: list) -> list[dict]:
    """Keep independent reads in request order even when they finish out of order."""
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        outcomes = pool.map(lambda query: execute_query(db, query), queries)
        return [
            {"intent": query["intent"], "real": query, "outcome": outcome}
            for query, outcome in zip(queries, outcomes)
        ]


def _content(role: str, text: str) -> types.Content:
    return types.Content(role=role, parts=[types.Part(text=text)])


def _history_entry(entry: dict) -> dict:
    """Save counts and diagnostics without copying the source rows."""
    result = entry["outcome"]
    summary = {key: value for key, value in result.items() if key != "data"}
    summary["rowCount"] = len(result.get("data", []))
    return {**entry, "outcome": summary}


def _unanswered(reason: str) -> dict:
    return {"type": "text", "title": "Couldn't answer", "summary": reason}


def run_conversation(client, model: str, history_messages: list, user_prompt: str, db) -> tuple[dict, list]:
    """Run up to four read batches. Always let the model observe the last result."""
    contents = [
        _content("model" if item["role"] == "assistant" else "user", item["content"][:4000])
        for item in history_messages
    ]
    contents.append(_content("user", user_prompt))
    trace = []
    for turn in range(MAX_QUERY_ROUNDS + 1):
        try:
            envelope, raw_text = call_agent(client, model, contents)
        except EnvelopeError:
            return _unanswered("The response format was invalid. Please rephrase the question."), trace
        if "final" in envelope:
            return envelope["final"], trace
        if "give_up" in envelope:
            return _unanswered(envelope["give_up"]), trace
        if turn == MAX_QUERY_ROUNDS:
            break

        results = _run_query_batch(db, envelope["queries"])
        trace.extend(_history_entry(entry) for entry in results)
        observation = format_query_result_message_batch(results)
        if turn + 1 == MAX_QUERY_ROUNDS:
            observation += "\nNo reads remain. Return final or give_up now."
        contents.extend([_content("model", raw_text), _content("user", observation)])

    return _unanswered("The query limit was reached. Please narrow the question."), trace
