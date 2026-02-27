"""Minimal HTTP server for the BI agent demo (no external deps)."""
from __future__ import annotations

import json
import os
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

# In-memory session store (per-process)
SESSIONS: dict[str, list[dict[str, str]]] = {}
SESSION_STATE: dict[str, dict[str, Any]] = {}
SCHEMA_CACHE: dict[str, Any] | None = None


def _col_title_map(schema: dict[str, Any], board_key: str) -> dict[str, str]:
    return {c["id"]: c["title"] for c in schema[board_key]["columns"]}

from config import DEAL_BOARD_ID, WORK_BOARD_ID, MONDAY_API_TOKEN  # noqa: E402
from monday_client import MondayClient  # noqa: E402
from openai_client import OpenAIClient, extract_output_text  # noqa: E402


def _json_response(handler: SimpleHTTPRequestHandler, code: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _get_schema(client: MondayClient) -> dict[str, Any]:
    global SCHEMA_CACHE
    if SCHEMA_CACHE is not None:
        return SCHEMA_CACHE
    deal_cols = client.get_board_columns(DEAL_BOARD_ID)
    work_cols = client.get_board_columns(WORK_BOARD_ID)
    SCHEMA_CACHE = {
        "deal_board": {
            "id": DEAL_BOARD_ID,
            "columns": [{"id": c["id"], "title": c["title"], "type": c["type"]} for c in deal_cols],
        },
        "work_board": {
            "id": WORK_BOARD_ID,
            "columns": [{"id": c["id"], "title": c["title"], "type": c["type"]} for c in work_cols],
        },
    }
    return SCHEMA_CACHE


def _quality_report(rows: list[dict[str, Any]], title_map: dict[str, str]) -> dict[str, Any]:
    if not rows:
        return {"total_rows": 0, "missing_by_column": {}}
    total = len(rows)
    missing: dict[str, int] = {}
    for row in rows:
        for key, val in row.items():
            if key in ("id", "name"):
                continue
            if val is None or val == "":
                missing[key] = missing.get(key, 0) + 1
    # map ids to titles
    missing_by_title = {title_map.get(k, k): v for k, v in missing.items()}
    return {"total_rows": total, "missing_by_column": missing_by_title}


def _fetch_raw_board_data(
    client: MondayClient,
    schema: dict[str, Any],
    board_key: str,
    trace: list[str],
    limit_rows: int = 200,
) -> dict[str, Any]:
    board_id = schema[board_key]["id"]
    trace.append(f"[tool] Fetching raw board data ({board_key}, board_id={board_id})")
    trace.append(f"[trace] GraphQL: items_page ({board_key})")
    items = client.fetch_all_items(board_id)
    trace.append(f"[tool] Retrieved {len(items)} items from {board_key}")
    # normalize
    from normalize import normalize_item

    rows = [normalize_item(i) for i in items]
    title_map = _col_title_map(schema, board_key)
    report = _quality_report(rows, title_map)
    # truncate for LLM
    truncated = rows[:limit_rows]
    if len(rows) > limit_rows:
        trace.append(f"[filter] Truncated {board_key} rows to {limit_rows} for LLM")
    return {
        "board_key": board_key,
        "board_id": board_id,
        "rows": truncated,
        "quality_report": report,
        "title_map": title_map,
    }




def _list_columns(schema: dict[str, Any]) -> dict[str, Any]:
    deal_cols = [f"{c['title']} ({c['type']})" for c in schema["deal_board"]["columns"]]
    work_cols = [f"{c['title']} ({c['type']})" for c in schema["work_board"]["columns"]]
    return {
        "title": "Available data columns",
        "lines": [
            "Deals board columns:",
            *[f"- {c}" for c in deal_cols],
            "Work orders board columns:",
            *[f"- {c}" for c in work_cols],
        ],
    }


def _llm_route(
    question: str, trace: list[str], schema: dict[str, Any], history: list[dict[str, str]]
) -> dict[str, Any]:
    trace.append("[tool] Calling LLM router")
    client = OpenAIClient()
    deal_titles = [c["title"] for c in schema["deal_board"]["columns"]]
    work_titles = [c["title"] for c in schema["work_board"]["columns"]]
    payload = {
        "model": os.environ.get("OPENAI_MODEL", "gpt-4.1-mini"),
        "input": [
            {
                "role": "system",
                "content": (
                    "You are a routing agent for a Monday.com BI assistant. "
                    "Available columns for Deals: "
                    f"{deal_titles}. "
                    "Available columns for Work Orders: "
                    f"{work_titles}. "
                    "Return JSON with keys: route_type, route, clarification, pending_action, plan, boards. "
                    "route_type must be one of: execute, clarify, plan. "
                    "route is the tool to run when route_type=execute. "
                    "pending_action is the tool to run after user confirms a clarification. "
                    "plan is a list of steps when route_type=plan, each step has action and boards. "
                    "boards is a list of board keys to fetch: deal_board, work_board. "
                    "Tools: list_columns, analyst. "
                    "Prefer route_type=execute with route=analyst for most analytical questions. "
                    "Only use list_columns when the user explicitly asks about columns/fields/schema. "
                    "If ambiguous, set route_type='clarify' and provide a short clarification question."
                ),
            },
            *history,
            {"role": "user", "content": question},
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "route_decision",
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "route_type": {"type": "string", "enum": ["execute", "clarify", "plan"]},
                        "route": {
                            "type": ["string", "null"],
                            "enum": [
                                "list_columns",
                                "analyst",
                                None,
                            ],
                        },
                        "clarification": {"type": ["string", "null"]},
                        "pending_action": {"type": ["string", "null"]},
                        "boards": {
                            "type": ["array", "null"],
                            "items": {"type": "string", "enum": ["deal_board", "work_board"]},
                        },
                        "plan": {
                            "type": ["array", "null"],
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "action": {"type": "string", "enum": ["fetch_board", "analyze"]},
                                    "boards": {
                                        "type": "array",
                                        "items": {"type": "string", "enum": ["deal_board", "work_board"]},
                                    },
                                },
                                "required": ["action", "boards"],
                            },
                        },
                    },
                    "required": ["route_type", "route", "clarification", "pending_action", "plan", "boards"],
                },
                "strict": True,
            }
        },
    }
    resp = client.create_response(payload)
    text = extract_output_text(resp)
    try:
        data = json.loads(text)
    except Exception:
        data = {"route": route_question(question), "clarification": None}
    return data


