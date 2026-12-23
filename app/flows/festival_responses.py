"""Shared committee directory, duty responses and transactional notifications."""
import os
import re
from psycopg2.extras import Json
from app.db import get_cursor
from app.flows import festival_window as window

CURRENT = "status IN ('Pending','Accepted')"
STALE = "This duty has changed. Reopen MY DUTY for the current list."


def committee():
    return {p.strip().removeprefix("+") for p in os.getenv("FESTIVAL_2027_COMMITTEE","").split(",")
            if window.committee(p.strip().removeprefix("+"))}


def directory(cur, practice):
    cur.execute("SELECT * FROM festival_contacts_2027 WHERE practice=%s ORDER BY name", (practice,))
    contacts = {r["phone"]:dict(r) for r in cur.fetchall()}
    for number in sorted(committee()):
        contacts.setdefault(number,dict(phone=number,name="Committee",area="Race committee",active=True,opted=False))
    return contacts


def valid_lead(cur, practice, phone):
    return directory(cur,practice).get(phone,{}).get("active",False)


def subscribe(cur, sender, enabled, practice=False):
    contact=directory(cur,practice).get(sender)
    if not contact or not contact["active"]:
        raise ValueError("Ask the committee to add you as a coordinator first.")
    cur.execute("""INSERT INTO festival_contacts_2027(practice,phone,name,area,opted) VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT(practice,phone) DO UPDATE SET opted=excluded.opted""",
                (practice,sender,contact["name"],contact["area"],enabled))
    return "Roster alerts "+("enabled." if enabled else "disabled.")


def settings(cur, practice):
    cur.execute("SELECT notify_volunteers,notify_leads FROM festival_plan_2027 WHERE practice=%s",(practice,))
    return cur.fetchone()


