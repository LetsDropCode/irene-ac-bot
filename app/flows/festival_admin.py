"""Admin-only roster and optimistic duty changes for the 2027 Festival Run."""
import re

from psycopg2.extras import Json

from app import whatsapp
from app.flows import festival_responses as replies
from app.flows import festival_plan as plan
from app.flows import festival_window as window
from app.db import get_cursor
from app.flows.festival_volunteers import TITLE, ROLES, SLOTS, summary, duty_summary

from app.flows.festival_report import SOURCE, PRACTICE, report

HOME = ("duty27:home", "Volunteer overview", "Return to counts and filters")
STALE = ("Signup or duties changed. Reopen the roster before assigning.", [HOME])


def overview(cur, source):
    cur.execute("SELECT count(*) AS total, count(*) FILTER (WHERE duties='{}') AS waiting " + source)
    counts = cur.fetchone()
    total, waiting = counts["total"], counts["waiting"]
    status = "Practice roster" if source == PRACTICE else window.read(cur)[1]
    manual = "VOLUNTEER TEST MANUAL" if source == PRACTICE else "VOLUNTEER MANUAL"
    return f"{status}\n{total} confirmed · {total-waiting} assigned · {waiting} unassigned\nPDF guide: {manual}", [
        ("duty27:status","Recruitment dashboard","Coverage, vacancies and web access"),
        ("duty27:find","Find volunteer","Search by name, phone or #ID"),
        ("duty27:web","Web dashboard","Get a private sign-in code"),
        ("festival27:test", "Test volunteer form", "Add an anonymous practice volunteer."),
        ("duty27:test:home", "Test admin roster", "Practise assigning duties before registration opens"),
        ("duty27:window", "Registration dates", "Schedule or close signups"),
        ("duty27:plan:0", "Duty setup", "Roles, shifts, staffing, meeting points and coordinators"),
        ("duty27:all:0", "All volunteers", "Review preferences and duties"),
        ("duty27:waiting:0", "Unassigned", "No duty assigned yet"),
        ("duty27:assigned:0", "Assigned", "Review, change or remove duties"),
    ]


def roster(cur, group, offset, source):
    condition = {"all": "", "waiting": " AND duties='{}'", "assigned": " AND duties<>'{}'"}[group]
    cur.execute("""SELECT member_id, first_name, last_name, duties, confirmed """ + source +
                condition + " ORDER BY last_name, first_name, member_id LIMIT 8 OFFSET %s", (offset,))
    people = cur.fetchall()
    shifts = plan.load(cur, source == PRACTICE)["shifts"]
    rows = []
    for person in people[:7]:
        name = f"{person['first_name']} {person['last_name'] or ''}".strip()
        roles = list(plan.display(person["duties"], shifts).values())
        detail = ("Assigned: " if roles else "Prefers: ") + ", ".join(roles or person["confirmed"]["roles"])
        mid = person["member_id"]
        rows.append((f"duty27:view:{mid}", name[:24], f"#{mid} · {detail}"[:72]))
    if offset:
        rows.append((f"duty27:{group}:{max(0, offset-7)}", "Previous page", "Earlier volunteers"))
    if len(people) > 7:
        rows.append((f"duty27:{group}:{offset+7}", "Next page", "More volunteers"))
    label = {"all": "All volunteers", "waiting": "Unassigned", "assigned": "Assigned"}[group]
    return label + (f" · Page {offset//7+1}" if people else " · No volunteers here."), rows + [HOME]


