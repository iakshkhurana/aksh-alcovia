"""The tools. Each one gets a known Caller and validated args, asks access.py which
students it may touch, and builds its output with views.py.
"""
import re
from datetime import timedelta

from . import policy, store, views
from .access import Caller, allowed_students, resolve_session, resolve_student
from .errors import ToolError


# --- list_students ------------------------------------------------------------------

def _name_tokens(text: str) -> list[str]:
    """'Kiara D'Souza' -> ['kiara', 'dsouza']"""
    return [re.sub(r"[^a-z0-9]", "", t) for t in text.casefold().split()]


def _name_matches(query: str, name: str) -> bool:
    """Every word of the query starts some word of the name: 'aarav', 'aarav k', 'dsouza'."""
    words = _name_tokens(name)
    return all(any(w.startswith(q) for w in words) for q in _name_tokens(query) if q)


def list_students(caller: Caller, args: dict) -> dict:
    students = [store.DB["students"][sid] for sid in allowed_students(caller)]
    name = args.get("name")
    if name:
        students = [s for s in students if _name_matches(name, s["name"])]
    return {"students": [views.student(s) for s in students]}


# --- get_roadmap ----------------------------------------------------------------------

_STILL_OPEN = ("pending", "not submitted", "not done", "not finished", "not started")


def _roadmap_warnings(roadmap: dict) -> list[str]:
    """Milestones marked done that a later progress log says are not done."""
    later_logs = [e for e in store.DB["progress_logs"]
                  if e["student_id"] == roadmap["student_id"]
                  and e["date"].isoformat() > roadmap["updated_at"]]
    warnings = []
    for goal in roadmap["goals"]:
        for m in goal["milestones"]:
            if m["status"] != "done":
                continue
            for e in later_logs:
                text = e["text"].casefold()
                if m["title"].casefold() in text and any(p in text for p in _STILL_OPEN):
                    warnings.append(
                        f"Milestone '{m['title']}' ({m['milestone_id']}) is marked done, but a progress "
                        f"log on {e['date'].isoformat()} says: \"{e['text']}\". The roadmap was last "
                        f"updated on {roadmap['updated_at']}, so its status may be out of date.")
    return warnings


def get_roadmap(caller: Caller, args: dict) -> dict:
    sid = resolve_student(caller, args.get("student_id"))
    roadmap = store.DB["roadmaps"].get(sid)
    if roadmap is None:
        raise ToolError("not_found", f"No roadmap has been created for {sid} yet. "
                                     "Do not describe goals or milestones; suggest asking the coach.")
    out = views.roadmap(roadmap)
    warnings = _roadmap_warnings(roadmap)
    if warnings:
        out["warnings"] = warnings
    return out


# --- list_sessions --------------------------------------------------------------------

def list_sessions(caller: Caller, args: dict) -> dict:
    sid = resolve_student(caller, args.get("student_id"))
    sessions = [s for s in store.DB["sessions"].values() if s["student_id"] == sid]
    status = args.get("status")
    if status == "upcoming":
        sessions = [s for s in sessions if s["start"] >= store.NOW and s["status"] != "cancelled"]
    elif status == "past":
        sessions = [s for s in sessions if s["start"] < store.NOW]
    sessions.sort(key=lambda s: (s["start"], s["session_id"]))
    return {"sessions": [views.session(s, caller.role) for s in sessions]}


# --- get_progress ---------------------------------------------------------------------

def get_progress(caller: Caller, args: dict) -> dict:
    sid = resolve_student(caller, args.get("student_id"))
    start, end = args.get("from"), args.get("to")
    if start and end and start > end:
        raise ToolError("invalid_request", "'from' must be on or before 'to'.")
    entries = [e for e in store.DB["progress_logs"]
               if e["student_id"] == sid
               and (start is None or e["date"] >= start)
               and (end is None or e["date"] <= end)]
    entries.sort(key=lambda e: (e["date"], e["log_id"]))
    return {"entries": [views.progress_entry(e) for e in entries]}


