"""Programme rules taken from the current FAQs, in one place."""
from datetime import datetime, time, timedelta

from . import store

# F017 (2026-09-01) replaces F002 (2025-08-10).
RESCHEDULE_NOTICE = timedelta(hours=12)
MAX_RESCHEDULES_PER_MONTH = 3

# Assumption, not in the FAQs: sessions for teens start between 07:00 and 21:00 programme time.
EARLIEST_START = time(7, 0)
LATEST_START = time(21, 0)


def within_session_hours(when: datetime) -> bool:
    t = when.astimezone(store.TZ).time()
    return EARLIEST_START <= t <= LATEST_START


def in_winter_break(when: datetime) -> bool:
    """F016: no sessions from 30 December to 3 January (programme timezone, inclusive)."""
    d = when.astimezone(store.TZ).date()
    return (d.month == 12 and d.day >= 30) or (d.month == 1 and d.day <= 3)
