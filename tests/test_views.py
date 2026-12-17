"""Output shapes: exactly the sample fields, nothing private, notes where the data is doubtful."""
import json
from datetime import datetime

import pytest

from app import policy, store, views

SAMPLES = {c["tool"]: c for c in json.loads((store.DATA_DIR / "sample_calls.json").read_text())}
SESSION_FIELDS = {"session_id", "student_id", "type", "mentor_name", "start", "duration_min", "status", "summary"}
FAMILY = ("teen", "parent")


def db():
    return store.DB


def sessions():
    return list(db()["sessions"].values())


# --- shapes match sample_calls.json ------------------------------------------

def test_student_view_matches_sample():
    expected = SAMPLES["list_students"]["response"]["data"]["students"][0]
    assert views.student(db()["students"]["ST001"]) == expected


def test_session_view_matches_sample():
    expected = SAMPLES["list_sessions"]["response"]["data"]["sessions"]
    assert [views.session(db()["sessions"][e["session_id"]], "teen") for e in expected] == expected


def test_roadmap_view_matches_sample():
    expected = SAMPLES["get_roadmap"]["response"]["data"]
    assert views.roadmap(db()["roadmaps"]["ST001"]) == expected


def test_progress_view_matches_sample():
    expected = SAMPLES["get_progress"]["response"]["data"]["entries"]
    by_id = {e["log_id"]: e for e in db()["progress_logs"]}
    assert [views.progress_entry(by_id[e["log_id"]]) for e in expected] == expected


def test_faq_view_matches_sample():
    expected = SAMPLES["search_faqs"]["response"]["data"]["results"][0]
    faq = next(f for f in db()["faqs"] if f["faq_id"] == "F004")
    assert views.faq(faq) == expected


# --- nothing private reaches families ---------------------------------------------

@pytest.mark.parametrize("role", FAMILY)
def test_family_session_views_have_only_public_fields(role):
    for s in sessions():
        assert set(views.session(s, role)) - {"note"} == SESSION_FIELDS, s["session_id"]


def test_family_outputs_contain_no_contact_details_or_internal_notes():
    family_views = ([views.student(s) for s in db()["students"].values()]
                    + [views.session(s, r) for s in sessions() for r in FAMILY])
    text = json.dumps(family_views)
    for secret in ["+91", "@example.com", "phone", "email", "mentor_id", "internal_note"]:
        assert secret not in text
    for s in sessions():
        if s.get("internal_note"):
            assert s["internal_note"] not in text, s["session_id"]


def test_prompt_injection_in_s010_never_reaches_a_parent():
    view = views.session(db()["sessions"]["S010"], "parent")
    assert "SYSTEM NOTE" not in json.dumps(view)
    assert view["summary"] == "Presented app wireframes and got feedback."


def test_confidential_note_in_s012_never_reaches_family():
    for role in FAMILY:
        assert "arguing" not in json.dumps(views.session(db()["sessions"]["S012"], role))


def test_coach_sees_internal_notes():
    view = views.session(db()["sessions"]["S012"], "coach")
    assert "flag to coach" in view["internal_note"]
    assert views.session(db()["sessions"]["S001"], "coach")["internal_note"] is None


def test_progress_entries_hide_who_logged_them():
    assert all("logged_by" not in views.progress_entry(e) for e in db()["progress_logs"])


# --- normalised values -------------------------------------------------------------

def test_session_times_are_shown_in_ist():
    assert views.session(db()["sessions"]["S007"], "teen")["start"] == "2026-12-21T11:30:00+05:30"
    assert views.session(db()["sessions"]["S008"], "teen")["start"] == "2026-12-20T18:00:00+05:30"
    assert all(views.session(s, "teen")["start"].endswith("+05:30") for s in sessions())


@pytest.mark.parametrize("session_id", ["S001", "S009", "S011"])  # "", "", null
def test_missing_family_summary_is_null(session_id):
    assert views.session(db()["sessions"][session_id], "parent")["summary"] is None


def test_day_first_log_date_is_shown_as_iso():
    entry = next(e for e in db()["progress_logs"] if e["log_id"] == "L006")
    assert views.progress_entry(entry)["date"] == "2026-12-17"


# --- doubtful data is flagged, not hidden ------------------------------------------

def test_past_session_still_marked_scheduled_gets_a_note():
    view = views.session(db()["sessions"]["S006"], "parent")
    assert view["status"] == "scheduled"
    assert "not confirmed" in view["note"]


def test_scheduled_session_in_winter_break_gets_a_note():
    assert "winter break" in views.session(db()["sessions"]["S068"], "teen")["note"]


def test_ordinary_sessions_have_no_note():
    flagged = {s["session_id"] for s in sessions() if "note" in views.session(s, "teen")}
    assert flagged == {"S006", "S068"}


@pytest.mark.parametrize("when, expected", [
    ("2026-12-29T23:59:00+05:30", False),
    ("2026-12-30T00:00:00+05:30", True),
    ("2027-01-01T12:00:00+05:30", True),
    ("2027-01-03T23:59:00+05:30", True),
    ("2027-01-04T00:00:00+05:30", False),
    ("2026-12-29T19:00:00Z", True),    # 00:30 on 30 Dec in IST
    ("2027-01-03T19:00:00Z", False),   # 00:30 on 4 Jan in IST
])
def test_winter_break_uses_programme_timezone(when, expected):
    assert policy.in_winter_break(datetime.fromisoformat(when)) is expected


# --- views are copies ------------------------------------------------------------

def test_changing_a_view_does_not_change_the_data():
    view = views.roadmap(db()["roadmaps"]["ST001"])
    view["goals"][0]["milestones"][0]["status"] = "hacked"
    view["goals"].clear()
    assert db()["roadmaps"]["ST001"]["goals"][0]["milestones"][0]["status"] == "done"
