"""Immutable, scoped revisions for one-off TT weeks and club messages."""
from calendar import day_name
from datetime import date, datetime, timedelta
import json
import re

from psycopg2 import OperationalError
from psycopg2.extras import Json
from app import config
from app.db import get_cursor
from app.services import club_settings as base

PREFIX = "ADMIN_UPDATE|"
DEFAULT_TARGETS = (1, 5, 10, 25, 50, 100)
TITLES = {"cancel": "Cancel a TT", "holiday": "Holiday exception", "targets": "Milestones",
          "welcome": "Welcome message", "notice": "Club announcement"}
DATES = {"cancel", "holiday", "notice"}


def today():
    return datetime.now(base.TZ).date()


def latest(topic, day=None):
    try:
        with get_cursor(False) as cur:
            cur.execute("""SELECT value FROM club_updates WHERE topic=%s AND starts<=%s
                           ORDER BY revision DESC LIMIT 1""", (topic, day or today()))
            row = cur.fetchone()
            return row["value"] if row else {}
    except OperationalError:
        if config.ENV != "test":
            raise
        return {}


def targets(day=None):
    return tuple(latest("targets", day).get("targets", DEFAULT_TARGETS))


def welcome():
    text = latest("welcome").get("text")
    return text + "\n\n" if text else ""


def bulletin(day=None):
    day = day or today()
    notice = latest("notice", day)
    parts = []
    history = base.versions()
    for week in (day, day + timedelta(days=7)):
        plan = base.scheduled(week, history)
        if plan and plan.get("exception"):
            parts.append(plan["exception"])
    if notice and day.isoformat() <= notice["until"]:
        parts.append("📣 " + notice["text"])
    return "\n\n".join(parts) + ("\n\n" if parts else "")


def describe(value):
    if not value:
        return "Default"
    if "exception" in value:
        return value["exception"]
    if "targets" in value:
        return ", ".join(map(str, value["targets"]))
    return value["text"] + (f" (through {value['until']})" if "until" in value else "")


