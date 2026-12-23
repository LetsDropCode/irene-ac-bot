# app/whatsapp.py

import logging
import os
from app import graph_api
import time
import hashlib
import json
import requests
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, Any
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.validation import time_to_seconds
from app.services.insight_services import seconds_to_pace
from app.branding import SHORT_BRAND_NAME, TAGLINE, WHATSAPP_FOOTER
from app.config import PHONE_NUMBER_ID, WHATSAPP_TOKEN, WHATSAPP_ADMIN_DATE_FLOW_ID

CONNECT_TIMEOUT = float(os.getenv("WHATSAPP_CONNECT_TIMEOUT", "2"))
READ_TIMEOUT = float(os.getenv("WHATSAPP_READ_TIMEOUT", "5"))

_session = requests.Session()
logger = logging.getLogger(__name__)
_inbound_delivery = ContextVar("inbound_delivery", default=None)


@contextmanager
def queue_inbound_replies(message_id: str | None, *, navigation=None):
    """Collect durable reply IDs and give messages stable keys across retries."""
    state = {"navigation": navigation, "message_id": message_id, "sequence": 0, "job_ids": []}
    token = _inbound_delivery.set(state)
    try:
        yield state["job_ids"]
    finally:
        _inbound_delivery.reset(token)


def _mask_phone(value: str | None) -> str:
    if not value:
        return "unknown"
    if len(value) <= 4:
        return "****"
    return f"***{value[-4:]}"


def _graph_url() -> str:
    return f"{graph_api.BASE}/{PHONE_NUMBER_ID}/messages"


def _format_confirmation_body(distance: str, time: str) -> str:
    lines = [
        "Ready to save this TT result?",
        "",
        f"Distance: {distance} km",
        f"Time: {time}",
    ]

    try:
        pace = seconds_to_pace(time_to_seconds(time), distance)
    except (TypeError, ValueError):
        pace = None

    if pace:
        lines.append(f"Pace: {pace}")

    lines.extend([
        "",
        "Confirm to lock it in, or edit if anything looks off.",
    ])
    return "\n".join(lines)


# ─────────────────────────────────────────────
# INTERNAL SEND HELPER (HARD LOGGING)
# ─────────────────────────────────────────────
def _send(payload: Dict[str, Any]) -> bool:
    state = _inbound_delivery.get()
    # Only collapse repeated navigation within one webhook. A fresh MENU
    # command (even a second later) must always work.
    is_menu = payload.get("interactive", {}).get("type") == "list"
    if state and is_menu and state.get("last_menu") == payload:
        return True
    # Every outbound path, including CLI campaigns and generated follow-ups,
    # first persists a queue row. Context adds a stable key where available.
    sequence = state["sequence"] if state else None
    dedupe_key = None
    if state and state["message_id"]:
        payload_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        dedupe_key = f"outbound:{state['message_id']}:{sequence}:{payload_hash}"
    from app.services.job_queue_service import enqueue_whatsapp_send

    options = {"navigation": state["navigation"]} if state and state.get("navigation") else {}
    job_id = enqueue_whatsapp_send(payload, dedupe_key=dedupe_key, **options)
    if job_id is None:
        raise RuntimeError("Could not queue WhatsApp reply")
    if state:
        state["last_menu"] = payload if is_menu else None
        state["sequence"] = sequence + 1
        state["job_ids"].append(job_id)
    return True


