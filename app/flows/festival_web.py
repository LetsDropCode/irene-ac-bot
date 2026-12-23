"""Committee edits share the bot's shift, schedule and assignment validation."""
import re

from psycopg2.extras import Json
from pydantic import BaseModel, ConfigDict, Field
from app.flows import festival_admin as admin, festival_plan as plan, festival_window as window
from app.flows import festival_volunteers as volunteers, festival_responses as replies


from app.flows import festival_messages as messages, festival_postrace as postrace


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_max_length=250)
    action: str
    practice: bool
    revision: int
    window: int
    member: int = Field(default=0,ge=0,le=2147483647)
    version: int = 0
    slot: int = Field(default=1,ge=1,le=3)
    target: str = ""
    fields: list[str] = Field(default_factory=list,max_length=16)
    recipients: list[int] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list,max_length=7)
    slots: list[str] = Field(default_factory=list,max_length=3)


def audit(cur, editor, kind, practice):
    cur.execute("""INSERT INTO festival_history_2027(practice,kind,channel,editor)
                   VALUES (%s,%s,'Web',%s)""",(practice,kind,editor[-4:]))


def enrich(cur, d, sender):
    practice = d["practice"]
    w = window.read(cur,practice=practice)[2]
    def stamp(t):
        return t.astimezone(window.TZ).strftime("%Y-%m-%dT%H:%M") if t else ""
    d.update(window=w["revision"],start=stamp(w["opens"]),end=stamp(w["closes"]),
             slots=volunteers.SLOTS,roles=volunteers.ROLES)
    d["reminders"] = messages.options(cur, practice)["reminders"]
    replies.enrich(cur,d,sender)
    if practice:
        d["registration"]="Closed" if not w["opens"] or w["instant"]>=w["closes"] else (
            "Scheduled" if w["instant"]<w["opens"] else "Open")
        d["opens"],d["closes"]=(stamp(w[k]).replace("T"," ") for k in ("opens","closes"))
    shifts = plan.load(cur,practice)["shifts"]
    d["disabled"] = [dict(s,id=k) for k,s in shifts.items() if not s["enabled"]]
    for s in d["shifts"]:
        s["mine"] = s["lead"] == sender
        s["activeLead"] = s["lead"] in d["leads"]
    d["me"] = next((p["id"] for p in d["people"] if p["phone"]==sender),None) if not practice else None
    cur.execute("""SELECT id,occurred,kind,volunteer,detail,channel,editor
                   FROM festival_history_2027 WHERE practice=%s ORDER BY id DESC""",(practice,))
    d["events"] = [dict(e, occurred=e["occurred"].astimezone(window.TZ).isoformat()) for e in cur.fetchall()]
    d["postrace"] = postrace.summary(d, postrace.eligible(cur,practice))
    return d


