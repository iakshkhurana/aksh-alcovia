"""Who may see or act for which student. The only place access rules live.

caller_id and role arrive from the logged-in app. They are matched exactly:
an id that is not on file for that role is refused, never guessed at.
Ids inside args come from the model, so they are normalised ('st001' -> 'ST001')
and then checked against the caller's allowed students.
"""
from dataclasses import dataclass

from . import store
from .errors import ToolError

ROLE_TABLES = {"teen": "students", "parent": "parents", "coach": "coaches"}


@dataclass(frozen=True)
class Caller:
    id: str
    role: str


def identify(caller_id, role) -> Caller:
    if not isinstance(role, str) or role not in ROLE_TABLES:
        raise ToolError("forbidden", "role must be 'teen', 'parent' or 'coach'.")
    if not isinstance(caller_id, str) or caller_id not in store.DB[ROLE_TABLES[role]]:
        raise ToolError("forbidden", f"The caller is not a known {role}.")
    return Caller(caller_id, role)


def allowed_students(caller: Caller) -> list[str]:
    """Student ids this caller may see and act for, sorted."""
    if caller.role == "teen":
        return [caller.id]
    table = store.DB[ROLE_TABLES[caller.role]]
    return sorted(table[caller.id]["student_ids"])


def resolve_student(caller: Caller, student_id) -> str:
    """The student id to use, or a ToolError saying why the caller cannot have it.

    Omitted student_id means "my student" when the caller has exactly one.
    """
    allowed = allowed_students(caller)
    if student_id is None or student_id == "":
        if len(allowed) == 1:
            return allowed[0]
        raise ToolError("needs_clarification",
                        "You can act for more than one student. Ask the user which one, "
                        "then pass its student_id (list_students shows them).")
    if not isinstance(student_id, str):
        raise ToolError("invalid_request", "student_id must be a string such as 'ST001'.")
    sid = student_id.strip().upper()
    if sid not in store.DB["students"]:
        raise ToolError("not_found", f"There is no student with id '{sid}'. Use list_students to find the right id.")
    if sid not in allowed:
        raise ToolError("forbidden", "You are not allowed to see or act for this student.")
    return sid


def resolve_session(caller: Caller, session_id) -> dict:
    """The session record, if it belongs to one of the caller's students."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise ToolError("invalid_request", "session_id must be a string such as 'S001'.")
    sid = session_id.strip().upper()
    session = store.DB["sessions"].get(sid)
    if session is None:
        raise ToolError("not_found", f"There is no session with id '{sid}'. Use list_sessions to find the right id.")
    if session["student_id"] not in allowed_students(caller):
        raise ToolError("forbidden", "This session belongs to a student you cannot see or act for.")
    return session
