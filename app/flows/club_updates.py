"""Preview and confirm a single club update. No broadcast or member edits."""
from datetime import datetime, timedelta
import json
import secrets

from app import whatsapp
from app.db import get_cursor
from app.services import club_updates as updates
from app.services import club_settings as base

GUIDE = {
    "cancel": ("Reason", "Select the scheduled TT date and give a short public reason. RESET restores the regular week."),
    "holiday": ("Hours", "Select the new TT date in the same Monday–Sunday week. Enter SAST hours like 07:00 10:00. RESET restores that week."),
    "targets": ("Check-ins", "Enter increasing attendance counts separated by commas. Changes start next Monday. Previous achievements stay intact."),
    "welcome": ("Welcome", "Add plain text to registration and setup completion. Privacy and consent instructions stay in place. CLEAR removes it."),
    "notice": ("Announcement", "Choose the last day to display this in MENU and NEWS. No broadcast. CLEAR removes it now."),
}
ROWS = [
    ("update:cancel", "Cancel a TT", "Select an event date and give a reason"),
    ("update:holiday", "Holiday exception", "Move a TT within its week or change hours"),
    ("update:targets", "Milestones", "Set attendance achievements"),
    ("update:welcome", "Welcome message", "Personalise new member registration"),
    ("update:notice", "Club announcement", "Display a dated notice in MENU and NEWS"),
    ("update:history", "Club updates", "Upcoming exceptions and recent edits"),
]
COMMANDS = {"SETTINGS " + key.upper(): "update:" + key for key in GUIDE}
COMMANDS["SETTINGS UPDATES"] = "update:history"


def history():
    with get_cursor(False) as cur:
        cur.execute("""SELECT * FROM club_updates ORDER BY revision DESC LIMIT 5""")
        edits = cur.fetchall()
    upcoming = [r["settings"]["exception"] for r in reversed(base.versions())
                if r.get("special") and r["effective_monday"] >= base.monday(updates.today())]
    lines = ["*TT exceptions*", *(upcoming or ["None scheduled"]), "", "*Recent club updates*"]
    for row in edits:
        lines.append(f"#{row['revision']} · {row['topic']} · admin #{row['admin_id']} · "
                     f"{row['changed_at'].astimezone(base.TZ):%d %b %Y %H:%M}\n"
                     f"{updates.describe(row['previous'])} → {updates.describe(row['value'])}")
    lines.append("Send SETTINGS to return. Use RESET on the TT week or re-enter a previous value to restore it.")
    return lines


