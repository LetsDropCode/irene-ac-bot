"""Serve one private PDF to current race committee members."""
import requests

from app import graph_api, whatsapp
from app.db import get_cursor
from app.flows import festival_window as window

FILENAME = "Irene_Festival_Run_2027_Admin_Manual.pdf"


def read(cur, practice):
    if practice:
        _, _, schedule = window.read(cur)
        if not schedule["opens"] or schedule["instant"] >= schedule["opens"]:
            raise PermissionError("Practice is closed.")
    cur.execute("SELECT pdf FROM festival_manual_2027 WHERE singleton")
    row = cur.fetchone()
    return bytes(row["pdf"]) if row else None


def reply(actions, sender, practice):
    if not window.committee(sender):
        actions.send_text(sender, "Only race committee members can request the Festival Admin manual.")
        return {"status": "festival_manual_denied"}
    try:
        with get_cursor(False) as cur:
            pdf = read(cur, practice)
    except PermissionError:
        actions.send_text(sender, "Practice is closed. Send VOLUNTEER MANUAL for the official guide.")
        return {"status": "festival_practice_closed"}
    if pdf:
        try:
            result = requests.post(
                f"{graph_api.BASE}/{whatsapp.PHONE_NUMBER_ID}/media",
                headers={"Authorization": f"Bearer {whatsapp.WHATSAPP_TOKEN}"},
                data={"messaging_product": "whatsapp", "type": "application/pdf"},
                files={"file": (FILENAME, pdf, "application/pdf")},
                timeout=(whatsapp.CONNECT_TIMEOUT, whatsapp.READ_TIMEOUT),
                allow_redirects=False,
            )
            result.raise_for_status()
            media = result.json().get("id")
        except (requests.RequestException, ValueError, AttributeError):
            media = None
        if media:
            caption = ("Practice guide. Start on page 10 for the rehearsal." if practice else
                       "Festival Admin manual. See page 3 for WhatsApp commands.")
            whatsapp.send_document(sender, media, FILENAME, caption)
            return {"status": "festival_manual"}
    command = "VOLUNTEER TEST WEB" if practice else "VOLUNTEER WEB"
    actions.send_text(sender, f"PDF unavailable in chat. Send {command} and select Admin manual in the Hub.")
    return {"status": "festival_manual_unavailable"}
