"""Authenticated settings form and chat alternative, with explicit review."""
from datetime import datetime, timedelta
import json
import secrets

from app import whatsapp
from app.flows.club_updates import ROWS
from app.db import get_cursor
from app.services import club_settings as settings

COMMANDS = {"SETTINGS": "club_settings", "CLUB SETTINGS": "club_settings",
            "SETTINGS EDIT": "club_edit", "SETTINGS HISTORY": "club_history",
            "SETTINGS RESTORE": "club_restore"}


def summary(v):
    return (f"{v['weekday']} {v['opening']}–{v['closing']} SAST\n"
            f"Next day · deadline {v['deadline']} · reminder {v['reminder']}\n"
            f"Shop · {v['shop']}\nLeague · {v['league']}")


def handle(actions, sender, member, raw, button):
    raw = (raw or "").strip()
    command = raw.upper()
    key = (button or {}).get("id", "") or COMMANDS.get(command, "")
    state = (member or {}).get("profile_state") or ""
    active = state.startswith(settings.PREFIX)
    if not (key.startswith(("club_settings", "club_edit", "club_form", "club_history", "club_restore",
                           "club_apply:", "club_cancel:")) or (active and not button and
                           (command.startswith(("SET ", "APPLY ")) or command in {"CANCEL", "BACK"}))):
        return None
    settings.require_admin(sender)

    def reply(body, status="settings"):
        actions.send_text(sender, body)
        return {"status": status}

    if not member or not member.get("popia_acknowledged") or (state and not state.startswith("ADMIN_")):
        return reply("Finish your member task and profile before opening Club Settings.", "settings_busy")
    mid = member["id"]
    now = datetime.now(settings.TZ)
    effective = (settings.monday(now.date()) + timedelta(days=7)).isoformat()

    def store(draft):
        actions.set_profile_state(mid, settings.PREFIX + json.dumps(draft))

    def stale():
        return reply("That preview is no longer active. Send SETTINGS for the latest version.", "settings_stale")

    if key in {"club_settings", "club_history", "club_edit", "club_restore"}:
        actions.clear_admin_edit_state_if_needed(member)
        with get_cursor(False) as cur:
            revision, old, rows = settings.read(cur)
        if key == "club_settings":
            body = "⚙️ *Club Settings*\n" + summary(old)
            if rows and rows[0]["effective_monday"] > now.date():
                live = settings.scheduled(now.date(), rows) or settings.scheduled(now.date()) or settings.baseline()
                diff = settings.changes(live, dict(old, **{k: live[k] for k in settings.LINKS}))
                if diff:
                    body = "⚙️ *Club Settings · live*\n" + summary(dict(live, **{k: old[k] for k in settings.LINKS}))
                    body += f"\n\nFrom {effective}\n{diff}"
            from app.services import club_updates
            current = club_updates.bulletin()
            if current:
                body += "\n\n" + current.strip()[:max(0, 1000-len(body))]
            if not whatsapp.send_admin_workflow_list(sender, body, [
                ("club_edit", "Edit settings", "TT schedule, deadline, reminder and links"),
                *ROWS,
                ("club_history", "Schedule history", "Recent schedules and links, and restore"),
                ("admin_system", "Back to System", "Queue and recovery tools"),
                ("admin_menu", "Admin home", "Return to dashboard"),
            ], "Settings options"):
                return reply(body + "\nSETTINGS followed by EDIT, CANCEL, HOLIDAY, TARGETS, WELCOME, NOTICE, UPDATES or HISTORY. SYSTEM · ADMIN")
            return {"status": "settings"}
        if key == "club_history":
            if not rows:
                return reply("No settings changes yet. Send SETTINGS to return.")
            lines = []
            for r in rows:
                lines.append(f"#{r['revision']} · {r['changed_at'].astimezone(settings.TZ):%d %b %Y %H:%M} SAST"
                             f" · admin #{r['admin_id']}\n" + settings.changes(r["before_values"], r["settings"]))
            chunk = ""
            for line in lines:
                if len(chunk) + len(line) > 3700:
                    actions.send_text(sender, chunk.strip())
                    chunk = ""
                chunk += line + "\n\n"
            return reply(chunk + "SETTINGS RESTORE previews the previous version. SETTINGS returns.")
        draft = dict(revision=revision, old=old, token=secrets.token_hex(12),
                     expires=int(now.timestamp()) + 600, effective=effective)
        if key == "club_edit":
            store(draft)
            body = ("*Edit Club Settings*\n" + summary(old) +
                    f"\n\nSchedule from {effective}. Links update immediately after confirmation."
                    "\nUse the existing website hosts. Or type SET followed by a field and value, e.g. SET OPENING 17:30."
                    "\nFields: WEEKDAY, OPENING, CLOSING, DEADLINE, REMINDER (HH:MM or OFF), SHOP, LEAGUE."
                    "\nCANCEL exits. Preview expires in 10 minutes.")
            if not whatsapp.send_club_settings_form(sender, "club." + draft["token"], old, body):
                return reply(body, "settings_edit")
            return {"status": "settings_edit"}
        if not rows:
            return reply("No previous version. Send SETTINGS to return.")
        values = rows[0]["before_values"]
    else:
        if not active:
            return stale()
        draft = json.loads(state[len(settings.PREFIX):])
        token = draft["token"]
        if command in {"CANCEL", "BACK"} or key == "club_cancel:" + token:
            actions.clear_admin_edit_state_if_needed(member)
            return reply("Cancelled. Club settings unchanged. Send SETTINGS to return.", "settings_cancel")
        if now.timestamp() >= draft["expires"] or effective != draft["effective"]:
            return stale()
        if key == "club_apply:" + token or command == "APPLY " + token.upper():
            if "new" not in draft:
                return stale()
            try:
                saved = settings.save(sender, mid, state)
            except ValueError:
                return stale()
            return reply(f"Saved revision #{saved}. Schedule from {effective}. Links live now. Send SETTINGS.", "settings_saved")
        old = draft["old"]
        if key == "club_form" and "new" not in draft:
            data = button.get("data", {})
            if data.get("flow_token") != "club." + token:
                return stale()
            values = {k: data.get(k) for k in settings.LABELS}
        elif command.startswith("SET ") and not button:
            parts = raw.split(maxsplit=2)
            if len(parts) != 3 or parts[1].lower() not in settings.LABELS:
                return reply("Example: SET OPENING 17:30. Send SETTINGS EDIT for all fields.")
            field = parts[1].lower()
            values = dict(draft.get("new", old))
            values[field] = parts[2].title() if field == "weekday" else parts[2]
        else:
            return stale()
    try:
        new = settings.validate(values)
        settings.check_transition(new, now.date())
    except ValueError as error:
        return reply(f"{error} Send SETTINGS EDIT to reopen the form or CANCEL.", "settings_invalid")
    diff = settings.changes(old, new)
    if not diff:
        actions.clear_admin_edit_state_if_needed(member)
        return reply("Nothing changed. Send SETTINGS to return.")
    token = secrets.token_hex(8)
    draft.update(new=new, token=token)
    store(draft)
    body = (f"*Review club changes*\n{diff}\n\nTT settings from {effective} SAST. Links immediately on save."
            "\nOnly opted-in members receive reminders. Confirm or cancel.")
    if len(body) > 1024 or not whatsapp.send_admin_workflow_buttons(sender, body, [
            ("club_apply:" + token, "Save settings"), ("club_cancel:" + token, "Cancel")]):
        return reply(body + f"\nAPPLY {token} or CANCEL", "settings_review")
    return {"status": "settings_review"}
