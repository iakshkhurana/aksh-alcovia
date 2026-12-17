"""reschedule_session: every refusal leaves data and log untouched; success is visible everywhere.

"Now" is Mon 21 Dec 2026, 10:00 IST. Fixtures from data/sessions.json:
  S005  ST014, mentor M05, Tue 29 Dec 16:30   (the sample call)
  S040  ST007, mentor M05, Tue 29 Dec 18:00   (same mentor as S005)
  S003 / S004 / S036  ST006, Wed 23 17:00 / Thu 24 17:00 / Tue 29 18:30
  S007  ST007, today 11:30 IST (stored in UTC)  S009 cancelled   S006 past, still "scheduled"
"""
import json

import pytest

from app import store
from conftest import data, error


def move(call, caller_id, role, session_id, new_datetime):
    return call("reschedule_session", caller_id, role, session_id=session_id, new_datetime=new_datetime)


def start_of(session_id):
    return store.DB["sessions"][session_id]["start"]


# --- success --------------------------------------------------------------------------

def test_sample_reschedule(client):
    sample = next(c for c in json.loads((store.DATA_DIR / "sample_calls.json").read_text())
                  if c["tool"] == "reschedule_session")
    assert client.post("/tools/reschedule_session", json=sample["request"]).json() == sample["response"]