def _llm_answer(
    question: str, title: str, lines: list[str], trace: list[str], history: list[dict[str, str]]
) -> str:
    trace.append("[tool] Calling LLM summarizer")
    client = OpenAIClient()
    payload = {
        "model": os.environ.get("OPENAI_MODEL", "gpt-4.1-mini"),
        "input": [
            {
                "role": "system",
                "content": (
                    "You are a BI assistant. Summarize the findings clearly, "
                    "mention missing data caveats if present in the lines. "
                    "Keep it concise and actionable."
                ),
            },
            *history,
            {
                "role": "user",
                "content": (
                    f"Question: {question}\n"
                    f"Result Title: {title}\n"
                    f"Result Lines:\n- " + "\n- ".join(lines)
                ),
            },
        ],
    }
    resp = client.create_response(payload)
    return extract_output_text(resp)


def _llm_analyst(question: str, datasets: list[dict[str, Any]], history: list[dict[str, str]], trace: list[str]) -> dict[str, Any]:
    trace.append("[tool] Calling LLM analyst")
    client = OpenAIClient()
    # Prepare compact payload
    compact = []
    for ds in datasets:
        compact.append(
            {
                "board": ds["board_key"],
                "board_id": ds["board_id"],
                "columns": ds["title_map"],
                "quality_report": ds["quality_report"],
                "rows": ds["rows"],
            }
        )
    payload = {
        "model": os.environ.get("OPENAI_MODEL", "gpt-4.1-mini"),
        "input": [
            {
                "role": "system",
                "content": (
                    "You are a BI analyst. Use the provided data to answer the question. "
                    "Return JSON with: summary (string), columns (array of strings), rows (array of arrays), "
                    "caveats (array of strings). "
                    "Be explicit about data quality issues from the quality_report. "
                    "If data is missing or truncated, add to caveats."
                ),
            },
            *history,
            {"role": "user", "content": f"Question: {question}\nData: {json.dumps(compact)[:120000]}"},
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "analysis_output",
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "summary": {"type": "string"},
                        "columns": {"type": "array", "items": {"type": "string"}},
                        "rows": {"type": "array", "items": {"type": "array", "items": {"type": ["string", "number"]}}},
                        "caveats": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["summary", "columns", "rows", "caveats"],
                },
                "strict": True,
            }
        },
    }
    resp = client.create_response(payload)
    text = extract_output_text(resp)
    try:
        return json.loads(text)
    except Exception:
        return {"summary": text or "Analysis complete.", "columns": [], "rows": [], "caveats": []}


def _filter_lines(lines: list[str]) -> tuple[list[str], list[str]]:
    filtered: list[str] = []
    logs: list[str] = []
    for line in lines:
        if not line or line.strip() == "":
            logs.append("[filter] Removed empty line")
            continue
        if "unknown" in line.lower():
            logs.append(f"[filter] Kept line with unknown: {line}")
        filtered.append(line)
    return filtered, logs


