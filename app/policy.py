"""Programme rules taken from the current FAQs, in one place."""
from datetime import datetime, timedelta

from . import store

# F017 (2026-09-01) replaces F002 (2025-08-10).
RESCHEDULE_NOTICE = timedelta(hours=12)
MAX_RESCHEDULES_PER_MONTH = 3


def in_winter_break(when: datetime) -> bool:
    """F016: no sessions from 30 December to 3 January (programme timezone, inclusive)."""
    d = when.astimezone(store.TZ).date()
    return (d.month == 12 and d.day >= 30) or (d.month == 1 and d.day <= 3)