def handle(actions, sender, member, raw, button):
    text = (raw or "").strip()
    cmd = text.upper()
    key = (button or {}).get("id", "") or COMMANDS.get(cmd, "")
    state = (member or {}).get("profile_state") or ""
    active = state.startswith(updates.PREFIX)
    if not key.startswith("update:") and not (active and not button and
            (cmd.startswith(("UPDATE ", "SAVE ")) or cmd in {"BACK", "CANCEL"})):
        return None
    base.require_admin(sender)

    def reply(message, status="update"):
        actions.send_text(sender, message)
        return {"status": status}

    if not member or not member.get("popia_acknowledged") or (state and not state.startswith("ADMIN_")):
        return reply("Complete your current member task before editing club settings.")
    now = datetime.now(base.TZ)
    today = now.date()
    mid = member["id"]
    kind = key.removeprefix("update:")
    if kind == "history":
        actions.clear_admin_edit_state_if_needed(member)
        chunk = ""
        for line in history():
            if len(chunk) + len(line) > 3800:
                actions.send_text(sender, chunk)
                chunk = ""
            chunk += line + "\n"
        return reply(chunk.strip(), "update_history")
    if kind in GUIDE:
        with get_cursor(False) as cur:
            stamp = updates.snapshot(cur)
        token = secrets.token_hex(12)
        draft = dict(kind=kind, stamp=stamp, token=token, today=today.isoformat(),
                     expires=int(now.timestamp()) + 600)
        actions.set_profile_state(mid, updates.PREFIX + json.dumps(draft))
        label, help_text = GUIDE[kind]
        value = ""
        if kind == "targets":
            value = ", ".join(map(str, updates.targets(today + timedelta(days=7))))
        if kind in {"welcome", "notice"}:
            value = updates.latest(kind).get("text", "")
        data = dict(heading=updates.TITLES[kind], help=help_text, dated=kind in updates.DATES,
                    date_label="Show through" if kind == "notice" else "TT date",
                    today=today.isoformat(), value=value, label=label)
        typed = "UPDATE " + ("YYYY-MM-DD " if data["dated"] else "") + label.lower()
        body = f"*{data['heading']}*\n{help_text}\n\nOr type {typed}. CANCEL exits."
        if not whatsapp.send_club_update_form(sender, "update." + token, data, body):
            return reply(body + ("\nCurrent: " + value if value else ""), "update_edit")
        return {"status": "update_edit"}

    stale = "That preview is no longer active. Send SETTINGS to start again."
    if not active:
        return reply(stale, "update_stale")
    draft = json.loads(state[len(updates.PREFIX):])
    token = draft["token"]
    kind = draft["kind"]
    if key == "update:no:" + token or cmd in {"CANCEL", "BACK"}:
        actions.clear_admin_edit_state_if_needed(member)
        return reply("Cancelled. No club changes saved. Send SETTINGS to return.", "update_cancel")
    if now.timestamp() >= draft["expires"] or draft["today"] != today.isoformat():
        return reply(stale, "update_stale")
    try:
        if key == "update:yes:" + token or cmd == "SAVE " + token.upper():
            if "new" not in draft:
                return reply(stale, "update_stale")
            revision = updates.save(sender, mid, state)
            return reply(f"Saved club update #{revision}. Send SETTINGS UPDATES for history.", "update_saved")
        if key == "update:form" and "new" not in draft:
            data = button.get("data", {})
            if data.get("flow_token") != "update." + token:
                return reply(stale, "update_stale")
            value, day = data.get("value"), data.get("day")
        elif not button and cmd.startswith("UPDATE "):
            value = text.split(maxsplit=1)[1]
            day = None
            if kind in updates.DATES:
                day, _, value = value.partition(" ")
        else:
            return reply(stale, "update_stale")
        topic, start, new = updates.make(kind, value, day, today)
        with get_cursor(False) as cur:
            if draft["stamp"] != updates.snapshot(cur):
                return reply(stale, "update_stale")
            if topic == "week":
                updates.guard_week(cur, start, new, now)
            old = updates.previous(cur, topic, start)
        if old == new:
            actions.clear_admin_edit_state_if_needed(member)
            return reply("Nothing changed. Send SETTINGS to return.")
    except ValueError as error:
        return reply(f"{error} Send SETTINGS to start again or CANCEL.", "update_invalid")
    token = secrets.token_hex(8)
    draft.update(new=new, token=token, topic=topic, start=start.isoformat())
    actions.set_profile_state(mid, updates.PREFIX + json.dumps(draft))
    before, after = updates.describe(old), updates.describe(new)
    if topic == "week":
        regular = updates.regular(start)
        normal = f"{regular['weekday']} {regular['opening']}–{regular['closing']} SAST"
        before = before if old else normal
        after = after if new else normal
    elif topic == "targets" and not old:
        before = ", ".join(map(str, updates.DEFAULT_TARGETS))
    timing = {"week": f"Week starting {start}", "targets": f"From {start}"}.get(topic, "On confirmation")
    body = f"*Review · {updates.TITLES[kind]}*\n{timing}\n\nCurrent: {before}\nProposed: {after}\n\nSave this change?"
    if not whatsapp.send_admin_workflow_buttons(sender, body, [
            ("update:yes:" + token, "Save change"), ("update:no:" + token, "Cancel")]):
        return reply(body + f"\nSAVE {token} or CANCEL", "update_review")
    return {"status": "update_review"}
