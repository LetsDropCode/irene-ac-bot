"""Festival Run signup. Only confirmed entries belong on the roster."""
import secrets

from psycopg2.extras import Json

from app import whatsapp
from app.flows import festival_window, festival_responses as responses
from app.db import get_cursor

TITLE = "*Irene Festival Run · 22 March 2027*"
SLOTS = ("Before the race", "During the race", "After the race")
ROLES = ("Registration", "Parking", "Route marshal", "Water point",
         "Start and finish", "Setup and cleanup", "Standby")
STALE = "This request has expired or changed. Send VOLUNTEER to start again."


def matches(text, button):
    if button:
        return (button.get("id") or "").startswith("festival27:")
    return text in {"VOLUNTEER", "MY VOLUNTEER", "MY DUTY"} or (text or "").startswith("VOLUNTEER ")


def selection(values, options):
    if not isinstance(values, list) or not values:
        raise ValueError
    valid = [str(i) for i in range(1, len(options) + 1)]
    if any(v not in valid for v in values):
        raise ValueError
    return [options[int(i)-1] for i in valid if i in values]


def summary(entry):
    return "Available: " + ", ".join(entry["slots"]) + "\nPreferred duties: " + ", ".join(entry["roles"])


def duty_summary(duties):
    if not duties:
        return "No duties assigned yet."
    return "Assigned duties\n" + "\n".join(
        f"{slot}: {duties[slot]}" for slot in SLOTS if slot in duties
    )


def instructions():
    def choices(options):
        return "\n".join(f"{i}. {label}" for i, label in enumerate(options, 1))
    return (f"Availability\n{choices(SLOTS)}\n\nDuties\n{choices(ROLES)}\n\n"
            "Send VOLUNTEER 1,2 3,4 for before and during the race, route marshal and water point. "
            "Replace the numbers with your choices. Separate the two groups with a space.")


