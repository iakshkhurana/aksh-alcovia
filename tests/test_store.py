"""Loading and cleaning: every quirk found in data/ is fixed once, here, or loading fails loudly."""
import copy
from datetime import date, datetime, timedelta, timezone

import pytest

from app import store

IST = timedelta(hours=5, minutes=30)


def db():
    return store.DB


# --- "now" -----------------------------------------------------------------

def test_now_comes_from_meta_json_not_the_clock():
    assert store.NOW == datetime(2026, 12, 21, 10, 0, tzinfo=timezone(IST))


# --- sessions ---------------------------------------------------------------

def test_duplicate_session_s057_is_kept_once():
    assert len(db()["sessions"]) == 68
    assert db()["sessions"]["S057"]["student_id"] == "ST012"


def test_utc_session_times_are_parsed_as_the_same_instant():
    s007 = db()["sessions"]["S007"]["start"]
    assert s007 == datetime(2026, 12, 21, 6, 0, tzinfo=timezone.utc)
    assert s007.astimezone(store.TZ).isoformat() == "2026-12-21T11:30:00+05:30"
    assert s007 > store.NOW  # 90 minutes after "now": still upcoming


def test_every_session_start_is_timezone_aware():
    assert all(s["start"].tzinfo is not None for s in db()["sessions"].values())


def test_conflicting_duplicate_session_fails_loading():
    raw = store.load_raw()
    twin = copy.deepcopy(next(s for s in raw["sessions"] if s["session_id"] == "S001"))
    twin["start"] = "2026-12-23T18:00:00+05:30"
    raw["sessions"].append(twin)
    with pytest.raises(store.DataError, match="S001"):
        store.build(raw)


# --- progress logs ----------------------------------------------------------

@pytest.mark.parametrize("log_id, expected", [
    ("L006", date(2026, 12, 17)),  # stored as 17/12/2026
    ("L023", date(2026, 12, 7)),   # stored as 07/12/2026, day first
    ("L042", date(2026, 11, 9)),   # stored as 09/11/2026, day first
])
def test_day_first_log_dates_are_converted(log_id, expected):
    entry = next(l for l in db()["progress_logs"] if l["log_id"] == log_id)
    assert entry["date"] == expected


def test_lower_case_student_id_in_logs_is_normalised():
    entry = next(l for l in db()["progress_logs"] if l["log_id"] == "L010")
    assert entry["student_id"] == "ST003"


def test_every_log_date_is_a_real_date():
    assert all(isinstance(l["date"], date) for l in db()["progress_logs"])


@pytest.mark.parametrize("bad", ["2026/12/17", "12-17-2026", "17.12.2026", "yesterday", "32/12/2026"])
def test_unknown_log_date_formats_are_rejected(bad):
    with pytest.raises(ValueError):
        store.parse_log_date(bad)


# --- students ---------------------------------------------------------------

def test_messy_name_is_trimmed_and_capitalised():
    assert db()["students"]["ST011"]["name"] == "Aarav Khanna"


@pytest.mark.parametrize("raw, clean", [
    (" aarav khanna", "Aarav Khanna"),
    ("Kiara D'Souza", "Kiara D'Souza"),   # already cased: left alone
    ("Neil  Banerjee ", "Neil Banerjee"),
    ("McKenzie Rao", "McKenzie Rao"),      # title() would wrongly give "Mckenzie"
])
def test_clean_name(raw, clean):
    assert store.clean_name(raw) == clean


def test_broken_parent_link_fails_loading():
    raw = store.load_raw()
    raw["parents"][0]["student_ids"] = ["ST002"]  # P001 now claims the wrong child
    with pytest.raises(store.DataError):
        store.build(raw)


def test_log_for_unknown_student_fails_loading():
    raw = store.load_raw()
    raw["progress_logs"][0]["student_id"] = "ST999"
    with pytest.raises(store.DataError, match="ST999"):
        store.build(raw)


# --- FAQs and roadmaps ------------------------------------------------------