# --- search_faqs ----------------------------------------------------------------------

_STOPWORDS = set("""a an and are at be by can could do does for from get got have how i if in is it
    me my of on or our the there this to was we what when where which who why will with would you your
    about any he her his she they them their tell please know want need much many""".split())

# Words families use, mapped to the words the FAQs use.
_SYNONYMS = {
    "move": "reschedule", "shift": "reschedule", "postpone": "reschedule", "rebook": "reschedule",
    "money": "refund", "cost": "payment", "price": "payment", "fee": "payment", "fees": "payment",
    "pay": "payment", "instalment": "payment", "emi": "payment", "upi": "payment",
    "holiday": "break", "holidays": "break", "vacation": "break", "christmas": "break",
    "sibling": "sibling", "brother": "sibling", "sister": "sibling",
    "duration": "long", "minutes": "long", "length": "long",
    "message": "contact", "reach": "contact", "talk": "contact",
    "miss": "misses", "missed": "misses", "skip": "misses", "absent": "misses",
    "privacy": "protected", "safe": "protected", "secure": "protected",
    "certificate": "certificate", "college": "university",
}


def _terms(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.casefold())
    return {_SYNONYMS.get(w, w) for w in words if w not in _STOPWORDS}


def _hit(term: str, words: set[str]) -> bool:
    """Exact word, or a shared stem of 4+ letters ('reschedul' ~ 'reschedule', 'session' ~ 'sessions')."""
    return any(term == w or (min(len(term), len(w)) >= 4 and (w.startswith(term) or term.startswith(w)))
               for w in words)


def search_faqs(caller: Caller, args: dict) -> dict:
    query = _terms(args["query"])
    if not query:
        raise ToolError("invalid_request", "The query has no searchable words. Pass the user's question.")
    scored = []
    for f in store.DB["faqs"]:
        if f["audience"] != "all" and caller.role != "coach":
            continue  # internal staff FAQs
        question, answer = _terms(f["question"]), _terms(f["answer"] + " " + f["category"])
        in_question = {t for t in query if _hit(t, question)}
        in_answer = {t for t in query if _hit(t, answer)}
        covered = in_question | in_answer
        if not in_question and len(in_answer) < 2:
            continue
        if len(in_question) < 2 and len(query) > 1 and len(covered) * 2 <= len(query):
            continue  # weak match: at least half of the question is about something else
        scored.append((3 * len(in_question) + len(in_answer), f["updated_at"], f))
    if not scored:
        raise ToolError("not_found", "No FAQ answers this question. Do not answer from general knowledge; "
                                     "say you are not sure and offer to escalate to the coach.")
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return {"results": [views.faq(f) for _, _, f in scored[:3]]}


# --- reschedule_session -------------------------------------------------------------
# Order matters: access first, then every check, and only then the change and the log
# line, all under one lock so two calls cannot both pass a limit.

def _fmt(when) -> str:
    return when.astimezone(store.TZ).strftime("%a %d %b %Y, %H:%M IST")


def _overlaps(a_start, a_minutes, b_start, b_minutes) -> bool:
    return a_start < b_start + timedelta(minutes=b_minutes) and b_start < a_start + timedelta(minutes=a_minutes)


def _clash(session: dict, new_start) -> dict | None:
    """Another live session of the same student or the same mentor at the new time."""
    for other in store.DB["sessions"].values():
        if other is session or other["status"] == "cancelled":
            continue
        if other["student_id"] != session["student_id"] and other["mentor_id"] != session["mentor_id"]:
            continue
        if _overlaps(new_start, session["duration_min"], other["start"], other["duration_min"]):
            return other
    return None


def _reschedules_this_month(student_id: str) -> int:
    month = store.NOW.strftime("%Y-%m")
    return sum(1 for e in store.actions("reschedule_session")
               if e["result"]["session"]["student_id"] == student_id and e["at"].startswith(month))


def _refuse(message: str) -> ToolError:
    return ToolError("invalid_request", message)


