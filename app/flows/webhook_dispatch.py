"""Route an inbound message to admin, member, or TT submission handling.

The HTTP webhook supplies the action module, keeping conversation routing
separate from ingress while preserving the existing patchable action seams.
"""

import re
from types import ModuleType

from app.flows.admin_dispatch import handle_admin_message
from app.flows.member_dispatch import handle_member_message
from app.flows.submission_dispatch import handle_submission_message


def route_message(actions: ModuleType, sender: str, text: str | None, button: dict | None):
    if button and button.get("id") == "member:completion":
        from app.flows.member_forms import complete
        return complete(actions, sender, button.get("data") or {})
    # Convert only bounded year replies into the existing private history command.
    if button and (year := re.fullmatch(r"history_year_([0-9]{4})", button.get("id", ""))):
        text, button = "MY HISTORY " + year[1], None
    raw_text = text.strip() if text else None
    if text:
        text = raw_text.upper()
    admin_sender = actions.is_admin(sender)
    from app.flows import festival_volunteers, festival_responses
    response = festival_responses.handle(actions,sender,text,button)
    if response is not None:
        return response
    festival_key = (button or {}).get("id", "")
    if text in {"VOLUNTEER MANUAL", "VOLUNTEER TEST MANUAL"} or festival_key in {"duty27:manual", "duty27:test:manual"}:
        from app.services.festival_manual import reply
        return reply(actions, sender, text == "VOLUNTEER TEST MANUAL" or festival_key == "duty27:test:manual")
    if text in {"VOLUNTEER WEB", "VOLUNTEER TEST WEB"} or festival_key in {"duty27:web","duty27:test:web"}:
        from app.festival_dashboard import issue
        return issue(actions, sender, text == "VOLUNTEER TEST WEB" or festival_key == "duty27:test:web")
    if re.fullmatch(r"VOLUNTEER (?:TEST )?(?:STATUS|VACANCIES|FIND(?: .*)?)",text or ""):
        from app.flows import festival_admin
        mode = "test:" if text.startswith("VOLUNTEER TEST ") else ""
        cmd = text.removeprefix("VOLUNTEER ").removeprefix("TEST ").split()[0]
        key = {"STATUS":"status","VACANCIES":"gaps:0","FIND":"find"}[cmd]
        return festival_admin.handle(actions,sender,{"id":"duty27:"+mode+key},text,raw_text)
    if (text in {"VOLUNTEER ADMIN", "VOLUNTEER CLOSE", "VOLUNTEER ADMIN TEST", "VOLUNTEER TEST ADMIN"} or (text or "").startswith(("VOLUNTEER WINDOW", "VOLUNTEER SHIFT", "VOLUNTEER TEST SHIFT"))
            or ((button or {}).get("id") or "").startswith("duty27:")):
        from app.flows import festival_admin
        return festival_admin.handle(actions, sender, button, text or "", raw_text or "")
    if festival_volunteers.matches(text, button):
        return festival_volunteers.handle(actions, sender, text, button)
    from app.flows.festive_flow import handle as handle_festive
    if button and button.get("id") == "club_runs":
        from app.services.festive_config import enabled
        if not enabled(sender):
            actions.send_text(sender, "Festive runs are currently unavailable. Send CLUB HUB for other options.")
            return {"status": "festive_unavailable"}
        return handle_festive(actions, sender, "RUNS", None)
    festive_result = handle_festive(actions, sender, raw_text, button)
    if festive_result is not None:
        return festive_result


    if admin_sender and text == "MENU":
        admin_member = actions.get_member(sender)
        actions.clear_admin_edit_state_if_needed(admin_member)
        actions.send_help_menu(sender, True, admin_member)
        return {"status": "help"}

    if actions.is_help_command(text):
        actions.send_help_menu(sender, admin_sender, actions.get_member(sender))
        return {"status": "help"}

    menu_action = actions.resolve_menu_action(text, admin=admin_sender) if text else None
    if button:
        menu_action = actions.resolve_interactive_action(button.get("id", "")) or menu_action

    if button and button.get("id", "").lower().strip() == "back_menu":
        if admin_sender:
            actions.clear_admin_edit_state_if_needed(actions.get_member(sender))
        actions.send_help_menu(sender, admin_sender, actions.get_member(sender))
        return {"status": "menu"}

    # Privacy commands must not be swallowed by an administrator's separate
    # member-edit state machine when the admin acts on their own profile.
    if admin_sender and (
        menu_action in {"PRIVACY", "MY_DATA", "DELETE_MY_DATA"}
        or text in {"CONFIRM DELETE", "CANCEL DELETE"}
    ):
        member = actions.get_member(sender)
        privacy_result = handle_member_message(actions, sender, text, raw_text, button, menu_action, member)
        if privacy_result is not None:
            return privacy_result

    admin_result = handle_admin_message(actions, sender, text, raw_text, button, menu_action, admin_sender)
    if admin_result is not None:
        return admin_result

    member = actions.get_member(sender)
    member_result = handle_member_message(actions, sender, text, raw_text, button, menu_action, member)
    if member_result is not None:
        return member_result
    return handle_submission_message(actions, sender, text, raw_text, button, menu_action, member)
