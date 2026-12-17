"""Tool registry: name, description, argument schema and implementation of every tool.

GET /tools is generated from this, and check_args() validates calls against the
same schemas, so what the model reads and what the server accepts never drift apart.
"""
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

from . import tools
from .errors import ToolError


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    fn: Callable[..., dict]


def schema(properties: dict, required: tuple = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


STUDENT_ID = {"type": "string", "description": "Student id such as 'ST001', from list_students."}
DATE = {"type": "string", "format": "date", "description": "Date as YYYY-MM-DD."}

_TOOL_LIST = [
    Tool("list_students", "The students this caller can act for, optionally filtered by name.",
         schema({"name": {"type": "string", "description": "Part of a student's name."}}),
         tools.list_students),
    Tool("get_roadmap", "Goals and milestones for a student.",
         schema({"student_id": STUDENT_ID}), tools.get_roadmap),
    Tool("list_sessions", "A student's sessions, earliest first.",
         schema({"student_id": STUDENT_ID,
                 "status": {"type": "string", "enum": ["upcoming", "past"],
                            "description": "Omit for all sessions."}}),
         tools.list_sessions),
    Tool("get_progress", "A student's progress entries in a date range, earliest first.",
         schema({"student_id": STUDENT_ID, "from": DATE, "to": DATE}), tools.get_progress),
    Tool("search_faqs", "Programme FAQ entries that answer a question.",
         schema({"query": {"type": "string", "minLength": 1, "description": "The user's question."}},
                required=("query",)),
         tools.search_faqs),
    Tool("reschedule_session", "Move one upcoming session to a new time.",
         schema({"session_id": {"type": "string", "description": "Session id such as 'S005', from list_sessions."},
                 "new_datetime": {"type": "string", "format": "date-time",
                                  "description": "New start, ISO 8601 with offset, e.g. 2026-12-28T17:30:00+05:30."}},
                required=("session_id", "new_datetime")),
         tools.reschedule_session),
    Tool("escalate_to_coach", "Create a task for the student's coach.",
         schema({"student_id": STUDENT_ID,
                 "reason": {"type": "string", "minLength": 1, "maxLength": 100,
                            "description": "Short label, e.g. mentor_change, scheduling, wellbeing, complaint, other."},
                 "summary": {"type": "string", "minLength": 1, "maxLength": 2000,
                             "description": "What the coach needs to know, in full sentences."}},
                required=("student_id", "reason", "summary")),
         tools.escalate_to_coach),
    Tool("log_feedback", "Record feedback or a complaint about the programme.",
         schema({"student_id": STUDENT_ID,
                 "text": {"type": "string", "minLength": 1, "maxLength": 2000,
                          "description": "The feedback in the user's words."}},
                required=("student_id", "text")),
         tools.log_feedback),
]
TOOLS: dict[str, Tool] = {t.name: t for t in _TOOL_LIST}


def describe() -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in TOOLS.values()]


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def check_args(tool: Tool, args: dict) -> dict:
    """Validate args against the tool's schema. Null counts as omitted. Returns clean args."""
    props = tool.input_schema["properties"]
    unknown = sorted(set(args) - set(props))
    if unknown:
        raise ToolError("invalid_request",
                        f"Unknown argument(s) for {tool.name}: {', '.join(unknown)}. "
                        f"Allowed: {', '.join(props) or 'none'}.")
    clean = {}
    for key, rule in props.items():
        value = args.get(key)
        if isinstance(value, str):
            value = value.strip()
        if value is None or (value == "" and rule.get("minLength", 0) == 0):
            if key in tool.input_schema["required"]:
                raise ToolError("invalid_request", f"{key} is required.")
            continue
        if not isinstance(value, str):
            raise ToolError("invalid_request", f"{key} must be a string.")
        if len(value) < rule.get("minLength", 0):
            raise ToolError("invalid_request", f"{key} must not be empty.")
        if len(value) > rule.get("maxLength", 10_000):
            raise ToolError("invalid_request", f"{key} is too long (at most {rule['maxLength']} characters).")
        if "enum" in rule and value not in rule["enum"]:
            raise ToolError("invalid_request", f"{key} must be one of: {', '.join(rule['enum'])}.")
        if rule.get("format") == "date":
            try:
                if not _DATE.fullmatch(value):
                    raise ValueError
                value = date.fromisoformat(value)
            except ValueError:
                raise ToolError("invalid_request", f"{key} must be a real date written as YYYY-MM-DD.")
        clean[key] = value
    return clean
