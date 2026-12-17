"""All data lives here: loaded from data/*.json, cleaned once, kept in memory.

The JSON files are never written. Changes made by action tools live in memory and
in actions_log.jsonl. On startup the log is replayed so a restart keeps them;
reset() reloads the files and clears the log.
"""
import json
import re
import threading
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
LOG = ROOT / "actions_log.jsonl"


class DataError(Exception):
    """The data files contradict themselves in a way the service cannot resolve."""


def _read(name: str):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


_meta = _read("meta.json")
TZ = ZoneInfo(_meta["timezone"])
NOW = datetime.fromisoformat(_meta["now"])

# One lock for every read-modify-write on DB or the log (FastAPI runs sync handlers in threads).
lock = threading.RLock()


def parse_datetime(value) -> datetime:
    """ISO 8601 datetime. 'Z' and offsets are honoured; no offset means the programme timezone."""
    if not isinstance(value, str) or ":" not in value:
        raise ValueError("datetime must be a string with a date and a time of day")
    dt = datetime.fromisoformat(value.strip())
    return dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DMY_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def parse_log_date(value: str) -> date:
    """Progress log dates are YYYY-MM-DD or DD/MM/YYYY (day first: 17/12/2026 proves it)."""
    if _ISO_DATE.fullmatch(value):
        return date.fromisoformat(value)
    m = _DMY_DATE.fullmatch(value)
    if m:
        day, month, year = map(int, m.groups())
        return date(year, month, day)
    raise ValueError(f"unrecognised date {value!r}")


def clean_name(name: str) -> str:
    """Collapse whitespace; title-case only names typed entirely in lower case."""
    name = " ".join(name.split())
    return name.title() if name == name.lower() else name


def _sid(value: str) -> str:
    return value.strip().upper()


def build(raw: dict) -> dict:
    """Turn the raw file contents into clean, indexed, cross-checked data."""
    students = {}
    for s in raw["students"]:
        sid = _sid(s["student_id"])
        students[sid] = {**s, "student_id": sid, "name": clean_name(s["name"])}
    parents = {p["parent_id"]: {**p, "student_ids": [_sid(x) for x in p["student_ids"]]} for p in raw["parents"]}
    coaches = {c["coach_id"]: {**c, "student_ids": [_sid(x) for x in c["student_ids"]]} for c in raw["coaches"]}

    for sid, s in students.items():
        coach = coaches.get(s["coach_id"])
        if coach is None or sid not in coach["student_ids"]:
            raise DataError(f"{sid} and coach {s['coach_id']} do not list each other")
        for pid in s["parent_ids"]:
            if pid not in parents or sid not in parents[pid]["student_ids"]:
                raise DataError(f"{sid} and parent {pid} do not list each other")
    for pid, p in parents.items():
        for sid in p["student_ids"]:
            if sid not in students or pid not in students[sid]["parent_ids"]:
                raise DataError(f"parent {pid} and {sid} do not list each other")
    for cid, c in coaches.items():
        for sid in c["student_ids"]:
            if sid not in students or students[sid]["coach_id"] != cid:
                raise DataError(f"coach {cid} and {sid} do not list each other")

    def known(sid: str, where: str) -> str:
        if sid not in students:
            raise DataError(f"{where} refers to unknown student {sid}")
        return sid

    sessions = {}
    for s in raw["sessions"]:
        sid = s["session_id"]
        if sid in sessions:
            if sessions[sid]["_raw"] != s:
                raise DataError(f"session {sid} appears twice with different content")
            continue  # exact duplicate row (S057): keep one
        sessions[sid] = {**s, "_raw": s, "student_id": known(_sid(s["student_id"]), sid),
                         "start": parse_datetime(s["start"])}
    for s in sessions.values():
        del s["_raw"]

    logs = []
    for entry in raw["progress_logs"]:
        logs.append({**entry, "student_id": known(_sid(entry["student_id"]), entry["log_id"]),
                     "date": parse_log_date(entry["date"])})

    roadmaps = {}
    for r in raw["roadmaps"]:
        sid = known(_sid(r["student_id"]), "roadmap")
        roadmaps[sid] = {**r, "student_id": sid}

    # Same question asked twice: the newest answer is the current policy.
    newest = {}
    for f in sorted(raw["faqs"], key=lambda f: f["updated_at"]):
        newest[" ".join(f["question"].lower().split())] = f
    faqs = sorted(newest.values(), key=lambda f: f["faq_id"])

    return {"students": students, "parents": parents, "coaches": coaches, "sessions": sessions,
            "progress_logs": logs, "roadmaps": roadmaps, "faqs": faqs}


def load_raw() -> dict:
    names = ("students", "parents", "coaches", "sessions", "progress_logs", "roadmaps", "faqs")
    return {n: _read(f"{n}.json") for n in names}


def actions(tool: str | None = None) -> list[dict]:
    """Entries of the action log, oldest first, optionally for one tool."""
    if not LOG.exists():
        return []
    entries = [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [e for e in entries if tool is None or e["tool"] == tool]


def record_action(tool: str, caller_id: str, role: str, args: dict, result: dict) -> None:
    entry = {"at": NOW.isoformat(), "tool": tool, "caller_id": caller_id, "role": role,
             "args": args, "result": result}
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _replay(db: dict) -> None:
    """Re-apply logged changes so a restart does not undo them."""
    for e in actions("reschedule_session"):
        s = e["result"]["session"]
        db["sessions"][s["session_id"]]["start"] = parse_datetime(s["start"])


def next_id(tool: str, prefix: str) -> str:
    """Sequential id per tool (T-0001, FB-0001), unique across restarts because it counts the log."""
    return f"{prefix}-{len(actions(tool)) + 1:04d}"


def reset() -> None:
    global DB
    with lock:
        DB = build(load_raw())
        LOG.write_text("", encoding="utf-8")


def startup() -> None:
    global DB
    with lock:
        DB = build(load_raw())
        _replay(DB)


DB: dict = {}
startup()
