"""Admin-only roster and optimistic duty changes for the 2027 Festival Run."""
import re

from psycopg2.extras import Json

from app import whatsapp
from app.flows import festival_window as window
from app.db import get_cursor
from app.flows.festival_volunteers import TITLE, ROLES, SLOTS, summary, duty_summary

SOURCE = """FROM festival_volunteers_2027 v JOIN members m ON m.id=v.member_id
            WHERE v.confirmed IS NOT NULL AND m.popia_acknowledged"""
PRACTICE = "FROM festival_practice_2027 v WHERE v.confirmed IS NOT NULL"
HOME = ("duty27:home", "Volunteer overview", "Return to counts and filters")
STALE = ("Signup or duties changed. Reopen the roster before assigning.", [HOME])


def overview(cur, source):
    cur.execute("SELECT count(*) AS total, count(*) FILTER (WHERE duties='{}') AS waiting " + source)
    counts = cur.fetchone()
    total, waiting = counts["total"], counts["waiting"]
    status = "Practice roster" if source == PRACTICE else window.read(cur)[1]
    return f"{status}\n{total} confirmed · {total-waiting} assigned · {waiting} unassigned", [
        ("festival27:test", "Test volunteer form", "Add an anonymous practice volunteer."),
        ("duty27:test:home", "Test admin roster", "Practise assigning duties before registration opens"),
        ("duty27:window", "Registration dates", "Schedule or close signups"),
        ("duty27:all:0", "All volunteers", "Review preferences and duties"),
        ("duty27:waiting:0", "Unassigned", "No duty assigned yet"),
        ("duty27:assigned:0", "Assigned", "Review, change or remove duties"),
    ]


def roster(cur, group, offset, source):
    condition = {"all": "", "waiting": " AND duties='{}'", "assigned": " AND duties<>'{}'"}[group]
    cur.execute("""SELECT member_id, first_name, last_name, duties, confirmed """ + source +
                condition + " ORDER BY last_name, first_name, member_id LIMIT 8 OFFSET %s", (offset,))
    people = cur.fetchall()
    rows = []
    for person in people[:7]:
        name = f"{person['first_name']} {person['last_name'] or ''}".strip()
        roles = list(person["duties"].values())
        detail = ("Assigned: " if roles else "Prefers: ") + ", ".join(roles or person["confirmed"]["roles"])
        mid = person["member_id"]
        rows.append((f"duty27:view:{mid}", name[:24], f"#{mid} · {detail}"[:72]))
    if offset:
        rows.append((f"duty27:{group}:{max(0, offset-7)}", "Previous page", "Earlier volunteers"))
    if len(people) > 7:
        rows.append((f"duty27:{group}:{offset+7}", "Next page", "More volunteers"))
    label = {"all": "All volunteers", "waiting": "Unassigned", "assigned": "Assigned"}[group]
    return label + (f" · Page {offset//7+1}" if people else " · No volunteers here."), rows + [HOME]


def screen(cur, key, *, practice=False):
    source = PRACTICE if practice else SOURCE
    if key == "home":
        return overview(cur, source)
    page = re.fullmatch(r"(all|waiting|assigned):([0-9]{1,8})", key)
    if page:
        return roster(cur, page[1], int(page[2]), source)
    match = re.fullmatch(r"(view|slot|preview|save):([0-9]{1,10})(?::([0-9]{1,19}):([1-3])(?::([0-7]))?)?", key)
    if not match:
        return STALE
    action, mid, revision, slot_id, role_id = match.groups()
    cur.execute("""SELECT first_name, last_name, phone, confirmed, duties, revision """ +
                source + " AND member_id=%s FOR UPDATE OF v", (int(mid),))
    person = cur.fetchone()
    if not person:
        return STALE
    name = f"{person['first_name']} {person['last_name'] or ''}".strip()
    saved, duties = person["confirmed"], person["duties"]
    back = (f"duty27:view:{mid}", "Volunteer details", "Cancel and review current duties")
    if action == "view":
        body = f"{name} · #{mid}\n{person['phone']}\n{summary(saved)}\n{duty_summary(duties)}\nChoose a time slot."
        rows = [(f"duty27:slot:{mid}:{person['revision']}:{i}", slot, duties.get(slot, "Assign duty"))
                for i, slot in enumerate(SLOTS, 1) if slot in saved["slots"]]
        return body, rows + [HOME]
    if revision != str(person["revision"]) or not slot_id:
        return STALE
    slot = SLOTS[int(slot_id)-1]
    if slot not in saved["slots"]:
        return STALE
    ref = f"{mid}:{revision}:{slot_id}"
    current = duties.get(slot)
    body = f"{name} · #{mid}\n{slot}\nCurrent duty: {current or 'Unassigned'}"
    if action == "slot":
        rows = [(f"duty27:preview:{ref}:{i}", role,
                 "Preferred" if role in saved["roles"] else "Outside preferences")
                for i, role in enumerate(ROLES, 1) if role != current]
        if current:
            rows.append((f"duty27:preview:{ref}:0", "Remove duty", "Keep this volunteer signed up"))
        return body, rows + [back]
    if role_id is None:
        return STALE
    role = ROLES[int(role_id)-1] if role_id != "0" else None
    if current == role:
        return STALE
    if action == "preview":
        body += f"\nNew duty: {role or 'Unassigned'}"
        if role and role not in saved["roles"]:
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
        note = "They can send MY DUTY. No message was sent."
    return (f"Updated {name}.\n{duty_summary(duties)}\n{note}",
            [(back[0], back[1], "Review other time slots"), HOME])


def practice_screen(cur, key):
    _, _, schedule = window.read(cur)
    if not schedule["opens"] or schedule["instant"] >= schedule["opens"]:
        return "Practice is only available before scheduled registration opens.", []
    body, rows = screen(cur, key, practice=True)
    # Keep every navigation link, including stale replies, in the practice roster.
    return body, [
        (item.replace("duty27:", "duty27:test:", 1), title, detail)
        for item, title, detail in rows if item not in {"duty27:window", "duty27:test:home"}
    ]


def handle(actions, sender, button, text=""):
    if not window.committee(sender):
        actions.send_text(sender, "Only race committee members can manage volunteers. Send MY DUTY for your assignments.")
        return {"status": "festival_admin_denied"}
    key = (button or {}).get("id", "duty27:home").removeprefix("duty27:")
    practice = key.startswith("test:") or text in {"VOLUNTEER ADMIN TEST", "VOLUNTEER TEST ADMIN"}
    with get_cursor() as cur:
        if practice:
            body, rows = practice_screen(cur, key.removeprefix("test:"))
        elif key == "window" or key.startswith("apply:") or text.startswith(("VOLUNTEER WINDOW", "VOLUNTEER CLOSE")):
            body, rows = window.manage(cur, key, text)
        else:
            body, rows = screen(cur, key)
    if practice:
        body = "*TEST · Practice roster only*\n" + body
    body = TITLE + "\n" + body
    if not rows:
        actions.send_text(sender, body)
        return {"status": "festival_practice_closed"}
    if not whatsapp.send_admin_workflow_list(sender, body, rows, "Volunteer tools"):
        command = "VOLUNTEER ADMIN TEST" if practice else "VOLUNTEER ADMIN"
        actions.send_text(sender, body + f"\nSend {command} to reopen the roster.")
    return {"status": "festival_admin"}
