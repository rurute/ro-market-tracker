"""Pure scheduling decisions. Times are naive JST ISO strings."""
import math
from datetime import datetime, timedelta

GUARD = timedelta(hours=2, minutes=45)
DUE_SLACK = timedelta(minutes=15)
CHECK_EVERY = timedelta(hours=1)
MIN_INTERVAL_H = 3
MAX_INTERVAL_H = 6
TARGET_NEW_TRADES = 300
PAUSE_AFTER = timedelta(days=60)
JOB_STALE_H = 2
OVERDUE_GRACE_H = 6
SEARCH_TTL = timedelta(days=7)
THREE_HOUR_GAP_H = 2.5


def _dt(iso):
    return datetime.fromisoformat(iso)


def add_hours(iso, hours):
    return (_dt(iso) + timedelta(hours=hours)).isoformat(timespec="seconds")


def guard_allows(last_attempt_at, now):
    if last_attempt_at is None:
        return True
    return _dt(now) - _dt(last_attempt_at) >= GUARD


def due_at(next_due_at, last_attempt_at):
    """When the item becomes due, or None when it may be fetched at any time."""
    if next_due_at is None or last_attempt_at is None:
        return next_due_at
    # next_due_at may have been stored under a longer cap (it was 24 hours).
    return min(next_due_at, add_hours(last_attempt_at, MAX_INTERVAL_H), key=_dt)


def is_due(next_due_at, run_start, last_attempt_at=None):
    due = due_at(next_due_at, last_attempt_at)
    return due is None or _dt(due) <= _dt(run_start) + DUE_SLACK


def next_check_at(due, job_last_run_at, now):
    """The hourly check that will fetch an item due at `due` (None: any time), counted from the last one.

    None when no check has run yet, or when that check should already have run and is late.
    """
    if job_last_run_at is None:
        return None
    last = _dt(job_last_run_at)
    checks = 1 if due is None else max(1, math.ceil((_dt(due) - DUE_SLACK - last) / CHECK_EVERY))
    at = last + checks * CHECK_EVERY
    return at.isoformat(timespec="seconds") if at > _dt(now) else None


def next_interval_hours(inserted, since, attempt_at, gap):
    if gap != "none" or since is None:
        return float(MIN_INTERVAL_H)
    elapsed_h = (_dt(attempt_at) - _dt(since)).total_seconds() / 3600
    if elapsed_h <= 0:
        return float(MIN_INTERVAL_H)
    if inserted == 0:
        return float(MAX_INTERVAL_H)
    rate = inserted / elapsed_h
    return float(min(MAX_INTERVAL_H, max(MIN_INTERVAL_H, TARGET_NEW_TRADES / rate)))


def should_pause(last_viewed_at, now):
    if last_viewed_at is None:
        return False
    return _dt(now) - _dt(last_viewed_at) >= PAUSE_AFTER


def item_overdue(last_success_at, interval_hours, added_at, resumed_at, now):
    grace = timedelta(hours=OVERDUE_GRACE_H)
    if last_success_at is None:
        base = max(_dt(added_at), _dt(resumed_at)) if resumed_at else _dt(added_at)
        return _dt(now) > base + grace
    base = max(_dt(last_success_at), _dt(resumed_at)) if resumed_at else _dt(last_success_at)
    return _dt(now) > base + timedelta(hours=interval_hours or MIN_INTERVAL_H) + grace


def item_alert(status, last_attempt_ok, last_attempt_at, resumed_at, overdue):
    if status != "active":
        return False
    if overdue:
        return True
    if last_attempt_ok == 0:
        return (resumed_at is None
                or (last_attempt_at is not None
                    and _dt(last_attempt_at) >= _dt(resumed_at)))
    return False


def job_stale(job_last_run_at, now):
    if job_last_run_at is None:
        return False
    return _dt(now) - _dt(job_last_run_at) > timedelta(hours=JOB_STALE_H)


def three_hour_schedule_suspected(job_starts_desc):
    if len(job_starts_desc) < 3:
        return False
    a, b, c = (_dt(x) for x in job_starts_desc[:3])
    gap = timedelta(hours=THREE_HOUR_GAP_H)
    return a - b >= gap and b - c >= gap