def _send_direct(payload: Dict[str, Any], *, guarded=False) -> bool:
    message_type = payload.get("type")
    recipient = payload.get("to")
    logger.info(
        "WhatsApp send attempt: type=%s to=%s",
        message_type,
        _mask_phone(recipient),
    )

    if not WHATSAPP_TOKEN or not PHONE_NUMBER_ID:
        logger.error(
            "WhatsApp env vars missing: token_present=%s phone_number_id_present=%s",
            bool(WHATSAPP_TOKEN),
            bool(PHONE_NUMBER_ID),
        )
        return False

    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }

    try:
        response = _session.post(
            _graph_url(),
            json=payload,
            headers=headers,
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            **({"allow_redirects": False} if guarded else {}),
        )

        if guarded:
            if 200 <= response.status_code < 300:
                # Require a provider acknowledgement, not just a proxy's 200.
                messages = response.json().get("messages")
                if messages and messages[0].get("id"):
                    return True
            elif 400 <= response.status_code < 500 and response.status_code != 408:
                if response.json().get("error"):
                    return False
            raise RuntimeError("Unconfirmed WhatsApp response")

        if not response.ok:
            logger.warning(
                "WhatsApp send failed: status=%s to=%s",
                response.status_code,
                _mask_phone(recipient),
            )
        else:
            logger.info(
                "WhatsApp send succeeded: status=%s to=%s",
                response.status_code,
                _mask_phone(recipient),
            )

        return response.ok

    except requests.RequestException as e:
        if guarded:
            if isinstance(e, requests.ConnectTimeout):
                return False
            raise
        logger.exception("WhatsApp send exception to=%s: %s", _mask_phone(recipient), e)
        return False


# ─────────────────────────────────────────────
# BASIC TEXT MESSAGE
# ─────────────────────────────────────────────
def send_text(to: str, text: str) -> bool:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {
            "body": text
        },
    }
    return _send(payload)


def send_document(to: str, media_id: str, filename: str, caption: str) -> bool:
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "document",
        "document": {"id": media_id, "filename": filename, "caption": caption},
    })


def send_image(to: str, image_url: str, caption: str | None = None) -> bool:
    """Send a publicly accessible image in the active WhatsApp conversation."""
    image = {"link": image_url}
    if caption:
        image["caption"] = caption
    return _send({
        "messaging_product": "whatsapp",
        "to": to,
        "type": "image",
        "image": image,
    })


# ─────────────────────────────────────────────
# MAIN MENU LIST
# ─────────────────────────────────────────────
def send_main_menu_list(to: str, admin: bool = False, member: dict | None = None) -> bool:
    """Send the member menu using the already-loaded sharing preference."""
    from app.services.club_updates import bulletin
    name = (member or {}).get("first_name")
    greeting = f"Hi {name[:60]} 👋 " if name and name != "Unknown" else ""
    rows = [
        {
            "id": "menu_submit",
            "title": "Submit result",
            "description": "Check in and submit tonight's TT.",
        },
        {
            "id": "menu_profile",
            "title": "My profile",
            "description": "View or edit your details.",
        },
        {
            "id": "menu_season",
            "title": "My season",
            "description": "This calendar year: attendance and season bests.",
        },
        {
            "id": "menu_leaderboard",
            "title": "Leaderboards",
            "description": "Tonight, season bests, all-time PBs and rankings.",
        },
        {
            "id": "menu_club",
            "title": "Club Hub",
            "description": "News, club events, shop and league standings.",
        },
        {
            "id": "menu_notifications",
            "title": "Notifications",
            "description": "Choose reminders, milestone messages and recaps.",
        },
        {
            "id": "menu_history",
            "title": "My history",
            "description": "Browse your TT results by calendar year.",
        },
        {
            "id": "menu_privacy",
            "title": "Privacy choices",
            "description": "Consent, sharing, MY DATA and deletion.",
        },
    ]

    if member and member.get("leaderboard_opt_out"):
        rows.append({
            "id": "menu_opt_in",
            "title": "Show my results",
            "description": "Show my results on public leaderboards again.",
        })
    else:
        rows.append({
            "id": "menu_opt_out",
            "title": "Hide my results",
            "description": "Hide my results from public leaderboards.",
        })

    if admin:
        rows.extend([
            {
                "id": "admin_menu",
                "title": "Admin tools",
                "description": "Code, status, pending and resend tools.",
            },
        ])

    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": f"🌳 {SHORT_BRAND_NAME}"},
            "body": {"text": f"{bulletin()}{greeting}{TAGLINE}. What would you like to do?"},
            "footer": {"text": "Send NEWS for updates or HELP for the menu."},
            "action": {
                "button": "Open menu",
                "sections": [
                    {
                        "title": "Member options",
                        "rows": rows,
                    }
                ],
            },
        },
    }
    return _send(payload)


