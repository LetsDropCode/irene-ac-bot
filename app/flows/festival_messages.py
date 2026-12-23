"""Committee duty updates and race-day reminders. Practice never creates a job."""
from datetime import datetime, timedelta
from uuid import UUID

from app.db import get_cursor
from app.flows import festival_plan as plan, festival_report as report, festival_window as window

RULES = {"Pending": 24, "Day before": 24, "Two hours": 2}


def options(cur, practice):
    cur.execute("SELECT reminders,notify_volunteers FROM festival_plan_2027 WHERE practice=%s", (practice,))
    return cur.fetchone()


def audience(cur, practice, target, shifts, member=None):
    source = report.PRACTICE if practice else report.SOURCE + " AND v.alert_phone=m.phone"
    if member is not None:
        source += " AND v.member_id=%s"
    cur.execute(f"""WITH eligible AS (SELECT v.member_id {source})
                    SELECT v.member_id, o.status, o.duty FROM eligible v
                    LEFT JOIN festival_offers_2027 o ON o.volunteer=v.member_id AND o.practice=%s
                    AND o.status IN ('Pending','Accepted')""",
                (practice,) if member is None else (member, practice))
    result = set()
    for row in cur.fetchall():
        mid, duty = row["member_id"], row["duty"]
        choices = {"All", f"person:{mid}", row["status"] or "Unassigned"}
        if duty:
            choices.add("shift:" + duty)
            choices.add("role:" + shifts.get(duty, {}).get("role", duty))
        if target in choices:
            result.add(mid)
    return result


def queue(cur, practice, mid, kind, message, target, dispatch, offer=None):
    from app.services.job_queue_service import enqueue_job
    cur.execute("""INSERT INTO festival_alerts_2027
                   (practice,volunteer,offer,kind,message,recipient,status,audience,dispatch)
                   VALUES (%s,%s,%s,%s,%s,'volunteer',%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING id""",
                (practice, mid, offer, kind, message, "Simulated" if practice else "Queued", target, dispatch))
    row = cur.fetchone()
    if row and not practice:
        ident = row["id"]
        enqueue_job("festival_alert", {"alert": ident}, dedupe_key=f"festival27:{ident}", cursor=cur)
    return int(bool(row))


def due(offer, shift, rule, now):
    if offer.get("attendance", "Expected") != "Expected" or not shift or not shift["enabled"]:
        return False
    report_at = datetime.fromisoformat("2027-03-22T" + shift["report"]).replace(tzinfo=window.TZ)
    delta = timedelta(hours=RULES[rule])
    if rule == "Pending":
        return offer["status"] == "Pending" and offer["changed"] + delta <= now < report_at
    # Do not send both reminders when restarting after an outage.
    end = report_at - timedelta(hours=2) if rule == "Day before" else report_at
    return offer["status"] == "Accepted" and report_at - delta <= now < end


def run(cur, practice, shifts, now):
    prefs = options(cur, practice)
    if not prefs["notify_volunteers"] or not prefs["reminders"] or now >= window.LIMIT:
        return 0
    members = audience(cur, practice, "All", shifts)
    cur.execute("""SELECT * FROM festival_offers_2027 WHERE practice=%s
                   AND status IN ('Accepted','Pending')""", (practice,))
    count = 0
    for offer in cur.fetchall():
        mid = offer["volunteer"]
        if mid not in members:
            continue
        shift = shifts.get(offer["duty"])
        for rule in prefs["reminders"]:
            if due(offer, shift, rule, now):
                prefix = "Please accept or decline" if rule == "Pending" else "Reminder"
                message = f"{prefix} - {shift['name']} - Report {shift['report']} SAST at {shift['point']}"
                count += queue(cur, practice, mid, "Reminder", message, rule,
                               f"{rule}:{offer['id']}", offer["id"])
    return count


def schedule():
    with get_cursor() as cur:
        config = plan.load(cur, False, True)
        return run(cur, False, config["shifts"], datetime.now(window.TZ))


def still_valid(cur, row):
    now = datetime.now(window.TZ)
    if now >= window.LIMIT:
        return False
    shifts = plan.load(cur, False)["shifts"]
    target = row["audience"]
    if row["kind"] == "Duty update":
        return bool(audience(cur, False, target, shifts, row["volunteer"]))
    if target not in options(cur, False)["reminders"]:
        return False
    cur.execute("""SELECT o.* FROM festival_offers_2027 o JOIN festival_volunteers_2027 v
                   ON o.volunteer=v.member_id WHERE NOT o.practice AND o.id=%s
                   AND o.volunteer=%s AND v.confirmed IS NOT NULL""", (row["offer"], row["volunteer"]))
    offer = cur.fetchone()
    return offer and due(offer, shifts.get(offer["duty"]), target, now)


def change(cur, c, shifts):
    if c.action == "reminders":
        if not set(c.fields) <= RULES.keys():
            raise ValueError("Unknown reminder.")
        cur.execute("""UPDATE festival_plan_2027 SET reminders=%s,revision=revision+1
                       WHERE practice=%s""", (sorted(set(c.fields)), c.practice))
        return "Reminder settings saved - " + (", ".join(c.fields) or "Off")
    if not options(cur, c.practice)["notify_volunteers"]:
        raise ValueError("Volunteer notifications are paused in Settings.")
    if c.action == "simulate" and c.practice:
        instant = datetime.strptime(c.target, "%Y-%m-%dT%H:%M").replace(tzinfo=window.TZ)
        return f"Simulated {run(cur, True, shifts, instant)} reminders"
    if c.action != "broadcast" or len(c.fields) != 2 or datetime.now(window.TZ) >= window.LIMIT:
        raise ValueError("Invalid duty update.")
    message = " ".join(c.fields[0].split())
    dispatch = str(UUID(c.fields[1]))
    ids = audience(cur, c.practice, c.target, shifts)
    if not message or not ids or ids != set(c.recipients):
        raise ValueError("Check the message and refresh the recipient list.")
    cur.execute("SELECT 1 FROM festival_alerts_2027 WHERE practice=%s AND dispatch=%s", (c.practice, dispatch))
    if cur.fetchone():
        raise ValueError("Already submitted. Check Alerts.")
    for mid in sorted(ids):
        queue(cur, c.practice, mid, "Duty update", message, c.target, dispatch)
    return ("Simulated" if c.practice else "Queued") + f" duty update for {len(ids)} volunteers"