def test_superseded_faqs_are_dropped_newest_wins():
    ids = {f["faq_id"] for f in db()["faqs"]}
    assert {"F017", "F018"} <= ids      # 2026 policies
    assert not {"F002", "F003"} & ids   # 2025 policies they replace
    assert len(ids) == 22


def test_student_without_roadmap_has_none():
    assert "ST015" not in db()["roadmaps"]
    assert len(db()["roadmaps"]) == 14


# --- datetime input ---------------------------------------------------------

def test_datetime_without_offset_is_read_in_programme_timezone():
    assert store.parse_datetime("2026-12-28T17:30:00").utcoffset() == IST


def test_datetime_with_z_is_utc():
    assert store.parse_datetime("2026-12-28T12:00:00Z").utcoffset() == timedelta(0)


@pytest.mark.parametrize("bad", ["next tuesday", "28/12/2026 17:30", "2026-12-28", "", None, 1735387800])
def test_unparseable_datetime_is_rejected(bad):
    with pytest.raises(ValueError):
        store.parse_datetime(bad)


# --- action log, replay and reset ---------------------------------------------

def reschedule_entry(session_id="S005", start="2026-12-28T17:30:00+05:30"):
    return {"session": {"session_id": session_id, "start": start}}


def test_action_log_appends_one_line_per_action():
    store.record_action("log_feedback", "ST010", "teen", {"student_id": "ST010"}, {"feedback": {}})
    store.record_action("log_feedback", "ST010", "teen", {"student_id": "ST010"}, {"feedback": {}})
    assert len(store.actions()) == 2
    assert store.actions()[0]["at"] == store.NOW.isoformat()


def test_ids_continue_from_the_log():
    assert store.next_id("escalate_to_coach", "T") == "T-0001"
    store.record_action("escalate_to_coach", "P009", "parent", {}, {"task": {}})
    assert store.next_id("escalate_to_coach", "T") == "T-0002"
    assert store.next_id("log_feedback", "FB") == "FB-0001"


def test_restart_replays_logged_reschedules():
    store.record_action("reschedule_session", "P014", "parent", {}, reschedule_entry())
    store.startup()
    assert db()["sessions"]["S005"]["start"] == datetime(2026, 12, 28, 17, 30, tzinfo=timezone(IST))


def test_reset_restores_data_and_clears_log():
    store.record_action("reschedule_session", "P014", "parent", {}, reschedule_entry())
    store.startup()
    store.reset()
    assert db()["sessions"]["S005"]["start"] == datetime(2026, 12, 29, 16, 30, tzinfo=timezone(IST))
    assert store.actions() == []


def test_reset_endpoint(client):
    store.record_action("log_feedback", "ST010", "teen", {}, {"feedback": {}})
    resp = client.post("/reset")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": {"reset": True}}
    assert store.actions() == []


def test_data_files_are_never_modified(client):
    before = {p.name: p.read_bytes() for p in store.DATA_DIR.glob("*.json")}
    store.record_action("reschedule_session", "P014", "parent", {}, reschedule_entry())
    store.startup()
    client.post("/reset")
    after = {p.name: p.read_bytes() for p in store.DATA_DIR.glob("*.json")}
    assert before == after


@pytest.mark.parametrize("break_link", [
    lambda raw: raw["students"][0].update(coach_id="C02"),             # student points at the wrong coach
    lambda raw: raw["students"][0]["parent_ids"].append("P002"),        # student claims an extra parent
    lambda raw: raw["parents"][1]["student_ids"].append("ST001"),       # parent claims an extra child
    lambda raw: raw["coaches"][1]["student_ids"].append("ST001"),       # coach claims another coach's student
], ids=["student-coach", "student-parent", "parent-student", "coach-student"])
def test_one_sided_links_fail_loading(break_link):
    raw = store.load_raw()
    break_link(raw)
    with pytest.raises(store.DataError):
        store.build(raw)


def test_missing_log_file_means_no_actions():
    store.LOG.unlink()
    assert store.actions() == []
    assert store.next_id("log_feedback", "FB") == "FB-0001"
