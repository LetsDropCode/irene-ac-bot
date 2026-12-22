"""Observe signed phone/BSUID pairs. Never authenticate by a mutable username."""

import logging
import re

from app.db import get_cursor

logger = logging.getLogger(__name__)


def observed_id(value, message):
    phone = message.get("from")
    candidate = message.get("from_user_id")
    for contact in value.get("contacts") or []:
        if not isinstance(contact, dict) or contact.get("wa_id") != phone:
            continue
        other = contact.get("user_id")
        if candidate and other and candidate != other:
            return None
        candidate = candidate or other
    if isinstance(candidate, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", candidate):
        return candidate
    return None


def remember_identity(phone, business_id):
    # Only observe existing members. Never transfer a binding on a conflict.
    try:
        with get_cursor() as cur:
            cur.execute("""
                INSERT INTO whatsapp_member_identities (member_id, business_user_id)
                SELECT id, %s FROM members WHERE phone = %s
                ON CONFLICT DO NOTHING
            """, (business_id, phone))
    except Exception:
        logger.warning("WhatsApp identity observation unavailable")
