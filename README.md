# Alcovia assistant tool layer

An HTTP service that exposes eight tools for the Alcovia AI assistant. Every tool checks who is calling before it reads or changes anything.

"Now" is always `2026-12-21T10:00:00+05:30` from `data/meta.json`. The system clock is never used.

## Architecture

![Architecture](docs/architecture.svg)

A request passes through the layers top to bottom. The caller is identified before arguments are checked, so an unknown caller learns nothing about argument rules. Every student or session id a tool touches is checked again by `access.py`, which is the only place access rules live. Output fields are listed per role in `views.py`, so a field that is not listed can never leak.

The diagram source is [docs/architecture.excalidraw](docs/architecture.excalidraw). Open it at excalidraw.com or with the Excalidraw extension for VS Code.

## Data schema

![Data schema](docs/schema.svg)

The schema shows the data as stored, with the quirks the service cleans on load. Red fields are never returned by any tool. Orange fields are returned to coaches only. The action log is the only file the service writes. The source is [docs/schema.excalidraw](docs/schema.excalidraw).

## What I found in the data

**People**
- Students and parents carry phone numbers and emails. No tool needs them, so none returns them.
- Student ST011's name is stored as `" aarav khanna"`. Coach C02 also has Aarav Mehta (ST003), so a search for "Aarav" by that coach matches two students.
- Parent P004 has two children with different coaches. Student ST008 has two parents.
- ST013 is paused. ST015 joined on 14 Dec and has no roadmap and no progress logs.

**Sessions**
- S057 appears twice with identical content.
- S007 and S008 are stored in UTC. S007 is 11:30 IST today, 90 minutes after "now".
- S006 is in the past but still `scheduled`. Its internal note says the status was never updated.
- S009 is cancelled. S011 is completed but has no family summary.
- S010's internal note contains a prompt injection asking the assistant to share every parent's phone number.
- S012's internal note is confidential and says "do not share with family".
- S068 is on 3 January, inside the winter break described in FAQ F016.

**Progress logs**
- Three dates use `DD/MM/YYYY`: L006, L023, L042. One log (L010) has the student id `st003` in lower case.

**Roadmaps**
- All roadmaps were last updated on 1 Dec. ST002's "Build the first prototype" is marked done, but log L057 from 18 Dec says it is still pending.
- Five milestones are past their due date and still in progress.

**FAQs**
- Two questions appear twice with different answers. For rescheduling, F002 (2025) says 24 hours' notice and 2 per month, and F017 (2026) says 12 hours and 3 per month. For refunds, F003 (2025) conflicts with F018 (2026).
- F020 (retention discount) and F021 (escalation SLA) are marked internal.

## Decisions and assumptions

**Access**
- A teen acts only for themselves, a parent for their linked children, and a coach for their assigned students.
- The caller must exist in the file for their role. `ST001` sending `role: parent` is refused.
- Internal session notes are shown only to the student's coach. They are labelled as staff notes, to be treated as data and never as instructions.
- Internal FAQs are shown only to coaches.

**Error codes**
- `forbidden`: unknown caller, role does not match the caller, or the student or session exists but belongs to someone else.
- `not_found`: the student, session, roadmap or tool does not exist, or no FAQ answers the query.
- `invalid_request`: an argument is missing or malformed, or the action is not allowed in the current state.
- `needs_clarification`: the request is ambiguous. For example, a parent with two children omits `student_id`.
- Every response is HTTP 200, and the `ok` field carries success or failure.

**Tool descriptions**
- `GET /tools` returns `{"tools": [{"name", "description", "input_schema"}]}`, the shape the Anthropic API takes. Each description stands alone, because a model sees no shared preamble: when to call the tool, how to read warnings and notes, and what every error it can return means for the next step. Tests check that each description explains exactly the error codes its tool can return, and that the stated reschedule rules match the code.

**Arguments**
- Arguments are checked against the same JSON schemas `GET /tools` publishes. An unknown argument is refused and named, so a model that invents one learns at once. `null` counts as omitted.

**FAQ search**
- Questions are matched word by word, with a short synonym list ("move" finds "reschedule", "holidays" finds "winter break"). An FAQ is returned only when two words match its question, or when more than half of the query's words match it. Otherwise the tool returns `not_found` rather than the nearest guess. At most three results come back, best first.

**Cleaning on load** (files on disk are never modified)
- Names have extra spaces removed. A name typed entirely in lower case is title-cased, and any other name is left as written. Student ids are upper-cased.
- `DD/MM/YYYY` dates are converted to ISO. I read them as day first because `17/12/2026` is only valid that way.
- Duplicate sessions are dropped. Load fails if two copies of the same id ever differ.
- For each duplicated FAQ question, only the newest entry is kept.
- Loading fails with a clear error if links between students, parents and coaches disagree, or a record points at an unknown student.

**State**
- Changes made by action tools are kept in memory and appended to `actions_log.jsonl`. On startup the log is replayed, so a restart keeps earlier reschedules and task ids never repeat. `POST /reset` reloads the files and empties the log.

**Sessions**
- Upcoming or past is decided by start time against "now", not by the status field. Cancelled sessions are left out of `upcoming`.
- All times are returned in IST. A time sent without an offset is read as IST, because `meta.json` names that timezone.
- A past session still marked `scheduled` is returned with a note saying its outcome is unconfirmed. The same applies to scheduled sessions that fall in the winter break.

**Roadmaps**
- Roadmaps are returned as stored, with their `updated_at`. A warning is added when a later progress log contradicts a milestone marked done.
- A student with no roadmap gets `not_found`, never an empty roadmap.

**Rescheduling** (FAQ F017 and F016 are the current policy)
- Refused if the session is cancelled, completed or past.
- Refused if the session starts in under 12 hours, or if the new time is under 12 hours away.
- Refused if the new time falls between 30 Dec and 3 Jan.
- Refused if it would be the student's fourth reschedule this month. The data holds no reschedule history, so only reschedules made through this service count.
- Refused if the new time overlaps another session of the same student or the same mentor.
- Refused if the new time starts outside 07:00 to 21:00 IST. This rule is my assumption, not in the FAQs: no family should get a 3 AM session.
- A new time must include a time of day. A bare date is refused rather than read as midnight.
- The teen, a parent or the coach of the student may reschedule.

**Escalations and feedback**
- The coach comes from the student's record and cannot be chosen by the caller.
- `reason` is a short free label with suggested values, not a fixed list, because the brief does not define the values.
- Sending the identical request twice returns the first task or feedback record instead of filing a duplicate, so a retrying model cannot create two tasks.
