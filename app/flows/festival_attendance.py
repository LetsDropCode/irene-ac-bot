"""Committee attendance is independent of a volunteer's duty response."""
from datetime import timedelta
from psycopg2.extras import Json
from app.flows import festival_plan as plan, festival_report as report, festival_window as window

ACTIONS = {"in": "Checked in", "absent": "No-show", "reset": "Expected"}
RACE = window.LIMIT - timedelta(days=1)


def validate_time(practice, action, now, shift):
    if not practice:
        if not RACE <= now < window.LIMIT:
            raise ValueError("Official attendance opens on 22 March 2027 SAST for race day only.")
        if action == "absent" and now.strftime("%H:%M") < shift.get("report", "00:00"):
            raise ValueError("Wait until the reporting time to mark a no-show.")


def mark(cur, practice, mid, revision, oid, action):
    if action not in ACTIONS:
        raise ValueError("Unknown attendance action.")
    shifts = plan.load(cur, practice, True)["shifts"]
    source = report.PRACTICE if practice else report.SOURCE
    cur.execute("SELECT v.duties, v.revision " + source + " AND member_id=%s FOR UPDATE OF v", (mid,))
    person = cur.fetchone()
    cur.execute("""SELECT *,clock_timestamp() AS instant FROM festival_offers_2027
                   WHERE practice=%s AND volunteer=%s AND id=%s
                   AND status IN ('Pending','Accepted') FOR UPDATE""", (practice, mid, oid))
    offer = cur.fetchone()
    if (not person or not offer or person["revision"] != revision
            or person["duties"].get(offer["slot"]) != offer["duty"]):
        raise ValueError("Duty or attendance changed. Refresh the roster.")
    now = offer["instant"].astimezone(window.TZ)
    shift = shifts.get(offer["duty"], {})
    validate_time(practice, action, now, shift)
    new = ACTIONS[action]
    previous = offer["attendance"]
    if new == previous or (previous == "Checked in" and action == "absent"):
        raise ValueError("Refresh attendance or reset an incorrect check-in first.")
    cur.execute("UPDATE festival_offers_2027 SET attendance=%s, recorded=%s WHERE id=%s",
                (new, None if action == "reset" else now, oid))
    table = "festival_practice_2027" if practice else "festival_volunteers_2027"
    counter = "revision+1" if practice else "nextval('festival_revision_2027')"
    cur.execute(f"UPDATE {table} SET revision={counter} WHERE member_id=%s", (mid,))
    detail = dict(name=offer["label"], slot=offer["slot"], offer=oid, previous=previous, attendance=new)
    cur.execute("""INSERT INTO festival_history_2027(practice,kind,volunteer,detail)
                   VALUES (%s,'Attendance',%s,%s)""", (practice, mid, Json(detail)))
    return f"{new} - {offer['label']} (#{mid})"
