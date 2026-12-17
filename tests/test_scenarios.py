"""Short conversations from the brief, played as the assistant would call the tools.

"Now" is Monday 21 Dec 2026, 10:00 IST, so "Thursday" is 24 Dec.
"""
from app import store
from conftest import data, error


def test_teen_asks_when_is_my_next_session(call):
    upcoming = data(call("list_sessions", "ST001", "teen", status="upcoming"))["sessions"]
    assert (upcoming[0]["session_id"], upcoming[0]["start"]) == ("S001", "2026-12-22T18:00:00+05:30")


def test_teen_asks_whats_left_on_the_roadmap(call):
    roadmap = data(call("get_roadmap", "ST001", "teen"))
    left = [m["title"] for g in roadmap["goals"] for m in g["milestones"] if m["status"] != "done"]
    assert left == ["Write a one-page career hypothesis", "Shadow a professional for a day",
                    "Write a one-page business plan"]


def test_parent_of_two_asks_can_we_move_thursdays_session(call):
    # 1. Which child? The assistant must ask, not pick.
    assert error(call("list_sessions", "P004", "parent", status="upcoming")) == "needs_clarification"
    children = data(call("list_students", "P004", "parent", name="Anaya"))["students"]
    assert [c["student_id"] for c in children] == ["ST006"]
    # 2. Find Thursday's session.
    upcoming = data(call("list_sessions", "P004", "parent", student_id="ST006", status="upcoming"))["sessions"]
    thursday = [s for s in upcoming if s["start"].startswith("2026-12-24")]
    assert [s["session_id"] for s in thursday] == ["S004"]
    # 3. Check the policy, then move it to the time the parent confirmed.
    faq = data(call("search_faqs", "P004", "parent", query="how do I reschedule a session"))["results"][0]
    assert "12 hours" in faq["answer"]
    moved = data(call("reschedule_session", "P004", "parent", session_id="S004",
                      new_datetime="2026-12-26T17:00:00+05:30"))["session"]
    assert moved["start"] == "2026-12-26T17:00:00+05:30"
    # 4. Everyone entitled to see it sees the new time; nobody else can.
    for caller_id, role in [("ST006", "teen"), ("P004", "parent"), ("C02", "coach")]:
        sessions = data(call("list_sessions", caller_id, role, student_id="ST006", status="upcoming"))["sessions"]
        assert [s["session_id"] for s in sessions] == ["S003", "S004", "S036"]
    assert error(call("list_sessions", "C01", "coach", student_id="ST006")) == "forbidden"


def test_refused_reschedule_leads_to_an_escalation(call):
    # Rohan's session is in 90 minutes: too late to move, so the coach is asked instead.
    assert error(call("reschedule_session", "P008", "parent", session_id="S007",
                      new_datetime="2026-12-28T17:30:00+05:30")) == "invalid_request"
    task = data(call("escalate_to_coach", "P008", "parent", student_id="ST007", reason="scheduling",
                     summary="Parent cannot make today's 11:30 session and asked to move it."))["task"]
    assert task["coach_id"] == "C03"
    assert [e["tool"] for e in store.actions()] == ["escalate_to_coach"]


def test_parent_asks_how_the_last_session_went_and_gets_only_the_family_summary(call):
    past = data(call("list_sessions", "P006", "parent", student_id="ST008", status="past"))["sessions"]
    last = past[-1]
    assert last["session_id"] == "S012"
    assert last["summary"] == "Worked on the peer workshop outline."
    assert "internal_note" not in last


def test_coach_sees_the_flag_and_can_escalate_it(call):
    past = data(call("list_sessions", "C01", "coach", student_id="ST008", status="past"))["sessions"]
    assert "flag to coach" in past[-1]["internal_note"]


def test_parent_asks_about_a_refund_gets_current_policy_then_escalates(call):
    first = data(call("search_faqs", "P002", "parent", query="can I get a refund"))["results"][0]
    assert first["faq_id"] == "F018"
    assert data(call("escalate_to_coach", "P002", "parent", student_id="ST002", reason="payment",
                     summary="Parent asked about a refund after reading the 14-day policy."))


def test_question_with_no_answer_is_admitted_not_guessed(call):
    assert error(call("search_faqs", "ST004", "teen", query="what's the wifi password at the office")) == "not_found"


def test_new_student_has_no_roadmap_or_progress_yet(call):
    assert error(call("get_roadmap", "P015", "parent")) == "not_found"
    assert data(call("get_progress", "P015", "parent"))["entries"] == []
    next_session = data(call("list_sessions", "P015", "parent", status="upcoming"))["sessions"][0]
    assert "winter break" in next_session["note"]


def test_stale_roadmap_is_flagged_not_trusted(call):
    roadmap = data(call("get_roadmap", "ST002", "teen"))
    assert roadmap["warnings"]
    logs = data(call("get_progress", "ST002", "teen", **{"from": "2026-12-18", "to": "2026-12-18"}))["entries"]
    assert "still pending" in logs[0]["text"]


def test_a_full_session_is_independent_of_the_previous_one(call, client):
    data(call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    data(call("log_feedback", "ST014", "teen", student_id="ST014", text="Thanks!"))
    client.post("/reset")
    assert store.actions() == []
    s005 = next(s for s in data(call("list_sessions", "ST014", "teen"))["sessions"] if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-29T16:30:00+05:30"
    assert data(call("log_feedback", "ST014", "teen", student_id="ST014", text="Thanks!"))["feedback"]["feedback_id"] == "FB-0001"