def notice(cur, practice, mid, offer, kind, message, lead=None, retry=False):
    from app.services.job_queue_service import enqueue_job
    prefs=settings(cur,practice)
    volunteer=lead is None
    if volunteer:
        destinations=["volunteer"]
    else:
        contacts=directory(cur,practice)
        destinations=[p for p,c in contacts.items() if c["active"] and (p==lead or p in committee())
                      and c["opted"]]
        if retry and lead!="hub":
            destinations=[lead] if lead in destinations else []
        if practice and lead and lead not in destinations:
            destinations.append(lead)
        if not destinations:
            destinations=["hub"]
    for target in destinations:
        if not prefs["notify_volunteers" if volunteer else "notify_leads"]:
            status="Paused"
        elif practice:
            status="Simulated"
        elif target=="hub":
            status="Hub only"
        else:
            status="Queued"
            if volunteer:
                cur.execute("""SELECT 1 FROM festival_volunteers_2027 v JOIN members m ON m.id=v.member_id
                               WHERE member_id=%s AND alert_phone=m.phone AND m.popia_acknowledged""",(mid,))
                if not cur.fetchone():
                    status="Not opted in"
        cur.execute("""INSERT INTO festival_alerts_2027(practice,volunteer,offer,kind,message,recipient,status)
                       VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (practice,mid,offer,kind,message,target,status))
        ident=cur.fetchone()["id"]
        if status=="Queued":
            enqueue_job("festival_alert",{"alert":ident},dedupe_key=f"festival27:{ident}",cursor=cur)


def offers(cur,practice,mid):
    cur.execute(f"""SELECT * FROM festival_offers_2027 WHERE practice=%s AND volunteer=%s AND {CURRENT}
                    ORDER BY id""",(practice,mid))
    return {o["slot"]:o for o in cur.fetchall()}


def sync(cur,practice,mid,duties,shifts,reason="Changed",refresh=None):
    """Caller already holds the signup lock. Leave unrelated responses intact."""
    current=offers(cur,practice,mid)
    for slot,old in current.items():
        duty=old["duty"]
        if duty==duties.get(slot) and refresh!=duty:
            continue
        cur.execute("UPDATE festival_offers_2027 SET status=%s,changed=now() WHERE id=%s",(reason,old["id"]))
        if reason in ("Withdrawn","Declined","Availability removed"):
            notice(cur,practice,mid,old["id"],reason,
                   f"{old['label']} ({slot}), volunteer #{mid}: {reason.lower()}",
                   shifts.get(duty,{}).get("lead",""))
        elif slot not in duties:
            notice(cur,practice,mid,old["id"],"Removed",f"{old['label']} ({slot}) removed")
    if reason=="Withdrawn" and not current:
        notice(cur,practice,mid,None,reason,f"Volunteer #{mid} withdrew without assigned duties","")
    for slot,duty in duties.items():
        if current.get(slot,{}).get("duty")==duty and refresh!=duty:
            continue
        shift=shifts.get(duty)
        label=shift["name"] if shift else duty
        cur.execute("""INSERT INTO festival_offers_2027(practice,volunteer,slot,duty,label)
                       VALUES (%s,%s,%s,%s,%s) RETURNING id""",(practice,mid,slot,duty,label))
        oid=cur.fetchone()["id"]
        msg=f"{label} ({slot})"
        if shift:
            msg+=f", report {shift['report']} SAST at {shift['point']}"
        notice(cur,practice,mid,oid,"Assignment",msg)


def respond(cur,practice,mid,oid,accept):
    from app.flows import festival_plan
    shifts=festival_plan.load(cur,practice,True)["shifts"]
    table="festival_practice_2027" if practice else "festival_volunteers_2027"
    cur.execute(f"SELECT duties FROM {table} WHERE member_id=%s AND confirmed IS NOT NULL FOR UPDATE",(mid,))
    person=cur.fetchone()
    cur.execute("""SELECT * FROM festival_offers_2027 WHERE practice=%s AND volunteer=%s AND id=%s
                   AND status='Pending' FOR UPDATE""",(practice,mid,oid))
    o=cur.fetchone()
    if not person or not o or person["duties"].get(o["slot"])!=o["duty"]:
        raise ValueError(STALE)
    status="Accepted" if accept else "Declined"
    if accept:
        revision="revision+1" if practice else "nextval('festival_revision_2027')"
        cur.execute(f"UPDATE {table} SET revision={revision} WHERE member_id=%s",(mid,))
        cur.execute("UPDATE festival_offers_2027 SET status='Accepted',changed=now() WHERE id=%s",(oid,))
    else:
        duties=person["duties"]
        del duties[o["slot"]]
        revision="revision+1" if practice else "nextval('festival_revision_2027')"
        cur.execute(f"UPDATE {table} SET duties=%s,revision={revision} WHERE member_id=%s",(Json(duties),mid))
        sync(cur,practice,mid,duties,shifts,"Declined")
    cur.execute("""INSERT INTO festival_history_2027(practice,kind,volunteer,detail) VALUES (%s,%s,%s,%s)""",
                (practice,status,mid,Json(dict(name=o["label"],slot=o["slot"]))))
    return f"{status}: {o['label']} · {o['slot']}." + ("" if accept else " Your signup and other duties remain unchanged.")


def set_member_alerts(cur,mid,phone,enabled):
    cur.execute("""UPDATE festival_volunteers_2027 SET alert_phone=%s, thanks_phone=CASE WHEN %s THEN thanks_phone END WHERE member_id=%s
                   AND confirmed IS NOT NULL RETURNING member_id""",(phone if enabled else None,enabled,mid))
    if not cur.fetchone():
        raise ValueError("Confirm a signup before choosing duty alerts.")
    return "Duty alerts enabled." if enabled else "Duty alerts and thank-you messages disabled."


def handle(actions,sender,text,button):
    key=(button or {}).get("id","")
    cmd=text or ""
    decision=re.fullmatch(r"DUTY (ACCEPT|DECLINE) ([0-9]{1,18})",cmd)
    if not decision and not key.startswith("offer27:") and cmd not in {
            "VOLUNTEER THANKS ON","VOLUNTEER THANKS OFF","VOLUNTEER ALERTS ON","VOLUNTEER ALERTS OFF","FESTIVAL ALERTS ON","FESTIVAL ALERTS OFF"}:
        return None
    try:
        with get_cursor() as cur:
            if cmd.startswith("FESTIVAL ALERTS "):
                body=subscribe(cur,sender,cmd.endswith(" ON"))
            else:
                cur.execute("SELECT id FROM members WHERE phone=%s AND popia_acknowledged",(sender,))
                member=cur.fetchone()
                if not member:
                    raise ValueError("Use your registered WhatsApp number.")
                mid=member["id"]
                match=re.fullmatch(r"offer27:(accept|decline):([0-9]{1,18})",key)
                if match or decision:
                    action,oid=(match or decision).groups()
                    body=respond(cur,False,mid,int(oid),action.upper()=="ACCEPT")
                elif cmd.startswith("VOLUNTEER THANKS "):
                    enabled = cmd.endswith(" ON")
                    cur.execute("""UPDATE festival_volunteers_2027 SET thanks_phone=%s
                                   WHERE member_id=%s AND confirmed IS NOT NULL RETURNING member_id""",
                                (sender if enabled else None,mid))
                    if not cur.fetchone():
                        raise ValueError("Confirm a signup before choosing thank-you messages.")
                    body = "Post-race thank-you message " + ("enabled." if enabled else "disabled.")
                elif cmd.startswith("VOLUNTEER ALERTS ") or key=="offer27:subscribe":
                    body=set_member_alerts(cur,mid,sender,key=="offer27:subscribe" or cmd.endswith(" ON"))
                else:
                    raise ValueError(STALE)
    except ValueError as exc:
        body=str(exc)
    actions.send_text(sender,body)
    return {"status":"festival_response"}


def enrich(cur,d,sender):
    practice=d["practice"]
    contacts=directory(cur,practice)
    d["contacts"]=list(contacts.values())
    d["leads"]=[phone for phone,c in contacts.items() if c["active"]]
    d["rosterOpted"]=contacts[sender]["opted"]
    d["notifications"]=dict(settings(cur,practice))
    cur.execute("""SELECT id,volunteer,slot,duty,label,status,changed,attendance,recorded FROM festival_offers_2027
                   WHERE practice=%s ORDER BY id DESC""",(practice,))
    d["offers"]=[dict(o,recorded=o["recorded"].astimezone(window.TZ).isoformat() if o["recorded"] else None,
                      changed=o["changed"].astimezone(window.TZ).isoformat()) for o in cur.fetchall()]
    cur.execute("""SELECT id,offer,kind,message,status,volunteer,created,recipient,seen,audience FROM festival_alerts_2027
                   WHERE practice=%s ORDER BY id DESC""",(practice,))
    d["alerts"]=[dict(a,created=a["created"].astimezone(window.TZ).isoformat()) for a in cur.fetchall()]
    opted=set()
    if not practice:
        cur.execute("""SELECT v.member_id FROM festival_volunteers_2027 v JOIN members m ON m.id=v.member_id
                       WHERE m.phone=v.alert_phone AND m.popia_acknowledged""")
        opted={r["member_id"] for r in cur.fetchall()}
    for p in d["people"]:
        p["opted"]=practice or p["id"] in opted


def web_action(cur,sender,c,shifts):
    practice=c.practice
    if c.action in {"accept","decline","memberAlerts"}:
        if not practice:
            cur.execute("SELECT 1 FROM members WHERE id=%s AND phone=%s AND popia_acknowledged",(c.member,sender))
            if not cur.fetchone():
                raise ValueError("Only the volunteer can respond to this duty.")
        if c.action=="memberAlerts":
            if practice:
                raise ValueError("Practice is simulation only.")
            return set_member_alerts(cur,c.member,sender,c.target=="on")
        if not re.fullmatch("[0-9]{1,18}",c.target):
            raise ValueError(STALE)
        return respond(cur,practice,c.member,int(c.target),c.action=="accept")
    if c.action=="seen":
        cur.execute("UPDATE festival_alerts_2027 SET seen=true WHERE practice=%s AND id=%s",(practice,c.member))
        return "Alert acknowledged."
    if c.action=="retry":
        cur.execute("""SELECT * FROM festival_alerts_2027 WHERE id=%s AND practice=%s AND
                      dispatch IS NULL AND status IN ('Rejected','Template unavailable','Not opted in','Paused','Hub only') FOR UPDATE""",
                    (c.member,practice))
        alert=cur.fetchone()
        if not alert:
            raise ValueError("This alert cannot be retried.")
        cur.execute("UPDATE festival_alerts_2027 SET status='Retried' WHERE id=%s",(alert["id"],))
        notice(cur,practice,alert["volunteer"],alert["offer"],alert["kind"],alert["message"],
               None if alert["recipient"]=="volunteer" else alert["recipient"],retry=True)
        return "Rechecked alert. Review the latest status."
    if c.action=="subscribe":
        return subscribe(cur,sender,c.target=="on",practice)
    if c.action=="notifications" and len(c.fields)==2:
        cur.execute("""UPDATE festival_plan_2027 SET notify_volunteers=%s,notify_leads=%s,
                       revision=revision+1 WHERE practice=%s""",(c.fields[0]=="on",c.fields[1]=="on",practice))
        return "Notification settings saved."
    if c.action=="contact" and len(c.fields)==4:
        name,phone,area,state=c.fields
        phone=re.sub(r"[ ()+-]","",phone)
        if phone.startswith("0"):
            phone="27"+phone[1:]
        if (not re.fullmatch("[1-9][0-9]{7,14}",phone) or not 0<len(name.strip())<=50
            or not 0<len(area.strip())<=70 or state not in {"on","off"}):
            raise ValueError("Provide a name, valid WhatsApp number and responsibility.")
        if state=="off" and (phone in committee() or any(s["lead"]==phone and s["enabled"] for s in shifts.values())):
            raise ValueError("Reassign active shifts first. Committee numbers cannot be disabled here.")
        cur.execute("""INSERT INTO festival_contacts_2027(practice,name,phone,area,active)
                       VALUES (%s,%s,%s,%s,%s) ON CONFLICT(practice,phone) DO UPDATE SET
                       name=excluded.name,area=excluded.area,active=excluded.active,
                       opted=festival_contacts_2027.opted AND excluded.active""",(practice,name,phone,area,state=="on"))
        cur.execute("UPDATE festival_plan_2027 SET revision=revision+1 WHERE practice=%s",(practice,))
        return "Coordinator saved. Hub access has not changed."
    raise ValueError("Invalid setting.")
