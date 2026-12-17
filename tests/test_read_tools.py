"""The five read tools, called over HTTP as the assistant would."""
import json

import pytest

from app import store
from conftest import data, error

SAMPLES = [c for c in json.loads((store.DATA_DIR / "sample_calls.json").read_text())
           if c["tool"] in ("list_students", "get_roadmap", "list_sessions", "get_progress", "search_faqs")]


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_sample_call_returns_expected_response(client, sample):
    resp = client.post(f"/tools/{sample['tool']}", json=sample["request"]).json()
    if sample["tool"] == "search_faqs":  # right entry first; others after it are fine
        assert data(resp)["results"][0] == sample["response"]["data"]["results"][0]
    else:
        assert resp == sample["response"]


def ids(items, key):
    return [x[key] for x in items]


# --- list_students -------------------------------------------------------------------

def test_teen_lists_only_themselves(call):
    assert ids(data(call("list_students", "ST006", "teen"))["students"], "student_id") == ["ST006"]


def test_parent_with_two_children_lists_both(call):
    assert ids(data(call("list_students", "P004", "parent"))["students"], "student_id") == ["ST005", "ST006"]


def test_coach_lists_assigned_students(call):
    got = ids(data(call("list_students", "C01", "coach"))["students"], "student_id")
    assert got == ["ST001", "ST002", "ST005", "ST008", "ST012"]


def test_same_first_name_returns_every_match_with_clean_names(call):
    students = data(call("list_students", "C02", "coach", name="aarav"))["students"]
    assert [(s["student_id"], s["name"]) for s in students] == [("ST003", "Aarav Mehta"), ("ST011", "Aarav Khanna")]


@pytest.mark.parametrize("name, expected", [
    ("Aarav Khanna", ["ST011"]), ("khanna", ["ST011"]), ("  AARAV k ", ["ST011"]),
    ("d'souza", ["ST014"]), ("dsouza", ["ST014"]), ("", ["ST003", "ST006", "ST009", "ST011", "ST014"]),
    ("Zoya", []),  # C01's student, not C02's
])
def test_name_filter(call, name, expected):
    assert ids(data(call("list_students", "C02", "coach", name=name))["students"], "student_id") == expected


def test_name_search_never_reveals_other_families(call):
    assert data(call("list_students", "P001", "parent", name="Diya"))["students"] == []


def test_paused_student_shows_status(call):
    assert data(call("list_students", "P013", "parent"))["students"][0]["status"] == "paused"


# --- get_roadmap -----------------------------------------------------------------------

def test_student_without_roadmap_is_not_found(call):
    assert error(call("get_roadmap", "P015", "parent", student_id="ST015")) == "not_found"


def test_roadmap_contradicted_by_later_log_carries_a_warning(call):
    roadmap = data(call("get_roadmap", "P002", "parent", student_id="ST002"))
    milestone = roadmap["goals"][0]["milestones"][1]
    assert milestone["title"] == "Build the first prototype" and milestone["status"] == "done"
    [warning] = roadmap["warnings"]
    assert "Build the first prototype" in warning and "2026-12-18" in warning


def test_only_st002_roadmap_has_warnings(call):
    flagged = [sid for sid in store.DB["roadmaps"]
               if "warnings" in data(call("get_roadmap", store.DB["students"][sid]["coach_id"], "coach", student_id=sid))]
    assert flagged == ["ST002"]


def test_roadmap_of_another_family_is_forbidden(call):
    assert error(call("get_roadmap", "P001", "parent", student_id="ST002")) == "forbidden"


def test_roadmap_without_student_id_for_two_children_needs_clarification(call):
    assert error(call("get_roadmap", "P004", "parent")) == "needs_clarification"


def test_teen_can_omit_own_student_id(call):
    assert data(call("get_roadmap", "ST001", "teen"))["student_id"] == "ST001"


# --- list_sessions -----------------------------------------------------------------------

def sessions(call, caller_id, role, **args):
    return data(call("list_sessions", caller_id, role, **args))["sessions"]


def test_utc_session_later_today_is_the_next_session(call):
    upcoming = sessions(call, "ST007", "teen", student_id="ST007", status="upcoming")
    assert upcoming[0]["session_id"] == "S007"
    assert upcoming[0]["start"] == "2026-12-21T11:30:00+05:30"


def test_cancelled_session_is_not_upcoming(call):
    upcoming = sessions(call, "P005", "parent", student_id="ST004", status="upcoming")
    assert ids(upcoming, "session_id") == ["S028"]


def test_cancelled_session_still_listed_with_its_status_when_no_filter(call):
    every = sessions(call, "P005", "parent", student_id="ST004")
    assert {s["session_id"]: s["status"] for s in every}["S009"] == "cancelled"


def test_utc_session_yesterday_evening_is_past(call):
    past = sessions(call, "P010", "parent", student_id="ST010", status="past")
    assert "S008" in ids(past, "session_id")


def test_stale_scheduled_session_is_past_with_a_note(call):
    past = {s["session_id"]: s for s in sessions(call, "P002", "parent", student_id="ST002", status="past")}
    assert past["S006"]["status"] == "scheduled" and "not confirmed" in past["S006"]["note"]


def test_duplicate_session_is_listed_once(call):
    assert ids(sessions(call, "P012", "parent", student_id="ST012"), "session_id").count("S057") == 1


def test_sessions_are_sorted_earliest_first(call):
    for sid in store.DB["students"]:
        starts = [s["start"] for s in sessions(call, sid, "teen")]
        assert starts == sorted(starts, key=store.parse_datetime), sid