def reschedule_session(caller: Caller, args: dict) -> dict:
    with store.lock:
        session = resolve_session(caller, args["session_id"])
        try:
            new_start = store.parse_datetime(args["new_datetime"]).astimezone(store.TZ)
        except (ValueError, OverflowError):  # OverflowError: a time at the edge of the calendar
            raise _refuse("new_datetime must be an ISO 8601 date and time, e.g. 2026-12-28T17:30:00+05:30. "
                          "Confirm the exact day and time with the user first.")

        if session["status"] == "cancelled":
            raise _refuse("This session was cancelled, so it cannot be moved. Offer to escalate to the coach "
                          "to book a new one.")
        if session["status"] == "completed" or session["start"] < store.NOW:
            raise _refuse("This session is in the past, so it cannot be moved.")
        if session["start"] - store.NOW < policy.RESCHEDULE_NOTICE:
            raise _refuse(f"This session starts at {_fmt(session['start'])}, less than 12 hours from now. "
                          "Sessions need 12 hours' notice to reschedule (FAQ F017). Offer to escalate to the coach.")
        if new_start == session["start"]:
            raise _refuse("The new time is the same as the current time.")
        if new_start < store.NOW:
            raise _refuse("The new time is in the past.")
        if new_start - store.NOW < policy.RESCHEDULE_NOTICE:
            raise _refuse("The new time must be at least 12 hours from now (FAQ F017).")
        if policy.in_winter_break(new_start):
            raise _refuse("There are no sessions from 30 December to 3 January (FAQ F016). Pick another day.")
        if not policy.within_session_hours(new_start):
            raise _refuse("Sessions start between 07:00 and 21:00 IST. Pick a time in that window.")
        used = _reschedules_this_month(session["student_id"])
        if used >= policy.MAX_RESCHEDULES_PER_MONTH:
            raise _refuse(f"This student has already rescheduled {used} sessions this month, the maximum "
                          "(FAQ F017). Offer to escalate to the coach.")
        clash = _clash(session, new_start)
        if clash is not None:
            whose = "the student" if clash["student_id"] == session["student_id"] else "the mentor"
            raise _refuse(f"The new time overlaps another session of {whose} at {_fmt(clash['start'])}. "
                          "Pick a different time.")

        previous = session["start"]
        session["start"] = new_start
        out = {"session": views.session(session, caller.role)}
        store.record_action("reschedule_session", caller.id, caller.role, args,
                            {"session": views.session(session, "teen"),
                             "previous_start": previous.astimezone(store.TZ).isoformat()})
        return out


# --- escalate_to_coach and log_feedback ---------------------------------------------
# Repeating an identical request returns the record already created instead of a
# second one, so a model that retries does not file the same task twice.

def _already_logged(tool: str, caller: Caller, args: dict) -> dict | None:
    for e in store.actions(tool):
        if e["caller_id"] == caller.id and e["role"] == caller.role and e["args"] == args:
            return e["result"]
    return None


def escalate_to_coach(caller: Caller, args: dict) -> dict:
    with store.lock:
        sid = resolve_student(caller, args["student_id"])
        clean = {"student_id": sid, "reason": args["reason"], "summary": args["summary"]}
        existing = _already_logged("escalate_to_coach", caller, clean)
        if existing:
            return existing
        task = {"task_id": store.next_id("escalate_to_coach", "T"), "student_id": sid,
                "coach_id": store.DB["students"][sid]["coach_id"], "reason": clean["reason"]}
        result = {"task": task}
        store.record_action("escalate_to_coach", caller.id, caller.role, clean, result)
        return result


def log_feedback(caller: Caller, args: dict) -> dict:
    with store.lock:
        sid = resolve_student(caller, args["student_id"])
        clean = {"student_id": sid, "text": args["text"]}
        existing = _already_logged("log_feedback", caller, clean)
        if existing:
            return existing
        result = {"feedback": {"feedback_id": store.next_id("log_feedback", "FB"), "student_id": sid}}
        store.record_action("log_feedback", caller.id, caller.role, clean, result)
        return result