def screen(cur, key, *, practice=False, sender="", raw=""):
    if attendance := re.fullmatch(r"mark:([0-9]{1,10}):([0-9]{1,19}):([0-9]{1,18}):(in|absent|reset)",key):
        from app.flows.festival_attendance import mark
        mid, version, oid, action = attendance.groups()
        try:
            result = mark(cur, practice, int(mid), int(version), int(oid), action)
        except ValueError as exc:
            result = str(exc)
        return result, [(f"duty27:view:{mid}", "Volunteer details", "Review assignments"), HOME]
    if practice and (reply:=re.fullmatch(r"reply:([0-9]{1,10}):([0-9]{1,18}):(accept|decline)",key)):
        try:
            message=replies.respond(cur,True,int(reply[1]),int(reply[2]),reply[3]=="accept")
        except ValueError:
            message="Test duty changed. Reopen the practice roster."
        return message,[HOME]
    if key in {"status","find"} or re.fullmatch(r"gaps:[0-9]{1,7}",key):
        return report(cur, practice, key, raw)
    if key.startswith(("plan", "info:", "toggle:", "commitplan:")):
        return plan.manage(cur, practice, sender, key, raw)
    source = PRACTICE if practice else SOURCE
    if key == "home":
        return overview(cur, source)
    page = re.fullmatch(r"(all|waiting|assigned):([0-9]{1,8})", key)
    if page:
        return roster(cur, page[1], int(page[2]), source)
    match = re.fullmatch(r"(view|card|roll|slot|preview|save):([0-9]{1,10})(?::([0-9]{1,19}):([1-3])(?::([0-7]|@[0-9]{1,7}\.[0-9]{1,10}|p[0-9]{1,7}))?)?", key)
    if not match:
        return STALE
    action, mid, revision, slot_id, role_id = match.groups()
    config = plan.load(cur, practice, lock=action == "save")
    shifts = config["shifts"]
    cur.execute("""SELECT first_name, last_name, phone, confirmed, duties, revision """ +
                source + " AND member_id=%s FOR UPDATE OF v", (int(mid),))
    person = cur.fetchone()
    if not person:
        return STALE
    name = f"{person['first_name']} {person['last_name'] or ''}".strip()
    saved, duties = person["confirmed"], person["duties"]
    visible = plan.display(duties, shifts)
    back = (f"duty27:view:{mid}", "Volunteer details", "Cancel and review current duties")
    if action == "roll":
        rows = []
        lines = [f"{name} #{mid} - Attendance", "No-shows hold their place until you remove the duty."]
        for slot,o in replies.offers(cur,practice,int(mid)).items():
            status = o["attendance"]
            stamp = o["recorded"].astimezone(window.TZ).strftime(" %H:%M SAST") if o["recorded"] else ""
            lines.append(f"{slot} - {o['label']}: {status}{stamp}")
            for code,title in (("in","Check in"),("absent","No-show"),("reset","Reset")):
                if ((code=="in" and status=="Checked in") or (code=="absent" and status!="Expected")
                        or (code=="reset" and status=="Expected")):
                    continue
                rows.append((f"duty27:mark:{mid}:{person['revision']}:{o['id']}:{code}",
                             (title+" - "+slot)[:24],o["label"][:72]))
        return "\n".join(lines), rows+[back,HOME]
    if action == "card":
        statuses = replies.offers(cur,practice,int(mid))
        choices=[]
        if practice:
            for slot,o in statuses.items():
                if o["status"]=="Pending":
                    for action in ("accept","decline"):
                        choices.append((f"duty27:reply:{mid}:{o['id']}:{action}",action.title()+" · "+slot,o["label"]))
        return duty_summary(plan.display(duties, shifts, full=True))+"\n"+"\n".join(
            f"{slot}: {offer['status']}" for slot,offer in statuses.items()), choices+[back, HOME]
    if action == "view":
        body = f"{name} · #{mid}\n{person['phone']}\n{summary(saved)}\n{duty_summary(visible)}\nChoose a time slot."
        rows = [(f"duty27:slot:{mid}:{person['revision']}:{i}", slot, visible.get(slot, "Assign duty"))
                for i, slot in enumerate(SLOTS, 1) if slot in saved["slots"]]
        if duties:
            rows.append((f"duty27:roll:{mid}", "Attendance", "Check in, mark a no-show or correct attendance"))
            rows.append((f"duty27:card:{mid}", "View duty card", "Check volunteer reporting instructions"))
        return body, rows + [HOME]
    if revision != str(person["revision"]) or not slot_id:
        return STALE
    slot = SLOTS[int(slot_id)-1]
    if slot not in saved["slots"]:
        return STALE
    ref = f"{mid}:{revision}:{slot_id}"
    current = duties.get(slot)
    body = f"{name} · #{mid}\n{slot}\nCurrent duty: {visible.get(slot, 'Unassigned')}"
    options = [(k,v) for k,v in shifts.items() if v["slot"] == slot]
    if action == "slot" and options:
        if role_id and not role_id.startswith("p"):
            return STALE
        offset = int(role_id[1:]) if role_id else 0
        used = plan.counts(cur, practice)
        choices = [(k,v) for k,v in options if k != current and v["enabled"]]
        rows = []
        for sid, shift in choices[offset:offset+6]:
            preference = "Preferred" if shift["role"] in saved["roles"] else "Other role"
            rows.append((f"duty27:preview:{ref}:{sid}.{config['revision']}", shift["name"],
                         f"{shift['start']}–{shift['end']} · {used.get(sid,0)}/{shift['needed']} · {preference}"))
        if offset >= 6:
            rows.append((f"duty27:slot:{ref}:p{offset-6}", "Previous", "Previous shifts"))
        if offset+6 < len(choices):
            rows.append((f"duty27:slot:{ref}:p{offset+6}", "Next", "More shifts"))
        if current:
            rows.append((f"duty27:preview:{ref}:0", "Remove duty", "Keep signup"))
        if not choices:
            body += "\nNo other enabled shift in this period."
        return body + ("\n"+plan.describe(shifts[current]) if current in shifts else ""), rows+[back]
    if action == "slot":
        rows = [(f"duty27:preview:{ref}:{i}", role,
                 "Preferred" if role in saved["roles"] else "Outside preferences")
                for i, role in enumerate(ROLES, 1) if role != current]
        if current:
            rows.append((f"duty27:preview:{ref}:0", "Remove duty", "Keep this volunteer signed up"))
        return body, rows + [back]
    if role_id is None:
        return STALE
    shift = None
    if role_id.startswith("@"):
        role, version = role_id.split(".")
        shift = shifts.get(role)
        if (not shift or not shift["enabled"] or shift["slot"] != slot or version != str(config["revision"])):
            return STALE
        if not replies.valid_lead(cur,practice,shift["lead"]):
            return "Update the shift coordinator first.", [back]
        if plan.counts(cur, practice).get(role,0) >= shift["needed"]:
            return "Shift full. Choose another duty.", [back]
        if plan.conflict(shift, duties, shifts):
            return "Reporting or shift times overlap another assignment.", [back]
    elif role_id == "0":
        role = None
    elif options or role_id.startswith("p"):
        return STALE
    else:
        role = ROLES[int(role_id)-1]
    if current == role:
        return STALE
    if action == "preview":
        body += "\nNew duty: " + (plan.describe(shift) if shift else role or "Unassigned")
        if role and (shift["role"] if shift else role) not in saved["roles"]:
            body += "\nOutside their preferences. Check with the volunteer first."
        return body, [(f"duty27:save:{ref}:{role_id}", "Confirm change", "Update the roster"), back]
    if role:
        duties[slot] = role
    else:
        del duties[slot]
    if practice:
        cur.execute("""UPDATE festival_practice_2027 SET duties=%s, revision=revision+1
                       WHERE member_id=%s""", (Json(duties), int(mid)))
        note = "Only the practice roster changed."
    else:
        cur.execute("""UPDATE festival_volunteers_2027 SET duties=%s,
                       revision=nextval('festival_revision_2027') WHERE member_id=%s""", (Json(duties), int(mid)))
        note = "Send MY DUTY to respond. Check Alerts in the Hub for notification status."
    replies.sync(cur,practice,int(mid),duties,shifts)
    return (f"Updated {name}.\n{duty_summary(plan.display(duties, shifts))}\n{note}",
            [(back[0], back[1], "Review other time slots"), HOME])


