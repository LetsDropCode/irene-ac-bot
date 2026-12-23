"""One statement reads the roster and plan at the same PostgreSQL snapshot."""
from collections import Counter
import re

from app.flows import festival_window as window

SOURCE = """FROM festival_volunteers_2027 v JOIN members m ON m.id=v.member_id
            WHERE v.confirmed IS NOT NULL AND m.popia_acknowledged"""
PRACTICE = "FROM festival_practice_2027 v WHERE v.confirmed IS NOT NULL"
HOME = ("duty27:home", "Volunteer overview", "Return to roster")


def snapshot(cur, practice):
    source = PRACTICE if practice else SOURCE
    cur.execute(f"""
        SELECT p.shifts, p.revision, statement_timestamp() AS instant, w.opens, w.closes,
               (SELECT jsonb_agg(jsonb_build_object(
                    'id',member_id,'name',concat_ws(' ',first_name,last_name),'phone',phone,
                    'preferences',confirmed,'duties',duties,'revision',v.revision)
                    ORDER BY last_name,first_name,member_id) {source}) AS people
        FROM festival_plan_2027 p CROSS JOIN festival_window_2027 w
        WHERE p.practice=%s""", (practice,))
    row = cur.fetchone()
    now, start, end = row["instant"], row["opens"], row["closes"]
    testing = bool(start and now < start)
    if practice and not testing:
        return None
    people = row["people"] or []
    shifts = row["shifts"]
    filled = Counter(k for person in people for k in person["duties"].values())
    active = []
    for sid, shift in shifts.items():
        if shift["enabled"]:
            active.append(dict(shift, id=sid, filled=filled[sid],
                               vacant=max(0, shift["needed"] - filled[sid])))
    active.sort(key=lambda s: (-s["vacant"], s["start"], s["name"]))
    assigned = sum(bool(p["duties"]) for p in people)
    status = "Scheduled" if testing else "Open" if end and now < end else "Closed"
    def local(t):
        return t.astimezone(window.TZ).strftime("%d %b %Y %H:%M") if t else ""
    return dict(practice=practice, testing=testing, time=now.astimezone(window.TZ).isoformat(),
                registration=status, opens=local(start), closes=local(end), revision=row["revision"],
                people=people, assigned=assigned, waiting=len(people)-assigned, shifts=active,
                required=sum(s["needed"] for s in active), filled=sum(s["filled"] for s in active),
                vacancies=sum(s["vacant"] for s in active),
                generic=sum(n for key,n in filled.items() if key not in shifts))


def matches(p, query):
    query = query.strip().casefold()
    if query.startswith("#"):
        return str(p["id"]) == query[1:]
    if re.fullmatch(r"[+0-9 ()-]+", query):
        digits = re.sub(r"\D", "", query)
        if digits.startswith("0") and len(digits) == 10:
            digits = "27" + digits[1:]
        return bool(digits) and digits in re.sub(r"\D", "", p["phone"] or "")
    return query in p["name"].casefold()


def report(cur, practice, key, raw):
    data = snapshot(cur, practice)
    if not data:
        return "Practice is closed.", []
    prefix = "VOLUNTEER TEST" if practice else "VOLUNTEER"
    if key == "find":
        query = raw[len(prefix+" FIND"):].strip()
        if not query:
            return f"Send {prefix} FIND followed by a name, phone number or #ID. Example: {prefix} FIND #1", [HOME]
        people = [p for p in data["people"] if matches(p,query)]
        rows = [(f"duty27:view:{p['id']}",p["name"][:24],f"#{p['id']} · {p['phone']}") for p in people[:9]]
        hint = " Narrow the search to see more." if len(people)>9 else ""
        return f"{len(people)} matching volunteers.{hint}", rows+[HOME]
    if key == "status":
        body = (f"*Recruitment* · {data['registration']}\n{len(data['people'])} confirmed · "
                f"{data['assigned']} assigned · {data['waiting']} unassigned\n"
                f"{data['filled']} of {data['required']} shift positions filled · {data['vacancies']} vacant\n"
                f"{data['generic']} general assignments outside shift targets.")
        cur.execute("""SELECT count(*) FILTER (WHERE status='Pending') AS pending,
                       count(*) FILTER (WHERE status='Accepted') AS accepted,
                       count(*) FILTER (WHERE attendance='Checked in') AS present,
                       count(*) FILTER (WHERE attendance='No-show') AS absent FROM festival_offers_2027
                       WHERE practice=%s AND status IN ('Pending','Accepted')""",(practice,))
        responses=cur.fetchone()
        body+=f"\n{responses['pending']} pending · {responses['accepted']} accepted"
        body+=f"\nDuties: {responses['present']} checked in · {responses['absent']} no-shows"
        if not data["shifts"]:
            body += "\nNo enabled shifts yet. Set up shifts to track vacancies."
        return body, [("duty27:gaps:0","Vacancies","Open places by shift"),
                      ("duty27:find","Find volunteer","Search by name, phone or #ID"),
                      ("duty27:waiting:0","Unassigned","Review available volunteers"),
                      ("duty27:plan:0","Duty setup","Review all staffing targets"),
                      ("duty27:manual","Admin manual","PDF guide to all six phases and practice"),
                      ("duty27:web","Web dashboard","Get a private sign-in code"), HOME]
    offset = int(key.split(":")[1])
    gaps = [s for s in data["shifts"] if s["vacant"]]
    rows = [("duty27:info:"+s["id"],s["name"],f"{s['vacant']} open · {s['start']}–{s['end']} · {s['point']}"[:72])
            for s in gaps[offset:offset+7]]
    if offset:
        rows.append((f"duty27:gaps:{max(offset-7,0)}","Previous","Previous shifts"))
    if offset+7 < len(gaps):
        rows.append((f"duty27:gaps:{offset+7}","Next","More shifts"))
    noun = "vacancy" if data["vacancies"] == 1 else "vacancies"
    unit = "shift" if len(gaps) == 1 else "shifts"
    return f"{data['vacancies']} {noun} across {len(gaps)} {unit}.", rows+[HOME]
