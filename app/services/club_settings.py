"""Versioned club settings. Each TT week uses the plan in force on Monday."""
from calendar import day_name
from datetime import datetime, timedelta, time
import json
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from psycopg2 import OperationalError
from psycopg2.extras import Json
from app.db import get_cursor

TZ = ZoneInfo("Africa/Johannesburg")
LINKS = {"shop": "https://store126837536.shop.netcash.co.za/products",
         "league": "https://iac-league-web.onrender.com"}
LABELS = {"weekday": "TT day", "opening": "Open", "closing": "Close",
          "deadline": "Next-day deadline", "reminder": "Next-day reminder",
          "shop": "Shop", "league": "League"}
PREFIX = "ADMIN_SETTINGS|"


def monday(day):
    return day - timedelta(days=day.weekday())


def validate(values):
    if set(values) != set(LABELS) or not all(isinstance(v, str) for v in values.values()):
        raise ValueError("Check all fields and reopen SETTINGS.")
    v = {k: value.strip() for k, value in values.items()}
    if v["weekday"] not in day_name:
        raise ValueError("Use a full weekday, e.g. Tuesday.")
    for field in ("opening", "closing", "deadline", "reminder"):
        if field == "reminder" and v[field].upper() == "OFF":
            v[field] = "OFF"
        elif not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", v[field]):
            raise ValueError(f"{LABELS[field]} needs 24-hour HH:MM, e.g. 17:00.")
    if v["opening"] >= v["closing"]:
        raise ValueError("Closing must be later than opening on the same day.")
    if v["reminder"] != "OFF":
        start, end = (time.fromisoformat(v[k]) for k in ("reminder", "deadline"))
        if end.hour * 60 + end.minute - start.hour * 60 - start.minute < 5:
            raise ValueError("Allow at least 5 minutes before the deadline for the reminder, or use OFF.")
    for key, url in LINKS.items():
        host = urlsplit(url).netloc
        if not re.fullmatch(r"https://" + re.escape(host) + r"(?:/[a-zA-Z0-9_./~-]*)?", v[key]) or len(v[key]) > 220:
            raise ValueError(f"Use https://{host} with a public path and no tracking or query parameters.")
    return v


def reporting_ready(now):
    """Defer month-end reports while the previous month's last TT is still open."""
    if now.day != 1:
        return True
    yesterday = now.date() - timedelta(days=1)
    plan = scheduled(yesterday)
    return (not plan or yesterday.weekday() != list(day_name).index(plan["weekday"])
            or now.time() > time.fromisoformat(plan["deadline"]))


def check_transition(new, today):
    if new["weekday"] == "Monday":
        current = scheduled(today) or baseline()
        if current["weekday"] == "Sunday" and new["opening"] <= current["deadline"]:
            raise ValueError("Monday opening must be after Sunday's late deadline.")


def baseline():
    from app.services.submission_gate import _get_event_config
    row = _get_event_config("TT", strict=True) or {}
    return dict(LINKS, weekday=day_name[int(row.get("day_of_week", 1))],
                opening=str(row.get("open_time") or "17:00")[:5],
                closing=str(row.get("close_time") or "22:00")[:5],
                deadline="13:00", reminder="11:00")


def versions():
    try:
        with get_cursor(False) as cur:
            cur.execute("""SELECT DISTINCT ON (effective_monday) effective_monday, settings
                           FROM club_settings_history ORDER BY effective_monday DESC, revision DESC""")
            plans = cur.fetchall()
            cur.execute("""SELECT DISTINCT ON (starts) starts AS effective_monday, value AS settings,
                                  true AS special FROM club_updates WHERE topic='week'
                           ORDER BY starts DESC, revision DESC""")
            return [row for row in cur.fetchall() if row["settings"]] + plans
    except OperationalError:
        # Unit tests run without PostgreSQL. Never silently ignore live settings.
        from app.config import ENV
        if ENV != "test":
            raise
        return []


def scheduled(day, history=None):
    rows = versions() if history is None else history
    return next((r["settings"] for r in rows if
                 (r["effective_monday"] == monday(day) if r.get("special") else r["effective_monday"] <= day)), None)


def event_for_week(day, history=None):
    plan = scheduled(day, history)
    return monday(day) + timedelta(days=list(day_name).index(plan["weekday"]) if plan else 1)


def link(key):
    rows = [r for r in versions() if not r.get("special")]
    return (rows[0]["settings"] if rows else LINKS)[key]


def read(cur):
    cur.execute("SELECT * FROM club_settings_history ORDER BY revision DESC LIMIT 5")
    rows = cur.fetchall()
    return (rows[0]["revision"], rows[0]["settings"], rows) if rows else (0, baseline(), [])


def changes(old, new):
    return "\n".join(f"{label}: {old[k]} → {new[k]}" for k, label in LABELS.items() if old[k] != new[k])


def save(sender, member_id, state):
    require_admin(sender)
    with get_cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(733120261222)")
        cur.execute("""SELECT profile_state FROM members WHERE id=%s AND phone=%s AND popia_acknowledged
                       AND profile_state=%s FOR UPDATE""", (member_id, sender, state))
        if not cur.fetchone() or not state.startswith(PREFIX):
            raise ValueError("This preview has ended. Open SETTINGS again.")
        draft = json.loads(state[len(PREFIX):])
        revision, old, _ = read(cur)
        now = datetime.now(TZ)
        effective = monday(now.date()) + timedelta(days=7)
        if (draft["revision"] != revision or draft["old"] != old or draft["expires"] <= now.timestamp()
                or draft["effective"] != effective.isoformat() or "new" not in draft):
            raise ValueError("Settings changed or this preview expired. Open SETTINGS again.")
        new = validate(draft["new"])
        check_transition(new, now.date())
        if new == old:
            raise ValueError("Nothing changed.")
        cur.execute("""INSERT INTO club_settings_history(admin_id,effective_monday,before_values,settings)
                       VALUES(%s,%s,%s,%s) RETURNING revision""", (member_id, effective, Json(old), Json(new)))
        saved = cur.fetchone()["revision"]
        cur.execute("UPDATE members SET profile_state=NULL WHERE id=%s", (member_id,))
        return saved


def require_admin(sender):
    from app.services.admin_workflow_service import require_admin as check
    check(sender)