def change(cur, sender, c):
    practice = c.practice
    cur.execute("SELECT set_config('festival.channel','Web',true),set_config('festival.editor',%s,true)",(sender[-4:],))
    if practice:
        _,_,live = window.read(cur)
        if not live["opens"] or live["instant"] >= live["opens"]:
            raise ValueError("Practice has closed.")
    _,_,w = window.read(cur,edit=c.action=="schedule",practice=practice)
    if c.window != w["revision"]:
        raise ValueError("Registration dates changed. Refresh and review.")
    if c.action == "schedule":
        if not re.fullmatch(r"close|[0-9]{12}:[0-9]{12}",c.target):
            raise ValueError("Check registration dates.")
        body,_ = window.manage(cur,f"apply:{c.window}:{c.target}","",practice)
        if not body.startswith("Saved."):
            raise ValueError(body)
        return body
    if c.action in {"signup","withdraw"}:
        return signup(cur,sender,c)
    config = plan.load(cur,practice,True)
    if config["revision"] != c.revision:
        raise ValueError("Duty setup changed. Refresh and review.")
    if c.action == "testThanksConsent" and practice and c.target in {"on", "off"}:
        cur.execute("""UPDATE festival_practice_2027 SET thanks_opted=%s
                       WHERE member_id=%s AND confirmed IS NOT NULL RETURNING member_id""",
                    (c.target=="on", c.member))
        if not cur.fetchone():
            raise ValueError("Practice signup changed.")
        result = f"Practice thank-you consent {c.target} for #{c.member}"
        audit(cur, sender, result, practice)
        return result
    if c.action == "thanks":
        result = postrace.send(cur, c)
        audit(cur, sender, result, practice)
        return result
    if c.action == "attendance":
        from app.flows.festival_attendance import mark
        if not re.fullmatch(r"[0-9]{1,18}", c.target) or len(c.fields) != 1:
            raise ValueError("Choose a duty and attendance action.")
        return mark(cur, practice, c.member, c.version, int(c.target), c.fields[0])
    if c.action in {"broadcast", "simulate", "reminders"}:
        result = messages.change(cur, c, config["shifts"])
        audit(cur, sender, result, practice)
        return result
    if c.action in {"contact","notifications","subscribe","accept","decline","seen","memberAlerts","retry"}:
        message=replies.web_action(cur,sender,c,config["shifts"])
        if c.action in {"contact","notifications","subscribe","memberAlerts","retry"}:
            audit(cur,sender,message,practice)
        return message
    if c.action == "assign":
        target = c.target
        if re.fullmatch("@[0-9]{1,7}",target):
            target += "."+str(c.revision)
        elif not re.fullmatch("[0-7]",target):
            raise ValueError("Invalid duty.")
        key = f"save:{c.member}:{c.version}:{c.slot}:{target}"
        body,_ = admin.screen(cur,key,practice=practice,sender=sender)
        if not body.startswith("Updated "):
            raise ValueError(body)
        return body
    editor = "web:"+sender
    if c.action=="toggle" and c.target in config["shifts"]:
        key,raw="toggle:"+c.target,""
    elif c.action=="shift" and len(c.fields)==11 and all("|" not in f for f in c.fields):
        key="planedit"
        raw=plan.command(practice)+" "+" ".join(c.fields[:7])+" | "+" | ".join(c.fields[7:])
    else:
        raise ValueError("Invalid action or shift details.")
    body,rows = plan.manage(cur,practice,editor,key,raw)
    if not rows[0][0].startswith("duty27:commitplan:"):
        raise ValueError(body.splitlines()[0])
    body,_ = plan.manage(cur,practice,editor,rows[0][0].removeprefix("duty27:"),"")
    if not body.startswith("Saved."):
        raise ValueError(body)
    return body


def signup(cur,sender,c):
    remove = c.action=="withdraw"
    if not remove:
        try:
            entry = dict(slots=volunteers.selection(c.slots,volunteers.SLOTS),
                         roles=volunteers.selection(c.roles,volunteers.ROLES))
        except ValueError:
            raise ValueError("Choose at least one availability period and role.")
    if c.practice:
        if not c.member and not remove:
            cur.execute("INSERT INTO festival_practice_2027(confirmed) VALUES (%s)",(Json(entry),))
            return "Added a practice volunteer."
        cur.execute("""SELECT duties FROM festival_practice_2027 WHERE member_id=%s AND revision=%s
                       AND confirmed IS NOT NULL FOR UPDATE""",(c.member,c.version))
        person = cur.fetchone()
        if not person:
            raise ValueError("Practice volunteer changed. Refresh and review.")
        if remove:
            replies.sync(cur,True,c.member,{},plan.load(cur,True)["shifts"],"Withdrawn")
            cur.execute("DELETE FROM festival_practice_2027 WHERE member_id=%s",(c.member,))
        else:
            duties={k:v for k,v in person["duties"].items() if k in entry["slots"]}
            cur.execute("""UPDATE festival_practice_2027 SET confirmed=%s,duties=%s,revision=revision+1
                           WHERE member_id=%s""",(Json(entry),Json(duties),c.member))
            replies.sync(cur,True,c.member,duties,plan.load(cur,True)["shifts"],"Availability removed")
        return "Practice roster updated."
    cur.execute("SELECT id FROM members WHERE phone=%s AND popia_acknowledged AND first_name<>'' FOR UPDATE",(sender,))
    member=cur.fetchone()
    if not member:
        raise ValueError("Complete your member registration in WhatsApp first.")
    mid=member["id"]
    cur.execute("SELECT revision FROM festival_volunteers_2027 WHERE member_id=%s AND confirmed IS NOT NULL FOR UPDATE",(mid,))
    row=cur.fetchone()
    if (c.member,c.version)!=((mid,row["revision"]) if row else (0,0)):
        raise ValueError("Your registration changed. Refresh and review.")
    cmd="VOLUNTEER WITHDRAW" if remove else "VOLUNTEER "+",".join(c.slots)+" "+",".join(c.roles)
    body,options=volunteers.process(cur,mid,cmd,None)
    if not options:
        raise ValueError(body)
    body,_=volunteers.process(cur,mid,"",dict(id=options[0][0]))
    if not body.startswith(("Signup confirmed","Your Festival Run signup has been withdrawn")):
        raise ValueError(body)
    return body