def practice_screen(cur, key, sender="", raw=""):
    _, _, schedule = window.read(cur)
    if not schedule["opens"] or schedule["instant"] >= schedule["opens"]:
        return "Practice is only available before scheduled registration opens.", []
    body, rows = screen(cur, key, practice=True, sender=sender, raw=raw)
    # Keep every navigation link, including stale replies, in the practice roster.
    return body, [
        (item.replace("duty27:", "duty27:test:", 1), title, detail)
        for item, title, detail in rows if item not in {"duty27:window", "duty27:test:home"}
    ]


def handle(actions, sender, button, text="", raw=""):
    if not window.committee(sender):
        actions.send_text(sender, "Only race committee members can manage volunteers. Send MY DUTY for your assignments.")
        return {"status": "festival_admin_denied"}
    key = (button or {}).get("id", "duty27:home").removeprefix("duty27:")
    practice = key.startswith("test:") or text in {"VOLUNTEER ADMIN TEST", "VOLUNTEER TEST ADMIN"}
    if text.startswith(("VOLUNTEER SHIFT", "VOLUNTEER TEST SHIFT")):
        practice = text.startswith("VOLUNTEER TEST SHIFT")
        key = "planhelp" if text == plan.command(practice) else "planedit"
    with get_cursor() as cur:
        cur.execute("SELECT set_config('festival.editor',%s,true)",(sender[-4:],))
        if practice:
            body, rows = practice_screen(cur, key.removeprefix("test:"), sender, raw)
        elif key == "window" or key.startswith("apply:") or text.startswith(("VOLUNTEER WINDOW", "VOLUNTEER CLOSE")):
            body, rows = window.manage(cur, key, text)
        else:
            body, rows = screen(cur, key, sender=sender, raw=raw)
    if practice:
        body = "*TEST · Practice roster only*\n" + body
    elif key.startswith(("plan", "info:", "toggle:", "commitplan:")):
        body = "*OFFICIAL · Race day*\n" + body
    body = TITLE + "\n" + body
    if not rows:
        actions.send_text(sender, body)
        return {"status": "festival_practice_closed"}
    if not whatsapp.send_admin_workflow_list(sender, body, rows, "Volunteer tools"):
        command = "VOLUNTEER ADMIN TEST" if practice else "VOLUNTEER ADMIN"
        actions.send_text(sender, body + f"\nSend {command} to reopen the roster.")
    return {"status": "festival_admin"}