def test_new_time_shows_in_later_list_sessions(call):
    data(move(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    upcoming = data(call("list_sessions", "ST014", "teen", status="upcoming"))["sessions"]
    assert [(s["session_id"], s["start"]) for s in upcoming] == [
        ("S067", "2026-12-26T18:00:00+05:30"), ("S005", "2026-12-28T17:30:00+05:30")]


def test_success_writes_exactly_one_log_line(call):
    data(move(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    [entry] = store.actions()
    assert entry["tool"] == "reschedule_session" and entry["caller_id"] == "P014"
    assert entry["result"]["previous_start"] == "2026-12-29T16:30:00+05:30"
    assert entry["result"]["session"]["start"] == "2026-12-28T17:30:00+05:30"


def test_utc_input_is_shown_back_in_ist(call):
    session = data(move(call, "ST014", "teen", "S005", "2026-12-28T12:00:00Z"))["session"]
    assert session["start"] == "2026-12-28T17:30:00+05:30"


def test_time_without_offset_is_read_as_ist(call):
    session = data(move(call, "ST014", "teen", "S005", "2026-12-28T17:30:00"))["session"]
    assert session["start"] == "2026-12-28T17:30:00+05:30"


@pytest.mark.parametrize("caller_id, role", [("ST014", "teen"), ("P014", "parent"), ("C02", "coach")])
def test_teen_parent_and_coach_of_the_student_may_reschedule(call, caller_id, role):
    assert move(call, caller_id, role, "S005", "2026-12-28T17:30:00+05:30")["ok"] is True


def test_coach_response_includes_internal_note_family_response_does_not(call):
    assert "internal_note" in data(move(call, "C02", "coach", "S005", "2026-12-28T17:30:00+05:30"))["session"]
    store.reset()
    assert "internal_note" not in data(move(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))["session"]


def test_slot_of_a_cancelled_session_is_free(call):
    # S009 (cancelled) was mentor M05's slot on Wed 23 Dec 18:00
    assert move(call, "P014", "parent", "S005", "2026-12-23T18:00:00+05:30")["ok"] is True


def test_back_to_back_with_the_mentors_next_session_is_allowed(call):
    # ends 18:00 exactly when S040 (same mentor) starts
    assert move(call, "P014", "parent", "S005", "2026-12-29T17:15:00+05:30")["ok"] is True


def test_session_in_the_winter_break_can_be_moved_out_of_it(call):
    session = data(move(call, "P015", "parent", "S068", "2027-01-05T18:30:00+05:30"))["session"]
    assert "note" not in session


@pytest.mark.parametrize("when", ["2026-12-28T07:00:00+05:30", "2026-12-28T21:00:00+05:30"])
def test_session_hours_boundaries_are_allowed(call, when):
    assert move(call, "P014", "parent", "S005", when)["ok"] is True


# --- refusals ---------------------------------------------------------------------------

REFUSALS = [
    # (caller, role, session, new time, expected code, why)
    ("P001", "parent", "S005", "2026-12-28T17:30:00+05:30", "forbidden", "another family's session"),
    ("C01", "coach", "S005", "2026-12-28T17:30:00+05:30", "forbidden", "another coach's student"),
    ("ST005", "teen", "S003", "2026-12-28T17:30:00+05:30", "forbidden", "a sibling's session"),
    ("P014", "parent", "S999", "2026-12-28T17:30:00+05:30", "not_found", "no such session"),
    ("P005", "parent", "S009", "2026-12-28T17:30:00+05:30", "invalid_request", "cancelled"),
    ("P002", "parent", "S006", "2026-12-28T17:30:00+05:30", "invalid_request", "past but still 'scheduled'"),
    ("P003", "parent", "S010", "2026-12-28T17:30:00+05:30", "invalid_request", "completed"),
    ("P008", "parent", "S007", "2026-12-28T17:30:00+05:30", "invalid_request", "starts in 90 minutes"),
    ("P014", "parent", "S005", "2026-12-20T17:30:00+05:30", "invalid_request", "new time in the past"),
    ("P014", "parent", "S005", "2026-12-21T20:00:00+05:30", "invalid_request", "new time under 12 hours away"),
    ("P014", "parent", "S005", "2026-12-29T16:30:00+05:30", "invalid_request", "same as current time"),
    ("P014", "parent", "S005", "2026-12-29T11:00:00Z", "invalid_request", "same instant written in UTC"),
    ("P014", "parent", "S005", "2026-12-31T17:00:00+05:30", "invalid_request", "winter break"),
    ("P014", "parent", "S005", "2027-01-03T17:00:00+05:30", "invalid_request", "last day of winter break"),
    ("P014", "parent", "S005", "2026-12-28T03:00:00+05:30", "invalid_request", "3 AM"),
    ("P014", "parent", "S005", "2026-12-28T21:01:00+05:30", "invalid_request", "after 21:00"),
    ("P014", "parent", "S005", "2026-12-29T18:00:00+05:30", "invalid_request", "mentor busy (S040)"),
    ("P014", "parent", "S005", "2026-12-29T18:30:00+05:30", "invalid_request", "overlaps S040 partly"),
    ("P004", "parent", "S004", "2026-12-23T17:30:00+05:30", "invalid_request", "student busy (S003)"),
    ("P014", "parent", "S005", "next tuesday 5pm", "invalid_request", "not a datetime"),
    ("P014", "parent", "S005", "2026-12-28", "invalid_request", "date without a time"),
    ("P014", "parent", "S005", "28/12/2026 17:30", "invalid_request", "day-first format"),
    ("P014", "parent", "S005", "9999-12-31T23:59:59-12:00", "invalid_request", "beyond the calendar (was a crash)"),
    ("P014", "parent", "S005", "0001-01-01T00:00:00+14:00", "invalid_request", "before the calendar"),
    ("P014", "parent", "S005", "2026-12-28T17:30:00+99:00", "invalid_request", "impossible offset"),
]


@pytest.mark.parametrize("caller_id, role, session_id, when, code, why", REFUSALS, ids=[r[-1] for r in REFUSALS])
def test_refused_reschedule_changes_nothing(call, caller_id, role, session_id, when, code, why):
    before = {sid: s["start"] for sid, s in store.DB["sessions"].items()}
    resp = move(call, caller_id, role, session_id, when)
    assert error(resp) == code, why
    assert resp["error"]["message"]
    assert {sid: s["start"] for sid, s in store.DB["sessions"].items()} == before
    assert store.actions() == []


@pytest.mark.parametrize("args", [{}, {"session_id": "S005"}, {"new_datetime": "2026-12-28T17:30:00+05:30"},
                                  {"session_id": "S005", "new_datetime": 1735387800},
                                  {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30", "force": "yes"}])
def test_missing_or_bad_arguments_are_invalid(call, args):
    assert error(call("reschedule_session", "P014", "parent", **args)) == "invalid_request"
    assert store.actions() == []


def test_fourth_reschedule_in_a_month_is_refused(call):
    for session_id, when in [("S003", "2026-12-26T10:00:00+05:30"), ("S004", "2026-12-27T10:00:00+05:30"),
                             ("S036", "2026-12-28T10:00:00+05:30")]:
        data(move(call, "P004", "parent", session_id, when))
    resp = move(call, "P004", "parent", "S003", "2026-12-26T12:00:00+05:30")
    assert error(resp) == "invalid_request" and "3" in resp["error"]["message"]
    assert len(store.actions()) == 3


def test_limit_is_per_student_not_per_family(call):
    for session_id, when in [("S003", "2026-12-26T10:00:00+05:30"), ("S004", "2026-12-27T10:00:00+05:30"),
                             ("S036", "2026-12-28T10:00:00+05:30")]:
        data(move(call, "P004", "parent", session_id, when))
    # Kabir (ST005) is P004's other child: his own limit is untouched
    assert move(call, "P004", "parent", "S002", "2026-12-26T11:00:00+05:30")["ok"] is True


def test_moved_session_frees_its_old_slot_and_blocks_the_new_one(call):
    data(move(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    # S040 (same mentor) may now take S005's old slot, but not its new one
    assert error(move(call, "P008", "parent", "S040", "2026-12-28T17:30:00+05:30")) == "invalid_request"
    assert move(call, "P008", "parent", "S040", "2026-12-29T16:30:00+05:30")["ok"] is True


# --- reset and restart ----------------------------------------------------------------------

def test_reset_restores_the_original_time(call, client):
    data(move(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    client.post("/reset")
    upcoming = data(call("list_sessions", "ST014", "teen", status="upcoming"))["sessions"]
    assert {s["session_id"]: s["start"] for s in upcoming}["S005"] == "2026-12-29T16:30:00+05:30"
    assert store.actions() == []


def test_restart_keeps_the_new_time_and_the_monthly_count(call):
    data(move(call, "P014", "parent", "S005", "2026-12-28T17:30:00+05:30"))
    store.startup()  # what a process restart does
    assert start_of("S005").astimezone(store.TZ).isoformat() == "2026-12-28T17:30:00+05:30"
    data(move(call, "P014", "parent", "S005", "2026-12-28T18:30:00+05:30"))
    data(move(call, "P014", "parent", "S067", "2026-12-27T18:00:00+05:30"))
    assert error(move(call, "P014", "parent", "S005", "2026-12-28T19:00:00+05:30")) == "invalid_request"