def process(cur, mid, text, button):
    key = (button or {}).get("id", "")
    cur.execute("SELECT id FROM members WHERE id=%s AND popia_acknowledged FOR UPDATE", (mid,))
    if not cur.fetchone():
        return "Complete registration first.", []
    cur.execute("""SELECT confirmed, duties, draft, token, expires > now() AS active
                   FROM festival_volunteers_2027 WHERE member_id=%s FOR UPDATE""", (mid,))
    row = cur.fetchone() or {}
    from app.flows import festival_plan
    def assigned(duties, full=False):
        if any(r.startswith("@") for r in duties.values()):
            duties = festival_plan.display(duties, festival_plan.load(cur, False)["shifts"], full)
        return duty_summary(duties)

    saved = row.get("confirmed")
    token = row.get("token")
    status = "Current signup\n" + summary(saved) if saved else "No confirmed signup."
    if saved:
        status += "\n" + assigned(row["duties"], text in {"MY DUTY","MY VOLUNTEER"})
        status += "\nSend VOLUNTEER WITHDRAW to withdraw."
    if text in {"MY VOLUNTEER", "MY DUTY"}:
        for slot,o in responses.offers(cur,False,mid).items():
            status += f"\n{slot} · {o['status']}"
            if o["status"]=="Pending":
                status += f"\nDUTY ACCEPT {o['id']} or DUTY DECLINE {o['id']}"
        return status + "\nVOLUNTEER ALERTS ON or VOLUNTEER ALERTS OFF for WhatsApp updates.\nVOLUNTEER THANKS ON or VOLUNTEER THANKS OFF for one post-race thank-you message.", []
    active, notice, _ = festival_window.read(cur)
    decision = key.startswith(("festival27:yes:", "festival27:no:")) or text.startswith(("VOLUNTEER YES ", "VOLUNTEER NO "))
    if not active and text != "VOLUNTEER WITHDRAW" and not (decision and (row.get("draft") or {}).get("withdraw")):
        return notice + "\n" + status, []
    if decision:
        if not token or not row["active"] or not row["draft"] or (key or text).split(":")[-1].split()[-1].lower() != token:
            return STALE, []
        if key.startswith("festival27:no:") or text.startswith("VOLUNTEER NO "):
            cur.execute("UPDATE festival_volunteers_2027 SET draft=NULL, token=NULL WHERE member_id=%s", (mid,))
            return "Cancelled. " + status, []
        if row["draft"].get("withdraw"):
            responses.sync(cur,False,mid,{},festival_plan.load(cur,False)["shifts"],"Withdrawn")
            cur.execute("DELETE FROM festival_volunteers_2027 WHERE member_id=%s", (mid,))
            return "Your Festival Run signup has been withdrawn.", []
        duties = {slot: role for slot, role in row["duties"].items()
                  if slot in row["draft"]["slots"]}
        cur.execute("""UPDATE festival_volunteers_2027 SET duties=%s,
                       revision=nextval('festival_revision_2027'), confirmed=draft, confirmed_at=now(),
                       draft=NULL, token=NULL WHERE member_id=%s""", (Json(duties), mid))
        if duties != row["duties"]:
            responses.sync(cur,False,mid,duties,festival_plan.load(cur,False)["shifts"],"Availability removed")
        return ("Signup confirmed.\n" + summary(row["draft"]) +
                "\n" + assigned(duties) + "\nSend MY VOLUNTEER to review. Send VOLUNTEER ALERTS ON to receive duty updates on WhatsApp.\nSend VOLUNTEER THANKS ON for one post-race thank-you message."), []
    new = secrets.token_hex(6)
    draft = None
    if text == "VOLUNTEER WITHDRAW":
        if not saved:
            return status, []
        draft = {"withdraw": True}
        body = "Withdraw this signup and cancel all duties?\n" + summary(saved)
    elif key == "festival27:open" or text == "VOLUNTEER":
        body = status + "\n\n" + instructions()
    else:
        try:
            if key == "festival27:form":
                data = button["data"]
                if not token or not row["active"] or row["draft"] or data.get("flow_token") != "festival27." + token:
                    return STALE, []
                slots, roles = data.get("slots"), data.get("roles")
            else:
                _, a, b = text.split()
                slots, roles = a.split(","), b.split(",")
            draft = dict(slots=selection(slots, SLOTS), roles=selection(roles, ROLES))
        except ValueError:
            return "Choose at least one valid number per group.\n" + instructions(), []
        body = (summary(draft) + "\nConfirm to save these preferences and replace any previous signup. "
                "Race organisers may use your profile name and WhatsApp number to coordinate duties. "
                "Duties for removed time slots will be cancelled. Other assignments stay in place.")
    cur.execute("""INSERT INTO festival_volunteers_2027(member_id, draft, token, expires)
                   VALUES (%s,%s,%s,now()+interval '30 minutes')
                   ON CONFLICT(member_id) DO UPDATE SET draft=excluded.draft,
                   token=excluded.token, expires=excluded.expires""", (mid, Json(draft) if draft else None, new))
    if draft is None:
        return body + "\nForm expires in 30 minutes.", new
    return (body + f"\nWithin 30 minutes send VOLUNTEER YES {new} or VOLUNTEER NO {new}.",
            [(f"festival27:yes:{new}", "Withdraw" if draft.get("withdraw") else "Confirm"),
             (f"festival27:no:{new}", "Cancel")])


def handle(actions, sender, text, button):
    from app.flows import festival_preview
    member = actions.get_member(sender)
    controls = []
    if festival_preview.matches(text, button):
        with get_cursor() as cur:
            body, controls = festival_preview.process(cur, sender, text or "", button)
    elif not member or not member.get("popia_acknowledged") or not member.get("first_name"):
        body = "Send REGISTER CHAT and complete your profile, then send VOLUNTEER."
    else:
        pending = []
        with get_cursor() as cur:
            body, controls = process(cur, member["id"], text or "", button)
            if text in {"MY DUTY","MY VOLUNTEER"} and not button:
                pending = [o for o in responses.offers(cur,False,member["id"]).values() if o["status"]=="Pending"]
        if body.startswith("Signup confirmed."):
            controls=[("offer27:subscribe","Enable duty alerts")]
        if pending:
            actions.send_text(sender,TITLE+"\n"+body)
            for o in pending:
                whatsapp.send_reply_buttons(sender,f"{o['slot']} · {o['label']}\nDeclining frees this place. Your signup stays active.",
                    [(f"offer27:accept:{o['id']}","Accept duty"),(f"offer27:decline:{o['id']}","Decline duty")])
            return {"status":"festival_volunteer"}
        body = member["first_name"] + " " + (member.get("last_name") or "") + "\n" + body
    body = TITLE + "\n" + body
    sent = (whatsapp.send_festival_form(sender, controls, body) if isinstance(controls, str)
            else controls and whatsapp.send_reply_buttons(sender, body, controls))
    if not sent:
        actions.send_text(sender, body)
    return {"status": "festival_volunteer"}
