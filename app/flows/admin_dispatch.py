"""Admin command routing for the WhatsApp conversation."""

from types import ModuleType
from app.flows.admin_submission_flow import handle_admin_submission
from app.flows.admin_workflow_flow import handle_admin_workflow


def handle_admin_message(actions: ModuleType, sender: str, text: str | None, raw_text: str | None, button: dict | None, menu_action: str | None, admin_sender: bool):
    # ───────── ADMIN ─────────
    from app.flows import club_updates
    if not admin_sender:
        if (button or {}).get("id", "").startswith(("update:", "club_settings", "club_edit", "club_form", "club_apply:",
                                                   "club_history", "club_restore", "club_cancel:")) or menu_action == "CLUB_SETTINGS" or text in club_updates.COMMANDS:
            actions.send_text(sender, "Club Settings are for administrators. Send MENU for member tools.")
            return {"status": "settings_forbidden"}
        return handle_admin_submission(sender, None, raw_text, button, False)
    if admin_sender:
        command = (text or "").upper().split()
        if menu_action == "ADMIN_JOBS_UNCERTAIN" or command[:2] == ["JOBS", "UNCERTAIN"]:
            from app.services.admin_workflow_service import uncertain_deliveries
            before = None
            if len(command) > 2:
                if len(command) != 3 or not command[2].isascii() or not command[2].isdigit() or len(command[2]) > 10:
                    actions.send_text(sender, "Send JOBS UNCERTAIN to see held notifications.")
                    return {"status": "jobs_uncertain_invalid"}
                before = int(command[2])
            actions.send_text(sender, uncertain_deliveries(sender, before))
            return {"status": "jobs_uncertain"}
        admin_member = actions.get_member(sender)
        result = club_updates.handle(actions, sender, admin_member, raw_text, button)
        if result is not None:
            return result
        from app.flows.club_settings import handle
        settings_result = handle(actions, sender, admin_member, raw_text, button)
        if settings_result is not None:
            return settings_result
        if menu_action in {"ADMIN_SYSTEM", "ADMIN_FESTIVE", "ADMIN_TT_CODE"}:
            actions.clear_admin_edit_state_if_needed(admin_member)
            if menu_action == "ADMIN_SYSTEM":
                from app.whatsapp import send_admin_system_list
                if not send_admin_system_list(sender):
                    actions.send_text(sender, "SETTINGS · JOBS STATUS · JOBS UNCERTAIN · JOBS FAILED · JOBS RETRY · RECOVER TONIGHT · ADMIN")
                return {"status": "admin_system"}
            if menu_action == "ADMIN_FESTIVE":
                from app.flows.festive_flow import handle
                result = handle(actions, sender, "FESTIVE ADMIN", None)
                if result is None:
                    actions.send_text(sender, "Festive runs are unavailable. Type ADMIN for tools.")
                    return {"status": "festive_unavailable"}
                return result
            actions.send_admin_code(sender)
            return {"status": "admin_code"}
        from app.flows.admin_bulk import handle_bulk
        bulk = handle_bulk(actions, sender, admin_member, text, button, menu_action)
        if bulk is not None:
            return bulk
        result = handle_admin_workflow(actions, sender, text, button, menu_action, admin_member)
        if result is not None:
            return result
        if menu_action != "ADMIN_MENU":
            result = handle_admin_submission(sender, admin_member, raw_text, button, True)
            if result is not None:
                return result
        admin_state_text = text
        admin_state_raw_text = raw_text

        if button:
            # Button semantics are resolved centrally in help_flow.py. The
            # existing admin state machine still receives its familiar input.
            admin_button_text = {
                "ADMIN_MEMBER_HISTORY": "HISTORY",
                "ADMIN_MEMBER_CORRECT": "CORRECT",
            }.get(menu_action)
            if not admin_button_text:
                admin_button_id = button.get("id", "").lower().strip()
                admin_button_text = {
                    "admin_edit_time": "TIME",
                    "admin_edit_distance": "DISTANCE",
                    "admin_edit_both": "BOTH",
                    "admin_confirm_correction": "YES",
                    "admin_cancel_correction": "NO",
                }.get(admin_button_id)
            if admin_button_text:
                admin_state_text = admin_button_text
                admin_state_raw_text = admin_button_text

        if text and text.startswith("CORRECT "):
            return actions.correct_admin_result(
                sender,
                raw_text,
                admin_member["id"] if admin_member else None,
            )

        if text and any(text.startswith(prefix) for prefix in ("FIND ", "LOOKUP ", "SEARCH ")):
            query = raw_text.split(" ", 1)[1].strip()
            count = actions.send_member_lookup(sender, query, admin_member)
            return {"status": "member_lookup", "count": count}

        if text and any(text.startswith(prefix) for prefix in ("HISTORY ", "TIMES ")):
            identifier = raw_text.split(" ", 1)[1].strip()
            count = actions.send_submission_history(sender, identifier)
            if admin_member and count:
                actions.set_profile_state(admin_member["id"], f"ADMIN_HISTORY|{identifier}")
            return {"status": "submission_history", "count": count}

        if menu_action == "ADMIN_MENU":
            actions.clear_admin_edit_state_if_needed(admin_member)
            actions.send_admin_dashboard(sender)
            return {"status": "admin_menu"}

        state_result = actions.handle_admin_edit_state(
            sender,
            admin_member,
            admin_state_raw_text,
            admin_state_text,
        )
        if state_result:
            return state_result

        if menu_action == "ADMIN_FIND":
            actions.set_profile_state(admin_member["id"], "ADMIN_FIND")
            actions.send_text(
                sender,
                (
                    "Send a member name or phone number, e.g. Lindsay or 2772...\n"
                    "Then reply with the number to open that member."
                ),
            )
            return {"status": "member_lookup_prompt"}

        if menu_action == "ADMIN_HISTORY":
            actions.send_text(
                sender,
                "Choose Find member first, then select History from the Member Command Center.\n\n"
                "You can still type HISTORY plus a member ID or phone number.",
            )
            return {"status": "submission_history_prompt"}

        if menu_action == "ADMIN_LEADERBOARDS":
            if not actions.send_admin_leaderboard_menu_list(sender):
                actions.send_text(sender, "Reply TONIGHT LEADERBOARD, OVERALL PBs, or DATE RANGE LEADERBOARD.")
            return {"status": "admin_leaderboards"}

        if menu_action == "ADMIN_DATE_RANGE_LEADERBOARD":
            actions.set_profile_state(admin_member["id"], "ADMIN_LEADERBOARD_RANGE")
            actions.send_text(
                sender,
                (
                    "Send the inclusive date range for past TT leaderboards.\n"
                    "Each TT night will be shown separately.\n\n"
                    "Example: 2026-09-01 to 2026-09-30\n"
                    "You can also use 01/09/2026 to 30/09/2026.\n"
                    "For one TT, use the same date twice."
                ),
            )
            return {"status": "admin_leaderboard_range_prompt"}

        if menu_action == "ADMIN_JOBS_STATUS":
            actions.send_jobs_status(sender)
            return {"status": "jobs_status"}

        if menu_action == "ADMIN_JOBS_RUN":
            processed = actions.run_jobs_from_admin(sender)
            return {"status": "jobs_run", "processed": processed}

        if menu_action == "ADMIN_JOBS_FAILED":
            count = actions.send_failed_jobs(sender)
            return {"status": "jobs_failed", "count": count}

        if menu_action == "ADMIN_CORRECT":
            return actions.start_admin_correct_flow(sender, admin_member)

    return None
