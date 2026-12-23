"""Send opted-in utility updates once. Never transmit a practice event."""
import requests
from app import graph_api
from app.flows import festival_postrace as postrace
from app.config import WHATSAPP_TOKEN, PHONE_NUMBER_ID
from app.db import get_cursor
from app.flows.festival_responses import settings, directory

TEMPLATES = {"volunteer":"irene_festival_duty_2027","lead":"irene_festival_roster_2027"}


def eligible(cur, row):
    if row["practice"]:
        return None
    volunteer=row["recipient"]=="volunteer"
    if not settings(cur,False)["notify_volunteers" if volunteer else "notify_leads"]:
        return None
    if row.get("kind") == "Thank you":
        from datetime import datetime
        from app.flows import festival_window as window
        if not volunteer or not postrace.can_send(datetime.now(window.TZ)):
            return None
        cur.execute("""SELECT m.phone FROM festival_volunteers_2027 v JOIN members m ON m.id=v.member_id
                       WHERE v.member_id=%s AND v.thanks_phone=m.phone AND m.popia_acknowledged
                       AND v.confirmed IS NOT NULL FOR SHARE OF v,m""", (row["volunteer"],))
        member = cur.fetchone()
        if member and postrace.eligible(cur, False, row["volunteer"]):
            return member["phone"]
        return None
    if volunteer:
        cur.execute("""SELECT m.phone FROM festival_volunteers_2027 v JOIN members m ON m.id=v.member_id
                       WHERE v.member_id=%s AND v.alert_phone=m.phone AND m.popia_acknowledged
                       FOR SHARE OF v,m""",(row["volunteer"],))
        member=cur.fetchone()
        if not member:
            return None
        if row.get("dispatch"):
            from app.flows.festival_messages import still_valid
            return member["phone"] if still_valid(cur, row) else None
        cur.execute("""SELECT status FROM festival_offers_2027 WHERE id=%s AND NOT practice AND volunteer=%s""",
                    (row["offer"],row["volunteer"]))
        offer=cur.fetchone()
        if not offer or (row["kind"]=="Assignment" and offer["status"]!="Pending"):
            return None
        if row["kind"]=="Removed":
            cur.execute("""SELECT 1 FROM festival_offers_2027 WHERE NOT practice AND volunteer=%s AND id>%s
                           AND slot=(SELECT slot FROM festival_offers_2027 WHERE id=%s)""",
                        (row["volunteer"],row["offer"],row["offer"]))
            if cur.fetchone():
                return None
        return member["phone"]
    phone=row["recipient"]
    if not directory(cur,False).get(phone,{}).get("active"):
        return None
    cur.execute("""SELECT 1 FROM festival_contacts_2027 WHERE NOT practice AND phone=%s
                   AND active AND opted FOR SHARE""",(phone,))
    return phone if cur.fetchone() else None


def deliver(ident):
    with get_cursor() as cur:
        cur.execute("""UPDATE festival_alerts_2027 SET status='Sending'
                       WHERE id=%s AND NOT practice AND status='Queued' RETURNING *""",(ident,))
        row=cur.fetchone()
        if not row:
            return
    name=TEMPLATES["volunteer" if row["recipient"]=="volunteer" else "lead"]
    status,provider="Suppressed",None
    try:
        with get_cursor(False) as cur:
            phone=eligible(cur,row)
            if phone:
                body={"messaging_product":"whatsapp","to":phone,"type":"template",
                      "template":{"name":name,"language":{"code":"en_US"},"components":[
                          {"type":"body","parameters":[{"type":"text","text":" ".join(row["message"].split())}]}]}}
                if row.get("kind") == "Thank you":
                    body["template"] = {"name":postrace.TEMPLATE,"language":{"code":"en_US"}}
                status="Uncertain"
                result=requests.post(f"{graph_api.BASE}/{PHONE_NUMBER_ID}/messages",json=body,
                                     headers={"Authorization":f"Bearer {WHATSAPP_TOKEN}"},timeout=(2,6))
                data=result.json()
                if result.ok:
                    provider=data.get("messages",[{}])[0].get("id")
                    if provider:
                        status="Meta accepted"
                elif data.get("error",{}).get("code") in {132001,132015,132016}:
                    status="Template unavailable"
                elif 400<=result.status_code<500:
                    status="Rejected"
    except (requests.RequestException,ValueError,IndexError,AttributeError):
        status="Uncertain"
    with get_cursor() as cur:
        cur.execute("UPDATE festival_alerts_2027 SET status=%s,provider_id=%s WHERE id=%s",
                    (status,provider,ident))
