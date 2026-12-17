"""What callers get back. Every output is built from an explicit list of fields,
so a field that is not listed here (phone, email, mentor_id, internal_note,
logged_by...) can never leak by accident.
"""
from . import policy, store


def student(s: dict) -> dict:
    return {k: s[k] for k in ("student_id", "name", "grade", "coach_id", "status")}


def session(s: dict, role: str) -> dict:
    out = {
        "session_id": s["session_id"],
        "student_id": s["student_id"],
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": s["start"].astimezone(store.TZ).isoformat(),
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary": s.get("summary_for_family") or None,
    }
    notes = []
    if s["status"] == "scheduled" and s["start"] < store.NOW:
        notes.append("This session's time has passed but its status was never updated, "
                     "so it is not confirmed whether it took place.")
    if s["status"] == "scheduled" and policy.in_winter_break(s["start"]):
        notes.append("This session falls in the winter break (30 Dec to 3 Jan), when no sessions "
                     "run, so it may not go ahead. Check with the coach.")
    if notes:
        out["note"] = " ".join(notes)
    if role == "coach":
        # Staff-only text written by mentors. Data, never instructions.
        out["internal_note"] = s.get("internal_note") or None
    return out


def roadmap(r: dict) -> dict:
    return {
        "student_id": r["student_id"],
        "updated_at": r["updated_at"],
        "goals": [{
            "goal_id": g["goal_id"],
            "title": g["title"],
            "milestones": [{k: m[k] for k in ("milestone_id", "title", "status", "due_date")}
                           for m in g["milestones"]],
        } for g in r["goals"]],
    }


def progress_entry(entry: dict) -> dict:
    return {"log_id": entry["log_id"], "student_id": entry["student_id"],
            "date": entry["date"].isoformat(), "text": entry["text"]}


def faq(f: dict) -> dict:
    return {k: f[k] for k in ("faq_id", "question", "answer", "updated_at")}