# ─────────────────────────────────────────────
# ADMIN MENU LIST
# ─────────────────────────────────────────────
def send_admin_menu_list(to: str, body="🔐 *Irene AC Admin*") -> bool:
    return send_admin_workflow_list(to, body, [
        ("admin_tt_status", "Latest TT", "Event summary, TT code and previous dates"),
        ("admin_pending", "Pending results", "Review outstanding results and resume prompts"),
        ("admin_find", "Find member", "Search by name or phone"),
        ("admin_add_tt", "Add missed TT", "Choose a member and event date"),
        ("admin_correct", "Correct result", "Review history before editing"),
        ("admin_recent_changes", "Recent changes", "Review or undo corrections"),
        ("admin_leaderboards", "Leaderboards", "Tonight, personal bests or date range"),
        ("admin_festive", "Festive admin", "Manage festive runs"),
        ("admin_system", "System", "Queue health, failed jobs and recovery"),
        ("back_menu", "Member menu", "Return to member tools"),
    ], "Admin tools")


def send_admin_system_list(to):
    from app.flows.festival_window import committee
    return send_admin_workflow_list(to, "⚙️ *System*\nReview the queue or preview a recovery action.", [
        *([("duty27:home", "Festival volunteers", "View signups and assign race duties")] if committee(to) else []),
        ("club_settings", "Club Settings", "TT hours, deadlines, reminders and links"),
        ("admin_jobs_status", "Queue status", "Pending, running and failed jobs"),
        ("admin_jobs_uncertain", "Uncertain deliveries", "Review TT sends held to prevent duplicates"),
        ("admin_jobs_failed", "Failed jobs", "Inspect recent failures"),
        ("admin_jobs_retry", "Retry failed", "Preview up to 10 oldest failures"),
        ("admin_recover_tonight", "Recover tonight", "Preview eligible TT reminders"),
        ("admin_menu", "Admin home", "Return to overview"),
    ], "System tools")


def send_admin_leaderboard_menu_list(to: str) -> bool:
    """Keep admin leaderboard views reachable within list row limits."""
    return _send({
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "🌳 Irene AC leaderboards"},
            "body": {"text": "Choose a leaderboard view."},
            "footer": {"text": WHATSAPP_FOOTER},
            "action": {
                "button": "Choose view",
                "sections": [{
                    "title": "Leaderboards",
                    "rows": [
                        {
                            "id": "admin_tonight_leaderboard",
                            "title": "Tonight leaderboard",
                            "description": "Show tonight's TT results.",
                        },
                        {
                            "id": "admin_overall_leaderboard",
                            "title": "Overall PBs",
                            "description": "Show fastest 8km, 6km and 4km PBs.",
                        },
                        {
                            "id": "admin_date_range_leaderboard",
                            "title": "Date range",
                            "description": "Pull past TT leaderboards.",
                        },
                        {"id": "admin_menu", "title": "Admin home"},
                    ],
                }],
            },
        },
    })


# ─────────────────────────────────────────────
# ADMIN PENDING ACTION BUTTONS
# ─────────────────────────────────────────────
def send_admin_pending_actions(to: str, body: str) -> bool:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {
                            "id": "admin_recover_tonight",
                            "title": "Resend prompts",
                        },
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": "admin_tt_status",
                            "title": "Status",
                        },
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": "admin_menu",
                            "title": "Admin tools",
                        },
                    },
                ],
            },
        },
    }
    return _send(payload)


def send_admin_edit_field_buttons(to: str, body: str) -> bool:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "admin_edit_time", "title": "Time"}},
                    {"type": "reply", "reply": {"id": "admin_edit_distance", "title": "Distance"}},
                    {"type": "reply", "reply": {"id": "admin_edit_both", "title": "Both"}},
                ],
            },
        },
    }
    return _send(payload)


