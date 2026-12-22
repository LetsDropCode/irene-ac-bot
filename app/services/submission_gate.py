# app/services/submission_gate.py
from calendar import day_name
from datetime import date, datetime, time, timedelta
import logging
from zoneinfo import ZoneInfo

from app.db import get_cursor

SA_TZ = ZoneInfo("Africa/Johannesburg")
TT_DAY = 1  # Tuesday
TT_OPEN = time(17, 0)
TT_CLOSE = time(22, 0)
NEXT_DAY_RESULT_DEADLINE = time(13, 0)
logger = logging.getLogger(__name__)


def _parse_time(value: str, fallback: time) -> time:
    if isinstance(value, time):
        return value
    if not value:
        return fallback

    try:
        hour, minute = value.split(":")[:2]
        return time(int(hour), int(minute))
    except (TypeError, ValueError):
        return fallback


def _get_event_config(event: str, *, strict=False):
    try:
        with get_cursor(commit=False) as cur:
            # Two deployed layouts: the original boolean schema uses
            # PostgreSQL DOW (Sunday=0), while the integer migration seeds
            # Python weekdays (Monday=0). Normalize once at the DB boundary.
            cur.execute("""
                SELECT event, open_time, close_time, active,
                       CASE WHEN pg_typeof(active) = 'boolean'::regtype
                            THEN mod(day_of_week + 6, 7)
                            ELSE day_of_week END AS day_of_week
                FROM event_config
                WHERE event = %s
                  AND active::text IN ('true', '1')
                  AND day_of_week BETWEEN 0 AND 6
                ORDER BY id DESC
                LIMIT 1
            """, (event,))
            return cur.fetchone()
    except Exception:
        if strict:
            raise
        # Database/driver exceptions may contain connection information.
        logger.error("Event configuration lookup failed")
        return None


def _gate_config(event: str, day=None):
    from app.services.club_settings import scheduled
    plan = scheduled(day or datetime.now(SA_TZ).date()) if event == "TT" else None
    if plan:
        return {"cancelled": plan.get("cancelled", False), "exception": plan.get("exception"),
                "day_of_week": list(day_name).index(plan["weekday"]),
                "open_time": time.fromisoformat(plan["opening"]),
                "close_time": time.fromisoformat(plan["closing"]),
                "deadline": time.fromisoformat(plan["deadline"]),
                "reminder": None if plan["reminder"] == "OFF" else time.fromisoformat(plan["reminder"])}
    config = _get_event_config(event)

    if not config:
        return {
            "day_of_week": TT_DAY,
            "open_time": TT_OPEN,
            "close_time": TT_CLOSE,
        }

    return {
        "day_of_week": int(config.get("day_of_week", TT_DAY)),
        "open_time": _parse_time(config.get("open_time"), TT_OPEN),
        "close_time": _parse_time(config.get("close_time"), TT_CLOSE),
    }


def self_correctable_event_date(now=None, event: str = "TT"):
    """Use each event's own schedule, including the Sunday to Monday transition."""
    now = now or datetime.now(SA_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=SA_TZ)
    else:
        now = now.astimezone(SA_TZ)

    yesterday = now.date() - timedelta(days=1)
    previous = _gate_config(event, yesterday)
    current = _gate_config(event, now.date())
    if not previous.get("cancelled") and yesterday.weekday() == previous["day_of_week"] and (
            now.weekday() != current["day_of_week"] or now.time() <= previous.get("deadline", NEXT_DAY_RESULT_DEADLINE)):
        return yesterday
    if not current.get("cancelled") and now.weekday() == current["day_of_week"]:
        return now.date()
    return None


def ensure_tt_open(now=None, event: str = "TT", submission_event_date: date | None = None):
    now = now or datetime.now(SA_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=SA_TZ)
    else:
        now = now.astimezone(SA_TZ)

    config = _gate_config(event, submission_event_date or now.date())
    if config.get("cancelled"):
        return False, config["exception"]
    deadline = config.get("deadline", NEXT_DAY_RESULT_DEADLINE)
    open_time = config["open_time"]
    close_time = config["close_time"]

    # Keep the original event date and its own next-day deadline.
    if submission_event_date == now.date() - timedelta(days=1):
        if submission_event_date.weekday() == config["day_of_week"] and now.time() <= deadline:
            return True, None
        return False, (
            f"⛔ The deadline for the {submission_event_date.day} {submission_event_date.strftime('%B')} TT was "
            f"*{deadline.strftime('%H:%M')}* today."
        )

    if submission_event_date and submission_event_date != now.date():
        return False, "This TT has closed. Contact an admin for a missed TT."
    if now.weekday() != config["day_of_week"]:
        if config.get("exception"):
            return False, config["exception"]
        weekday = day_name[config["day_of_week"]]
        return False, f"⛔ Time Trials only happen on *{weekday}s*."

    if now.time() < open_time:
        return False, f"⏱ Submissions open at *{open_time.strftime('%H:%M')}*."

    if now.time() > close_time:
        return False, f"⏱ Submissions close at *{close_time.strftime('%H:%M')}*."

    return True, None