def parse_day(raw):
    try:
        return datetime.strptime(raw, "%d/%m/%Y" if "/" in raw else "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise ValueError("Use a date like 2027-01-05 or 05/01/2027.") from None


def regular(day):
    plan = base.scheduled(day, [r for r in base.versions() if not r.get("special")])
    return plan or base.baseline()


def make(kind, raw, when, now):
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 300:
        raise ValueError("Enter 1–300 characters.")
    text = raw.strip()
    day = parse_day(when) if kind in DATES else now
    if day < now:
        raise ValueError("Choose today or a future date.")
    if kind in {"welcome", "notice"}:
        if text.upper() == "CLEAR":
            return kind, now, {}
        if re.search(r"https?://|www\.|[\x00-\x08\x0b-\x1f]", text, re.I):
            raise ValueError("Use plain text. Manage website links in Edit settings.")
        return kind, now, dict(text=text, **({"until": day.isoformat()} if kind == "notice" else {}))
    if kind == "targets":
        if not re.fullmatch(r"[0-9]{1,5}(?:\s*,\s*[0-9]{1,5}){0,24}", text):
            raise ValueError("Enter up to 25 comma-separated attendance counts.")
        counts = list(map(int, text.split(",")))
        if counts != sorted(set(counts)) or counts[0] < 1:
            raise ValueError("Use unique positive counts in increasing order.")
        return kind, base.monday(now) + timedelta(days=7), {"targets": counts}
    if kind not in {"cancel", "holiday"}:
        raise ValueError("Choose a club setting.")
    week = base.monday(day)
    current = base.event_for_week(day)
    if current < now:
        raise ValueError("That week's TT has passed.")
    plan = dict(regular(day))
    normal = week + timedelta(days=list(day_name).index(plan["weekday"]))
    if text.upper() == "RESET":
        if normal < now:
            raise ValueError("The normal event date has passed.")
        return "week", week, {}
    if kind == "cancel":
        if day != current:
            raise ValueError(f"Select this week's TT date, {current}.")
        if re.search(r"https?://|www\.|[\x00-\x1f]", text, re.I):
            raise ValueError("Use a single line of plain text for the reason.")
        if len(text) > 100:
            raise ValueError("Keep the cancellation reason under 101 characters.")
        plan.update(weekday=day_name[day.weekday()], cancelled=True, reminder="OFF",
                    exception=f"⛔ TT cancelled · {day} · {text}")
    else:
        hours = text.split()
        if len(hours) != 2:
            raise ValueError("Enter opening and closing times, e.g. 07:00 10:00.")
        plan.update(weekday=day_name[day.weekday()], opening=hours[0], closing=hours[1])
        plan = base.validate(plan)
        plan["exception"] = f"📅 Special TT · {day} · {hours[0]}–{hours[1]} SAST"
    return "week", week, plan


def snapshot(cur):
    cur.execute("""SELECT (SELECT coalesce(max(revision),0) FROM club_updates) AS extra,
                   (SELECT coalesce(max(revision),0) FROM club_settings_history) AS regular""")
    row = cur.fetchone()
    return [row["extra"], row["regular"]]


def previous(cur, topic, start):
    cur.execute("""SELECT value FROM club_updates WHERE topic=%s AND (%s!='week' OR starts=%s)
                   ORDER BY revision DESC LIMIT 1""", (topic, topic, start))
    row = cur.fetchone()
    return row["value"] if row else {}


def guard_week(cur, start, new, now):
    current = base.event_for_week(start)
    plan = new or regular(start)
    proposed = start + timedelta(days=list(day_name).index(plan["weekday"]))
    if min(current, proposed) < now.date():
        raise ValueError("That TT has passed.")
    cur.execute("""SELECT EXISTS(SELECT 1 FROM attendance WHERE event='TT' AND event_date=ANY(%s))
                  OR EXISTS(SELECT 1 FROM submissions WHERE activity='TT' AND status<>'CANCELLED'
                            AND event_date=ANY(%s)) AS used""", ([current, proposed], [current, proposed]))
    if cur.fetchone()["used"]:
        raise ValueError("This TT already has entries. No changes made.")
    if not new.get("cancelled"):
        for offset in (-1, 1):
            other_day = proposed + timedelta(days=offset)
            if base.monday(other_day) == start:
                continue
            other = base.scheduled(other_day) or base.baseline()
            if other.get("cancelled") or other["weekday"] != day_name[other_day.weekday()]:
                continue
            first, second = (other, plan) if offset == -1 else (plan, other)
            if first["deadline"] >= second["opening"]:
                raise ValueError("The adjacent TT's late window overlaps these hours.")


def save(sender, member_id, state):
    from app.services.admin_workflow_service import require_admin
    require_admin(sender)
    with get_cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(733120261222)")
        cur.execute("""SELECT id FROM members WHERE id=%s AND phone=%s AND popia_acknowledged
                       AND profile_state=%s FOR UPDATE""", (member_id, sender, state))
        if not cur.fetchone() or not state.startswith(PREFIX):
            raise ValueError("Preview no longer active.")
        draft = json.loads(state[len(PREFIX):])
        now = datetime.now(base.TZ)
        if (draft["expires"] <= now.timestamp() or draft["stamp"] != snapshot(cur)
                or draft["today"] != now.date().isoformat() or "new" not in draft):
            raise ValueError("Expired preview or changed settings. Start again.")
        topic, start, new = draft["topic"], date.fromisoformat(draft["start"]), draft["new"]
        if topic == "week":
            guard_week(cur, start, new, now)
        old = previous(cur, topic, start)
        if old == new:
            raise ValueError("Nothing changed.")
        cur.execute("""INSERT INTO club_updates(admin_id,topic,starts,value,previous)
                       VALUES (%s,%s,%s,%s,%s) RETURNING revision""",
                    (member_id, topic, start, Json(new), Json(old)))
        revision = cur.fetchone()["revision"]
        cur.execute("UPDATE members SET profile_state=NULL WHERE id=%s", (member_id,))
        return revision