def send_admin_confirm_correction_buttons(to: str, body: str) -> bool:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "admin_confirm_correction", "title": "Yes"}},
                    {"type": "reply", "reply": {"id": "admin_cancel_correction", "title": "No"}},
                ],
            },
        },
    }
    return _send(payload)


def send_admin_date_calendar(to: str, member_name: str, flow_token: str) -> bool:
    if not WHATSAPP_ADMIN_DATE_FLOW_ID:
        return False
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "flow",
            "body": {"text": f"*Add missed TT: {member_name}*\n\nChoose today or a past date in the calendar, or type DD/MM/YYYY or YYYY-MM-DD.\nCANCEL stops entry. ADMIN returns home."},
            "action": {
                "name": "flow",
                "parameters": {
                    "flow_message_version": "3",
                    "flow_id": WHATSAPP_ADMIN_DATE_FLOW_ID,
                    "flow_token": flow_token,
                    "flow_cta": "Choose TT date",
                    "flow_action": "navigate",
                    "flow_action_payload": {
                        "screen": "TT_DATE",
                        "data": {"max_date": datetime.now(ZoneInfo("Africa/Johannesburg")).date().isoformat()},
                    },
                },
            },
        },
    })


def send_reply_buttons(to: str, body: str, choices: list[tuple[str, str]]) -> bool:
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "button", "body": {"text": body},
            "action": {"buttons": [
                {"type": "reply", "reply": {"id": reply_id, "title": title}}
                for reply_id, title in choices
            ]},
        },
    })


send_admin_submission_buttons = send_reply_buttons


def send_admin_member_center_buttons(to: str, body: str) -> bool:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "admin_member_history", "title": "History"}},
                    {"type": "reply", "reply": {"id": "admin_member_correct", "title": "Correct result"}},
                    {"type": "reply", "reply": {"id": "admin_add_tt", "title": "Add missed TT"}},
                ],
            },
        },
    }
    return _send(payload)


# ─────────────────────────────────────────────
# LEADERBOARD SUBMENU
# ─────────────────────────────────────────────
def send_leaderboard_menu_list(to: str) -> bool:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": f"🌳 {SHORT_BRAND_NAME} leaderboards"},
            "body": {"text": "Celebrate the miles, moments and milestones."},
            "footer": {"text": WHATSAPP_FOOTER},
            "action": {
                "button": "Choose view",
                "sections": [
                    {
                        "title": "Leaderboard options",
                        "rows": [
                            {
                                "id": "leaderboard_tonight",
                                "title": "Tonight leaderboard",
                                "description": "Tonight's TT results.",
                            },
                            {
                                "id": "leaderboard_season",
                                "title": "Season leaderboard",
                                "description": "This year's bests; type SEASON LEADERBOARD 2026 for a past year.",
                            },
                            {
                                "id": "leaderboard_overall",
                                "title": "Overall PBs",
                                "description": "Fastest 8km, 6km and 4km PBs.",
                            },
                            {
                                "id": "leaderboard_my_ranking",
                                "title": "My ranking",
                                "description": "Your all-time PB rank for each distance.",
                            },
                        ],
                    }
                ],
            },
        },
    }
    return _send(payload)


# ─────────────────────────────────────────────
# PARTICIPATION BUTTONS (RUNNER / WALKER / BOTH)
# ─────────────────────────────────────────────
def send_participation_buttons(to: str, onboarding=False):
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": ("*Step 2 of 3*\n" if onboarding else "") + "How do you usually participate? Tap a button or type Runner, Walker or Both."},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "RUNNER", "title": "🏃 Runner"}},
                    {"type": "reply", "reply": {"id": "WALKER", "title": "🚶 Walker"}},
                    {"type": "reply", "reply": {"id": "BOTH", "title": "🔄 Both"}},
                ]
            },
        },
    }
    _send(payload)


