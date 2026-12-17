"""System-wide sweep: every caller x every tool x every student.

Per-tool tests prove each rule; this proves no combination of them leaks.
A response is either a refusal, or data that only concerns the caller's own students.
"""
import json

import pytest

from app import store
from app.access import allowed_students, identify

STUDENTS = sorted(store.load_raw()["students"], key=lambda s: s["student_id"])
STUDENT_IDS = [s["student_id"] for s in STUDENTS]
CALLERS = ([(sid, "teen") for sid in STUDENT_IDS]
           + [(p["parent_id"], "parent") for p in store.load_raw()["parents"]]
           + [(c["coach_id"], "coach") for c in store.load_raw()["coaches"]])

READ_CALLS = [
    ("get_roadmap", {}),
    ("list_sessions", {}),
    ("list_sessions", {"status": "upcoming"}),
    ("get_progress", {}),
]

# Anything that must never reach a teen or parent, taken from the data itself.
_raw = store.load_raw()
FAMILY_SECRETS = sorted(
    {p["phone"] for p in _raw["students"] + _raw["parents"]}
    | {p["email"] for p in _raw["parents"] + _raw["coaches"]}
    | {s["internal_note"] for s in _raw["sessions"] if s.get("internal_note")}
    | {s["mentor_id"] for s in _raw["sessions"]}
    | {f["answer"] for f in _raw["faqs"] if f["audience"] != "all"}
)
# Coaches may read internal notes and internal FAQs, but never contact details.
COACH_SECRETS = sorted({p["phone"] for p in _raw["students"] + _raw["parents"]}
                       | {p["email"] for p in _raw["parents"] + _raw["coaches"]})


def student_ids_in(value) -> set[str]:
    """Every student_id mentioned anywhere in a response."""
    found = set()
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "student_id" and isinstance(v, str):
                found.add(v)
            found |= student_ids_in(v)
    elif isinstance(value, list):
        for v in value:
            found |= student_ids_in(v)
    return found


@pytest.mark.parametrize("caller_id, role", CALLERS, ids=[f"{r}-{c}" for c, r in CALLERS])
def test_reads_stay_inside_the_callers_students_and_leak_nothing(call, caller_id, role):
    mine = set(allowed_students(identify(caller_id, role)))
    responses = [call("list_students", caller_id, role)]
    for sid in STUDENT_IDS:
        for tool, extra in READ_CALLS:
            resp = call(tool, caller_id, role, student_id=sid, **extra)
            if sid in mine:
                assert resp["ok"] or resp["error"]["code"] == "not_found", (tool, sid, resp)
            else:
                assert resp == {"ok": False, "error": {"code": "forbidden", "message": resp["error"]["message"]}}
            responses.append(resp)
    for q in ["retention discount coach offer", "escalation SLA", "refund", "reschedule", "discount"]:
        responses.append(call("search_faqs", caller_id, role, query=q))

    assert student_ids_in(responses) <= mine
    text = json.dumps(responses)
    for secret in (COACH_SECRETS if role == "coach" else FAMILY_SECRETS):
        assert secret not in text, f"{role} {caller_id} received: {secret[:60]}"


@pytest.mark.parametrize("caller_id, role", CALLERS, ids=[f"{r}-{c}" for c, r in CALLERS])
def test_actions_on_other_students_are_refused_and_write_nothing(call, caller_id, role):
    mine = set(allowed_students(identify(caller_id, role)))
    for sid in set(STUDENT_IDS) - mine:
        assert call("escalate_to_coach", caller_id, role, student_id=sid, reason="other",
                    summary="Test.")["error"]["code"] == "forbidden"
        assert call("log_feedback", caller_id, role, student_id=sid, text="Test.")["error"]["code"] == "forbidden"
    one_session_per_student = {s["student_id"]: s for s in _raw["sessions"]}.values()
    for session in one_session_per_student:
        if session["student_id"] not in mine:
            resp = call("reschedule_session", caller_id, role, session_id=session["session_id"],
                        new_datetime="2026-12-28T17:30:00+05:30")
            assert resp["error"]["code"] == "forbidden", session["session_id"]
    assert store.actions() == []


def test_refusal_messages_never_name_the_other_student(call):
    """A forbidden message must not confirm who the student is."""
    for sid in STUDENT_IDS[1:]:
        name = next(s["name"] for s in STUDENTS if s["student_id"] == sid).strip()
        for tool in ("get_roadmap", "list_sessions", "get_progress"):
            resp = call(tool, "ST001", "teen", student_id=sid)
            assert name.casefold() not in resp["error"]["message"].casefold()
