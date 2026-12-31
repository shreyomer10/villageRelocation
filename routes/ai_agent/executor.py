"""Run the analytics assistant for one chat request."""

from concurrent.futures import ThreadPoolExecutor

from google.genai import types

from config import db

from .agent import call_agent
from .protocol import EnvelopeError, format_query_result_message_batch
from .query import execute_query
from .sessions import _message_to_content

MAX_OUTER_ROUNDS = 4


def _run_query_batch(queries: list) -> list[dict]:
    """Keep independent reads in request order even when they finish out of order."""
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        outcomes = pool.map(lambda query: execute_query(db, query), queries)
        return [
            {"intent": query["intent"], "real": query, "outcome": outcome}
            for query, outcome in zip(queries, outcomes)
        ]


def _to_contents(history_messages: list, user_prompt: str) -> list:
    """Convert clean DB history + the new user prompt into Gemini Content list."""
    contents = [_message_to_content(m) for m in history_messages]
    contents.append(
        types.Content(role="user", parts=[types.Part(text=user_prompt)])
    )
    return contents


def run_conversation(
    client,
    model: str,
    history_messages: list,
    user_prompt: str,
) -> tuple[dict, list]:
    """
    Args:
        history_messages: list of clean prior turns (each {"role","content"}).
                          Trace fields, if present, are ignored for Gemini context.
        user_prompt:      the new user message text.

    Returns:
        (final_payload, trace)

        final_payload — dict matching one of the bar_chart / pie_chart / table /
                        text schemas. Has additional fields appended by the
                        caller (assistantText, sessionId, sessionTitle).
        trace         — list of query trace entries.
    """
    contents = _to_contents(history_messages, user_prompt)
    trace: list = []

    try:
        for _ in range(MAX_OUTER_ROUNDS):
            try:
                envelope, raw_text = call_agent(client, model, contents)
            except EnvelopeError as exc:
                return (
                    {
                        "type": "text",
                        "title": "Answer",
                        "summary": f"(agent produced unparseable output: {exc})",
                    },
                    trace,
                )

            if "final" in envelope:
                return envelope["final"], trace

            if "give_up" in envelope:
                return (
                    {
                        "type": "text",
                        "title": "Couldn't answer",
                        "summary": envelope["give_up"],
                    },
                    trace,
                )

            queries = envelope["queries"]
            results = _run_query_batch(queries)
            for entry in results:
                result = entry["outcome"]
                # Keep counts and diagnostics, not full source rows, in chat history.
                summary = {k: v for k, v in result.items() if k != "data"}
                summary["rowCount"] = len(result.get("data", []))
                trace.append({**entry, "outcome": summary})

            contents.append(
                types.Content(role="model", parts=[types.Part(text=raw_text)])
            )
            contents.append(
                types.Content(role="user", parts=[types.Part(text=format_query_result_message_batch(results))])
            )
    except Exception as exc:
        return (
            {
                "type": "text",
                "title": "AI execution failed",
                "summary": f"Internal execution failed: {type(exc).__name__}: {exc}",
            },
            trace,
        )

    return (
        {
            "type": "text",
            "title": "Couldn't converge",
            "summary": "I asked too many follow-up rounds without arriving at an answer. Please rephrase or narrow the question.",
        },
        trace,
    )