def send_leaderboard_visibility_buttons(to: str):
    """Ask new members for a separate public-leaderboard preference."""
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {
                "text": (
                    "*Step 3 of 3*\nWould you like your name and TT results to appear on "
                    "Irene AC public leaderboards?\n\n"
                    "This is separate from storing your TT profile and results. "
                    "Tap a button or type PUBLIC or PRIVATE. You can change this later."
                )
            },
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {"id": "onboarding_show_results", "title": "🏆 Show my results"},
                    },
                    {
                        "type": "reply",
                        "reply": {"id": "onboarding_keep_private", "title": "🔒 Keep private"},
                    },
                ]
            },
        },
    }
    _send(payload)


# ─────────────────────────────────────────────
# PROFILE ACTION BUTTONS
# ─────────────────────────────────────────────
def send_profile_buttons(to: str, body: str, *, overview=False):
    options = ([("menu_edit_profile", "Edit profile"), ("menu_progress", "My progress")]
               if overview else [("edit_name", "Edit name"), ("edit_type", "Change type")])
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": key, "title": title}}
                    for key, title in [*options, ("back_menu", "Menu")]
                ]
            },
        },
    }
    _send(payload)


# ─────────────────────────────────────────────
# DISTANCE BUTTONS (4 / 6 / 8 km)
# ─────────────────────────────────────────────
def send_distance_buttons(to: str, intro: str = "") -> None:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {
                "text": intro + "Select your TT distance:"
            },
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {
                            "id": "4km",
                            "title": "🏃 4 km"
                        }
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": "6km",
                            "title": "🏃 6 km"
                        }
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": "8km",
                            "title": "🏃 8 km"
                        }
                    },
                ]
            },
        },
    }
    _send(payload)


# ─────────────────────────────────────────────
# BOTH MEMBER SUBMISSION TYPE BUTTONS
# ─────────────────────────────────────────────
def send_both_submission_buttons(to: str, intro: str = "") -> None:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {
                "text": intro + "What would you like to submit?"
            },
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {
                            "id": "submit_distance",
                            "title": "📏 Distance"
                        }
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": "submit_workout",
                            "title": "🚶 Workout"
                        }
                    },
                ]
            },
        },
    }
    _send(payload)


# ─────────────────────────────────────────────
# CONFIRM / EDIT BUTTONS
# ─────────────────────────────────────────────
def send_confirm_buttons(
    to: str,
    distance: str,
    time: str,
) -> None:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {
                "text": _format_confirmation_body(distance, time)
            },
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {
                            "id": "confirm",
                            "title": "✅ Confirm"
                        }
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": "edit",
                            "title": "✏️ Edit"
                        }
                    },
                ]
            },
        },
    }
    _send(payload)


def send_workout_confirm_buttons(to: str, workout: str) -> None:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": f"Save this workout?\n\n{workout}"},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "confirm", "title": "✅ Confirm"}},
                    {"type": "reply", "reply": {"id": "edit", "title": "✏️ Edit"}},
                ]
            },
        },
    }
    _send(payload)


def send_self_correction_confirm_buttons(to: str, body: str) -> None:
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "self_correction_confirm", "title": "✅ Confirm"}},
                    {"type": "reply", "reply": {"id": "self_correction_cancel", "title": "✖ Cancel"}},
                ]
            },
        },
    }
    _send(payload)


def send_onboarding_actions(to: str, checkin_available: bool = False, *, private: bool = True):
    from app.services.club_updates import welcome
    visibility = "Your results will stay private." if private else "Your results can appear on public leaderboards."
    buttons = [
        {"type": "reply", "reply": {"id": "menu_how_tt_works", "title": "How TT works"}},
        {"type": "reply", "reply": {"id": "menu_profile", "title": "My profile"}},
    ]
    if checkin_available:
        buttons.append({"type": "reply", "reply": {"id": "menu_submit", "title": "Check in"}})
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {"type": "button", "body": {"text":
            f"{welcome()}✅ Your TT profile is complete. {visibility}\n\n"
            "At TT, send the event code to check in, then record and confirm your result. "
            "Send NOTIFICATIONS to choose reminders and milestones."},
            "action": {"buttons": buttons}},
    })


