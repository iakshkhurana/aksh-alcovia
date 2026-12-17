# Alcovia assistant tool layer

An HTTP service with eight tools for the Alcovia assistant. Every tool checks who is calling before it reads or changes anything. "Now" is `2026-12-21T10:00:00+05:30` from `data/meta.json`, never the system clock.

## Run

Python 3.11 or newer (tested on 3.14).

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

```bash
curl -X POST localhost:8000/tools/list_students -H 'content-type: application/json' \
     -d '{"caller_id": "P001", "role": "parent", "args": {}}'
```

## Tests

`pytest` runs 538 tests in about 20 seconds and covers every line and branch of `app/`. The files to read first:

- `test_privacy.py` sends every caller to every tool for every student. No response may reach another family or contain a phone number, email or internal note.
- `test_scenarios.py` plays the brief's questions as conversations, such as a parent of two asking to move Thursday's session.
- `test_reschedule.py` lists every refusal rule, and checks that a refused call changes nothing and writes nothing.

## What I found and what the service does

| Found in the data | What the service does |
|---|---|
| Phone numbers and emails on students, parents and coaches | Never returned. Every output is built from a list of allowed fields. |
| S010's internal note holds a prompt injection. S012's note is confidential. | Internal notes go only to the student's coach, described as data and never instructions. |
| S007 and S008 are stored in UTC. S007 is 11:30 IST today. | Times are parsed with their offset and returned in IST. S007 is the next session. |
| S006 is past but still `scheduled` | Listed as past, with a note that its outcome is unconfirmed. |
| S009 is cancelled | Left out of `upcoming`, and cannot be rescheduled. |
| S057 appears twice | Kept once. Loading fails if two copies ever differ. |
| S068 is on 3 Jan, inside the winter break (F016) | Returned with a note that it may not go ahead. |
| Log dates in `DD/MM/YYYY` (L006, L023, L042) and a student id `st003` (L010) | Fixed on load. Dates are read day first, because `17/12/2026` only works that way. |
| ST011 is `" aarav khanna"`, and coach C02 has two Aaravs | Name cleaned. A name search returns both, and the model is told to ask. |
| ST015 has no roadmap and no logs | `get_roadmap` returns `not_found`. `get_progress` returns an empty list. |
| ST002's prototype is marked done, but log L057 (18 Dec) says it is pending | The roadmap is returned with a warning that it may be out of date. |
| F002 vs F017 (rescheduling) and F003 vs F018 (refunds) conflict | The newest wins: 12 hours' notice, 3 per month, pro-rata refund. |
| F020 and F021 are internal | Shown to coaches only. |
| P004 has two children with different coaches | Omitting `student_id` returns `needs_clarification`. Escalations go to each child's own coach. |

## Decisions and assumptions

- **Access.** A teen acts for themselves, a parent for their linked children, a coach for their assigned students. The caller must exist under the role they claim. All of these rules live in `app/access.py`.
- **Error codes.** `forbidden` means an unknown caller, or a student or session that belongs to someone else. `not_found` means the id, roadmap or FAQ answer does not exist. `invalid_request` means a bad argument, or an action the rules do not allow. `needs_clarification` means the caller has several students and named none. Every response is HTTP 200.
- **Sessions.** Upcoming or past is decided by start time, not by status. A time without an offset is read as IST. A bare date is refused rather than read as midnight.
- **Rescheduling** is refused for cancelled, completed or past sessions, and when either the session or the new time is under 12 hours away. It is refused in the winter break, and when the new time overlaps another session of the student or mentor. It is refused for a fourth reschedule of a student in a month, counted from this service's log because the data holds no history. It is refused outside 07:00 to 21:00 IST, which is my assumption, not an FAQ rule. The teen, a parent or the coach may reschedule.
- **Escalations and feedback.** The coach comes from the student's record and cannot be chosen. `reason` is a free label with suggested values, because the brief defines none. Every successful call is logged with its own id, as the brief requires, so the tool description tells the model to call once per request.
- **Arguments.** They are checked against the schemas `GET /tools` publishes. Unknown arguments are refused by name, `null` counts as omitted, and every text field has a length limit.
- **FAQ search** matches words plus a short synonym list. It returns `not_found` rather than a weak match.
- **State.** Changes live in memory and in `actions_log.jsonl`. Startup replays the log, so a restart keeps reschedules and ids never repeat. `POST /reset` reloads the files and empties the log.
- **`GET /tools`** returns `{"tools": [{"name", "description", "input_schema"}]}`. Each description stands alone and explains every error its tool can return. Tests keep the stated rules in step with the code.

## Not done

- The action log is a JSON-lines file, which is enough for one process but not for several.
- `caller_id` and `role` are trusted, as the brief says. A real deployment would verify them before this layer.
- There is no mentor availability data, so a new time is only checked against known sessions.
- FAQ search is keyword based. An embedding search would handle paraphrases better.

## Diagrams

![Architecture](docs/architecture.svg)

![Data schema](docs/schema.svg)

Red fields are never returned and orange fields reach coaches only. Sources: [architecture](docs/architecture.excalidraw), [schema](docs/schema.excalidraw).