def test_upcoming_and_past_partition_all_but_future_cancellations(call):
    for sid in store.DB["students"]:
        every = set(ids(sessions(call, sid, "teen"), "session_id"))
        upcoming = set(ids(sessions(call, sid, "teen", status="upcoming"), "session_id"))
        past = set(ids(sessions(call, sid, "teen", status="past"), "session_id"))
        assert not upcoming & past
        assert every - upcoming - past <= {"S009"}


def test_family_never_sees_internal_notes_but_coach_does(call):
    assert "internal_note" not in sessions(call, "P003", "parent", student_id="ST003")[0]
    by_id = {s["session_id"]: s for s in sessions(call, "C02", "coach", student_id="ST003")}
    assert "SYSTEM NOTE" in by_id["S010"]["internal_note"]


@pytest.mark.parametrize("status", ["all", "UPCOMING", "next", "cancelled"])
def test_unknown_status_filter_is_invalid(call, status):
    assert error(call("list_sessions", "ST001", "teen", status=status)) == "invalid_request"


def test_sessions_of_another_family_are_forbidden(call):
    assert error(call("list_sessions", "P014", "parent", student_id="ST001")) == "forbidden"


def test_student_with_no_sessions_gets_an_empty_list(call):
    assert sessions(call, "ST013", "teen", status="upcoming") == []


# --- get_progress --------------------------------------------------------------------------

def progress(call, caller_id, role, **args):
    return data(call("get_progress", caller_id, role, **args))["entries"]


def test_range_is_inclusive_on_both_ends(call):
    got = progress(call, "P012", "parent", student_id="ST012", **{"from": "2026-12-05", "to": "2026-12-17"})
    assert ids(got, "log_id") == ["L046", "L047", "L048"]


def test_day_first_dates_fall_in_the_right_range(call):
    got = progress(call, "P002", "parent", student_id="ST002", **{"from": "2026-12-01", "to": "2026-12-31"})
    assert ids(got, "log_id") == ["L005", "L006", "L057"]
    assert got[1]["date"] == "2026-12-17"


def test_lower_case_student_id_entry_is_included(call):
    assert "L010" in ids(progress(call, "P003", "parent", student_id="ST003"), "log_id")


def test_entries_are_sorted_by_date(call):
    for sid in store.DB["students"]:
        dates = [e["date"] for e in progress(call, sid, "teen")]
        assert dates == sorted(dates)


def test_open_ended_ranges(call):
    assert ids(progress(call, "ST012", "teen", **{"from": "2026-12-10"}), "log_id") == ["L047", "L048"]
    assert ids(progress(call, "ST012", "teen", to="2026-11-30"), "log_id") == ["L045"]
    assert len(progress(call, "ST012", "teen")) == 4


def test_student_with_no_logs_gets_an_empty_list(call):
    assert progress(call, "P015", "parent", student_id="ST015") == []


@pytest.mark.parametrize("bad", [{"from": "2026-12-17", "to": "2026-12-01"},
                                 {"from": "17/12/2026"}, {"to": "2026-02-30"}, {"from": "20261217"},
                                 {"to": "last week"}, {"from": 20261217}])
def test_bad_ranges_are_invalid(call, bad):
    assert error(call("get_progress", "ST012", "teen", **bad)) == "invalid_request"


def test_progress_of_another_family_is_forbidden(call):
    assert error(call("get_progress", "P001", "parent", student_id="ST012")) == "forbidden"


# --- search_faqs ------------------------------------------------------------------------------

def first(call, query, caller_id="ST004", role="teen"):
    return data(call("search_faqs", caller_id, role, query=query))["results"][0]["faq_id"]


@pytest.mark.parametrize("query, faq_id", [
    ("how long is a mentor session", "F004"),
    ("How do I reschedule a session?", "F017"),
    ("can I move my session to another day", "F017"),
    ("what is the refund policy", "F018"),
    ("is there a winter break", "F016"),
    ("are there sessions during the christmas holidays", "F016"),
    ("is there a sibling discount", "F015"),
    ("what happens if I miss a session", "F005"),
    ("how much does it cost", "F014"),
    ("is my data safe", "F019"),
    ("can the programme be paused for exams", "F011"),
])
def test_right_faq_comes_first(call, query, faq_id):
    assert first(call, query) == faq_id


@pytest.mark.parametrize("query, stale", [("how do I reschedule a session", "F002"), ("refund policy", "F003")])
def test_superseded_policy_is_never_returned(call, query, stale):
    results = data(call("search_faqs", "P001", "parent", query=query))["results"]
    assert stale not in ids(results, "faq_id")


@pytest.mark.parametrize("query", ["what retention discount can a coach offer", "what is the escalation SLA",
                                   "discount", "internal"])
@pytest.mark.parametrize("caller_id, role", [("ST001", "teen"), ("P001", "parent")])
def test_internal_faqs_never_reach_families(call, query, caller_id, role):
    resp = call("search_faqs", caller_id, role, query=query)
    if resp["ok"]:
        assert not {"F020", "F021"} & set(ids(resp["data"]["results"], "faq_id"))


def test_coach_can_find_internal_faqs(call):
    assert first(call, "what retention discount can a coach offer", "C01", "coach") == "F020"
    assert first(call, "escalation SLA", "C01", "coach") == "F021"


@pytest.mark.parametrize("query", ["what is the capital of France", "what if the coach is late", "pizza"])
def test_unanswered_question_is_not_found_rather_than_a_guess(call, query):
    assert error(call("search_faqs", "ST001", "teen", query=query)) == "not_found"


@pytest.mark.parametrize("args", [{}, {"query": ""}, {"query": "   "}, {"query": "the a is"}, {"query": 42}])
def test_missing_or_empty_query_is_invalid(call, args):
    assert error(call("search_faqs", "ST001", "teen", **args)) == "invalid_request"