def send_admin_workflow_buttons(to, body, buttons):
    return _send({"messaging_product": "whatsapp", "to": to, "type": "interactive",
                  "interactive": {"type": "button", "body": {"text": body}, "action": {
                      "buttons": [{"type": "reply", "reply": {"id": key, "title": label}}
                                  for key, label in buttons]}}})


def send_admin_workflow_list(to, body, rows, label="Choose"):
    return _send({"messaging_product": "whatsapp", "to": to, "type": "interactive",
                  "interactive": {"type": "list", "body": {"text": body}, "action": {
                      "button": label, "sections": [{"title": "Admin options", "rows": [
                          {"id": key, "title": title, "description": description}
                          for key, title, description in rows]}]}}})


def send_member_form(to, flow_id, token, data):
    label = "Edit profile" if data else "Complete setup"
    body = ("Review your details and leaderboard sharing. Prefer chat? Send EDIT CHAT."
            if data else "Set up your TT profile and choose who sees your results. Prefer chat? Send REGISTER CHAT.")
    screen = {"screen": "PROFILE"}
    if data:
        screen["data"] = data
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "flow",
            "body": {"text": body + "\n\nThis form expires in 30 minutes."},
            "action": {"name": "flow", "parameters": {
                "flow_message_version": "3", "flow_id": flow_id, "flow_token": token,
                "flow_cta": label, "flow_action": "navigate", "flow_action_payload": screen,
            }},
        },
    })


def send_history_years(to, years, offset):
    page = years[offset:offset + 10]
    more = len(years) > offset + 10
    rows = [(f"history_year_{y}", str(y), f"See your {y} TT history") for y in page[:9 if more else 10]]
    if more:
        rows.append((f"history_older_{offset + 9}", "Older years", "Show earlier seasons"))
    return _member_list(to, "Choose year", "📚 *Your TT history*\nChoose a year or send MY HISTORY " + str(page[0]) + ".", rows)


def _member_list(to, title, body, rows):
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "list", "body": {"text": body},
            "action": {"button": title, "sections": [{"title": title, "rows": [
                {"id": key, "title": label, "description": info}
                for key, label, info in rows
            ]}]},
        },
    })


def send_club_link(to: str, url: str, *, label: str, body: str) -> bool:
    return _send(club_link_payload(to, url, label=label, body=body))


def club_link_payload(to: str, url: str, *, label: str, body: str, footer="Send MENU to return to the main menu.") -> dict:
    return {
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "cta_url",
            "body": {"text": body},
            "footer": {"text": footer},
            "action": {
                "name": "cta_url",
                "parameters": {"display_text": label, "url": url},
            },
        },
    }


def send_club_hub(to):
    from app.flows.festival_window import committee
    from app.services.festive_config import enabled
    rows = [
        ("menu_news", "Club news", "See the latest bot updates."),
        ("festival27:open", "Festival volunteers", "Irene Festival Run · 22 March 2027"),
        ("menu_shop", "The Irene Shop", "Browse club gear."),
        ("menu_league_standings", "League standings", "View the Irene League standings."),
        ("back_menu", "Main menu", "Return to TT options."),
    ]
    if committee(to):
        rows.insert(0, ("duty27:home", "Race committee", "Volunteer roster and registration dates"))
    if enabled(to):
        rows.insert(0, ("club_runs", "Festive runs", "Browse the calendar. Send FESTIVE HELP for hosting and joining."))
    return _member_list(to, "Club Hub", "🌳 *Irene AC Club Hub*\nChoose a club activity or update.", rows)