def _is_affirmative(text: str) -> bool:
    return text.strip().lower() in {"yes", "y", "yeah", "yep", "sure", "correct", "right", "ok", "okay"}


def _is_negative(text: str) -> bool:
    return text.strip().lower() in {"no", "n", "nope", "nah"}


def _wants_schema(question: str) -> bool:
    q = question.lower()
    return any(
        kw in q
        for kw in (
            "columns",
            "column",
            "fields",
            "schema",
            "data available",
            "what data do we have",
            "what kind of data",
            "list columns",
        )
    )


def _has_quantifier(question: str) -> bool:
    q = question.lower()
    return any(
        kw in q
        for kw in (
            "how many",
            "count",
            "total",
            "sum",
            "average",
            "avg",
            "max",
            "min",
            "top",
            "highest",
            "lowest",
        )
    )


def _needs_time_range(question: str) -> bool:
    q = question.lower()
    # force clarification for relative time phrases
    return any(kw in q for kw in ("this quarter", "this month", "this year", "last quarter", "last month", "last year"))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/query":
            _json_response(self, 404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8") if length else "{}"
            payload = json.loads(body)
            question = str(payload.get("question", "")).strip()
            if not question:
                _json_response(self, 400, {"error": "Question is required"})
                return

            trace: list[str] = []
            session_id = str(payload.get("session_id") or "default")
            history = SESSIONS.get(session_id, [])[-8:]
            state = SESSION_STATE.setdefault(session_id, {})

            # Handle pending clarification
            pending = state.get("pending_clarification")
            if pending:
                if _is_negative(question):
                    clarification = "What specifically do you want to know about the data (e.g., columns, sectors, dates, amounts)?"
                    SESSIONS.setdefault(session_id, []).append({"role": "assistant", "content": clarification})
                    state.pop("pending_clarification", None)
                    _json_response(
                        self,
                        200,
                        {"title": "Clarification", "answer": clarification, "lines": [], "trace": trace, "logs": []},
                    )
                    return
                # treat any non-negative reply as clarification content
                pending_action = state.get("pending_action")
                pending_question = state.get("pending_question") or ""
                state.pop("pending_clarification", None)
                state.pop("pending_action", None)
                state.pop("pending_question", None)
                if pending_action == "list_columns":
                    client = MondayClient(MONDAY_API_TOKEN)
                    schema = _get_schema(client)
                    result = _list_columns(schema)
                    filtered_lines, filter_logs = _filter_lines(result["lines"])
                    answer = "Here are the available columns for each board."
                    SESSIONS.setdefault(session_id, []).append({"role": "user", "content": question})
                    SESSIONS.setdefault(session_id, []).append({"role": "assistant", "content": answer})
                    _json_response(
                        self,
                        200,
                        {
                            "title": result["title"],
                            "answer": answer,
                            "lines": filtered_lines,
                            "trace": trace,
                            "logs": filter_logs,
                        },
                    )
                    return
                if pending_action == "analyst":
                    client = MondayClient(MONDAY_API_TOKEN)
                    schema = _get_schema(client)
                    datasets = []
                    target_boards = ["deal_board", "work_board"]
                    for bk in target_boards:
                        datasets.append(_fetch_raw_board_data(client, schema, bk, trace))
                    follow_q = f"{pending_question}\nClarification: {question}"
                    answer = _llm_analyst(follow_q, datasets, history, trace)
                    SESSIONS.setdefault(session_id, []).append({"role": "user", "content": question})
                    SESSIONS.setdefault(session_id, []).append(
                        {"role": "assistant", "content": answer.get("summary", "")}
                    )
                    _json_response(
                        self,
                        200,
                        {
                            "title": "Analysis",
                            "answer": answer.get("summary", ""),
                            "columns": answer.get("columns", []),
                            "rows": answer.get("rows", []),
                            "caveats": answer.get("caveats", []),
                            "trace": trace,
                            "logs": [],
                        },
                    )
                    return
            # LLM router
            try:
                client = MondayClient(MONDAY_API_TOKEN)
                schema = _get_schema(client)
                # Fast-path: schema questions should list columns, quantifier questions should analyze
                if _wants_schema(question):
                    route_info = {
                        "route_type": "execute",
                        "route": "list_columns",
                        "clarification": None,
                        "pending_action": None,
                        "plan": None,
                        "boards": None,
                    }
                    trace.append("[trace] Fast-path: list_columns")
                elif _has_quantifier(question):
                    route_info = {
                        "route_type": "execute",
                        "route": "analyst",
                        "clarification": None,
                        "pending_action": None,
                        "plan": None,
                        "boards": ["deal_board", "work_board"],
                    }
                    trace.append("[trace] Fast-path: analyst")
                else:
                    route_info = _llm_route(question, trace, schema, history)
                if _needs_time_range(question):
                    route_info = {
                        "route_type": "clarify",
                        "route": None,
                        "clarification": "Which time range should I use? (e.g., Q1 2026 or Jan 1–Mar 31, 2026)",
                        "pending_action": "analyst",
                        "plan": None,
                        "boards": ["deal_board", "work_board"],
                    }
                    trace.append("[trace] Time-range clarification requested")
                route_type = route_info.get("route_type")
                route = route_info.get("route")
                clarification = route_info.get("clarification")
                pending_action = route_info.get("pending_action")
                plan = route_info.get("plan")
                boards = route_info.get("boards") or []
                if not route_type:
                    route_type = "execute"
                if not route:
                    route = "analyst"
            except Exception as exc:
                trace.append(f"[trace] LLM router failed: {exc}")
                route_type = "execute"
                route = "analyst"
                clarification = None
                pending_action = None
                plan = None
                boards = []

            if route_type == "clarify" and clarification:
                SESSIONS.setdefault(session_id, []).append({"role": "assistant", "content": clarification})
                state["pending_clarification"] = True
                state["pending_action"] = pending_action
                state["pending_question"] = question
                _json_response(
                    self,
                    200,
                    {"title": "Clarification", "answer": clarification, "lines": [], "trace": trace, "logs": []},
                )
                return

            # plan execution (cross-board or multi-step)
            if route_type == "plan" and plan:
                datasets: list[dict[str, Any]] = []
                for step in plan:
                    action = step.get("action")
                    step_boards = step.get("boards") or []
                    if action == "fetch_board":
                        for bk in step_boards:
                            datasets.append(_fetch_raw_board_data(client, schema, bk, trace))
                analysis = _llm_analyst(question, datasets, history, trace)
                SESSIONS.setdefault(session_id, []).append({"role": "user", "content": question})
                SESSIONS.setdefault(session_id, []).append({"role": "assistant", "content": analysis.get("summary", "")})
                _json_response(
                    self,
                    200,
                    {
                        "title": "Analysis",
                        "answer": analysis.get("summary", ""),
                        "columns": analysis.get("columns", []),
                        "rows": analysis.get("rows", []),
                        "caveats": analysis.get("caveats", []),
                        "trace": trace,
                        "logs": [],
                    },
                )
                return

            # execute tool
            if route == "list_columns":
                result = _list_columns(schema)
                filtered_lines, filter_logs = _filter_lines(result["lines"])
                answer = "Here are the available columns for each board."
                _json_response(
                    self,
                    200,
                    {
                        "title": result["title"],
                        "answer": answer,
                        "lines": filtered_lines,
                        "trace": trace,
                        "logs": filter_logs,
                    },
                )
                return

            if route == "analyst":
                datasets = []
                target_boards = boards or ["deal_board", "work_board"]
                for bk in target_boards:
                    datasets.append(_fetch_raw_board_data(client, schema, bk, trace))
                analysis = _llm_analyst(question, datasets, history, trace)
                SESSIONS.setdefault(session_id, []).append({"role": "user", "content": question})
                SESSIONS.setdefault(session_id, []).append({"role": "assistant", "content": analysis.get("summary", "")})
                _json_response(
                    self,
                    200,
                    {
                        "title": "Analysis",
                        "answer": analysis.get("summary", ""),
                        "columns": analysis.get("columns", []),
                        "rows": analysis.get("rows", []),
                        "caveats": analysis.get("caveats", []),
                        "trace": trace,
                        "logs": [],
                    },
                )
                return
            
            # Fallback: use analyst
            datasets = []
            target_boards = boards or ["deal_board", "work_board"]
            for bk in target_boards:
                datasets.append(_fetch_raw_board_data(client, schema, bk, trace))
            analysis = _llm_analyst(question, datasets, history, trace)
            SESSIONS.setdefault(session_id, []).append({"role": "user", "content": question})
            SESSIONS.setdefault(session_id, []).append({"role": "assistant", "content": analysis.get("summary", "")})
            _json_response(
                self,
                200,
                {
                    "title": "Analysis",
                    "answer": analysis.get("summary", ""),
                    "columns": analysis.get("columns", []),
                    "rows": analysis.get("rows", []),
                    "caveats": analysis.get("caveats", []),
                    "trace": trace,
                    "logs": [],
                },
            )
        except Exception as exc:
            _json_response(self, 500, {"error": str(exc)})


def main() -> int:
    port = int(os.environ.get("PORT", "8000"))
    server = HTTPServer(("0.0.0.0", port), Handler)
    print(f"Serving on http://localhost:{port}")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
