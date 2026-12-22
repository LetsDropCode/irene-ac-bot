"""Static WhatsApp forms. Chat stays available while a form is open."""
import logging
import re
import secrets

from app import config
from app.db import get_cursor
from app.whatsapp import send_member_form

logger = logging.getLogger(__name__)
TYPES = ("RUNNER", "WALKER", "BOTH")


def eligible(member, mode):
    if not member or not member.get("popia_acknowledged") or member.get("profile_state"):
        return False
    first = member.get("first_name")
    if mode == "register":
        return not first or first == "Unknown"
    return (first and first != "Unknown" and member.get("last_name")
            and member.get("participation_type") in TYPES and member.get("leaderboard_visibility_set"))


def offer(sender, mode):
    flow_id = config.MEMBER_FLOW_IDS.get(mode)
    if not config.MEMBER_FORMS_ENABLED or not flow_id:
        return
    try:
        token = f"member.{mode}.{secrets.token_hex(24)}"
        with get_cursor() as cur:
            cur.execute("SELECT * FROM members WHERE phone = %s FOR UPDATE", (sender,))
            member = cur.fetchone()
            if not eligible(member, mode):
                return
            cur.execute("""
                UPDATE members SET member_form_token = %s,
                    member_form_expires = CURRENT_TIMESTAMP + INTERVAL '30 minutes'
                WHERE id = %s
            """, (token, member["id"]))
        data = {}
        if mode == "edit":
            data = {key: member[key] for key in ("first_name", "last_name", "participation_type")}
            data["visibility"] = "PRIVATE" if member["leaderboard_opt_out"] else "PUBLIC"
        send_member_form(sender, flow_id, token, data)
    except Exception:
        logger.warning("Member form unavailable, continuing in chat", exc_info=True)


def valid_name(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 60
            and value.isprintable() and any(c.isalpha() for c in value))


def save(sender, data):
    token = data.get("flow_token")
    match = re.fullmatch(r"member\.(register|edit)\.[0-9a-f]{48}", token or "") if isinstance(token, str) else None
    if not match or not config.MEMBER_FORMS_ENABLED or not config.MEMBER_FLOW_IDS.get(match[1]):
        return None
    first, last = data.get("first_name"), data.get("last_name")
    participation, visibility = data.get("participation_type"), data.get("visibility")
    if (not valid_name(first) or not valid_name(last) or first.strip().lower() == "unknown"
            or participation not in TYPES or visibility not in ("PRIVATE", "PUBLIC")):
        return None
    # The profile update trigger consumes the token in the same transaction.
    with get_cursor() as cur:
        cur.execute("""
            UPDATE members SET first_name = %s, last_name = %s, participation_type = %s,
                leaderboard_opt_out = %s, leaderboard_visibility_set = TRUE
            WHERE phone = %s AND member_form_token = %s AND member_form_expires > CURRENT_TIMESTAMP
                AND popia_acknowledged AND profile_state IS NULL
            RETURNING id
        """, (first.strip(), last.strip(), participation, visibility == "PRIVATE", sender, token))
        return match[1] if cur.fetchone() else None


def complete(actions, sender, data):
    mode = save(sender, data)
    if not mode:
        actions.send_text(sender, "I couldn't save this form. Send HI to resume setup or EDIT PROFILE to review your details.")
        return {"status": "member_form_rejected"}
    if mode == "edit":
        actions.send_text(sender, "✅ Profile updated. Your results are " +
                          ("private." if data["visibility"] == "PRIVATE" else "visible on public leaderboards."))
        return {"status": "profile_updated"}
    return welcome(actions, sender, data["visibility"] == "PRIVATE")


def welcome(actions, sender, private):
    actions.send_text(
        sender,
        "✅ Your TT profile is complete. "
        + ("Your results will stay private." if private else "Your results can appear on public leaderboards.")
        + "\n\nAt TT, send the event code to check in, then record and confirm your result. "
        "Your profile stays with you across seasons. Type HOW TT WORKS for a quick guide.",
    )
    actions.send_onboarding_next_steps(sender)
    return {"status": "profile_complete"}