def send_notification_settings(to, member, recaps_available):
    rows = []
    lines = ["🔔 *Your notifications*"]
    for key, label, detail in [
        ("reminders", "Reminders", "Unfinished TT results"),
        ("milestones", "Milestones", "Attendance celebrations"),
        ("recaps", "Recaps", "Monthly activity summaries"),
    ]:
        current = bool(member.get(f"{key}_opt_in"))
        available = key != "recaps" or recaps_available
        state = "On" if current else "Off"
        lines.append(f"{label} · {state}" + ("" if available else " (delivery unavailable)"))
        if current or available:
            value = "off" if current else "on"
            rows.append((f"pref_{key}_{value}", f"Turn {label.lower()} {value}", detail))
    rows.append(("back_menu", "Main menu", "Return without changes."))
    lines.append("\nChoose one change or send REMINDERS, MILESTONES or RECAPS followed by ON or OFF.")
    return _member_list(to, "Change settings", "\n".join(lines), rows)


def send_result_actions(to, body):
    return send_admin_workflow_buttons(to, body, [("menu_progress", "My progress"), ("back_menu", "Menu")])


def acknowledge_inbound(message_id, timestamp):
    """Best effort only. Never put transient feedback into the retry queue."""
    if not isinstance(message_id, str) or not message_id.startswith("wamid."):
        return
    if not PHONE_NUMBER_ID or not WHATSAPP_TOKEN:
        return
    try:
        if not -5 <= time.time() - int(timestamp) <= 25:
            return
        payload = {"messaging_product": "whatsapp", "status": "read", "message_id": message_id}
        if os.getenv("WHATSAPP_TYPING_ENABLED", "true").lower() == "true":
            payload["typing_indicator"] = {"type": "text"}
        response = requests.post(
            _graph_url(), headers={"Authorization": f"Bearer {WHATSAPP_TOKEN}"},
            json=payload, timeout=(0.6, 1), allow_redirects=False,
        )
        if response.status_code != 200:
            logger.warning("WhatsApp feedback HTTP %s", response.status_code)
    except Exception:
        logger.warning("WhatsApp feedback unavailable")


def send_club_settings_form(to, token, values, body):
    from app.config import WHATSAPP_CLUB_SETTINGS_FLOW_ID
    if not WHATSAPP_CLUB_SETTINGS_FLOW_ID:
        return False
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "flow", "body": {"text": body},
            "action": {"name": "flow", "parameters": {
                "flow_message_version": "3", "flow_id": WHATSAPP_CLUB_SETTINGS_FLOW_ID,
                "flow_token": token, "flow_cta": "Edit settings", "flow_action": "navigate",
                "flow_action_payload": {"screen": "SETTINGS", "data": values},
            }},
        },
    })


def send_club_update_form(to, token, data, body):
    from app.config import WHATSAPP_CLUB_UPDATES_FLOW_ID, WHATSAPP_CLUB_UPDATES_BLANK_FLOW_ID
    flow_id = WHATSAPP_CLUB_UPDATES_FLOW_ID
    # On iOS an explicit empty initial value triggers validation on open.
    if flow_id and WHATSAPP_CLUB_UPDATES_BLANK_FLOW_ID and not (data.get("value") or "").strip():
        flow_id = WHATSAPP_CLUB_UPDATES_BLANK_FLOW_ID
        data = {key: val for key, val in data.items() if key != "value"}
    if not flow_id:
        return False
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "flow", "body": {"text": body},
            "action": {"name": "flow", "parameters": {
                "flow_message_version": "3", "flow_id": flow_id,
                "flow_token": token, "flow_cta": "Open editor", "flow_action": "navigate",
                "flow_action_payload": {"screen": "UPDATE", "data": data},
            }},
        },
    })


def send_festival_form(to, token, body):
    flow_id = os.getenv("FESTIVAL_2027_FLOW_ID", "").strip()
    if not flow_id:
        return False
    return _send({
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "flow", "body": {"text": body},
            "action": {"name": "flow", "parameters": {
                "flow_message_version": "3", "flow_id": flow_id,
                "flow_token": "festival27." + token, "flow_cta": "Volunteer",
                "flow_action": "navigate", "flow_action_payload": {"screen": "SIGNUP"},
            }},
        },
    })
