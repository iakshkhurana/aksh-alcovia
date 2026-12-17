"""The tools. Each one gets a known Caller and validated args, asks access.py which
students it may touch, and builds its output with views.py.
"""
import re

from . import store, views
from .access import Caller, allowed_students, resolve_student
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
