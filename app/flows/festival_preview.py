"""Anonymous practice entries are isolated from official signups."""
import re
import secrets

from psycopg2.extras import Json

from app.flows import festival_window
from app.flows.festival_volunteers import ROLES, SLOTS, selection, summary, instructions

LABEL = "*Committee test · Practice roster only*"
EXPIRED = "Test expired. Send VOLUNTEER TEST to restart."


def matches(text, button):
    key = (button or {}).get("id", "")
    if key == "festival27:form":
        token = str((button.get("data") or {}).get("flow_token", ""))
        return token.startswith("festival27.test.")
    return key.startswith("festival27:test") or (text or "").split()[:2] == ["VOLUNTEER", "TEST"]


def process(cur, sender, text, button):
    if not festival_window.committee(sender):
        return "Test access is reserved for the race committee. Send VOLUNTEER for registration dates.", []
    _, _, window = festival_window.read(cur)
    now = window["instant"]
    if not window["opens"] or now >= window["opens"]:
        return "Testing is only available before scheduled registration opens. Send VOLUNTEER for details.", []
    stamp = f"{window['revision']}.{int(now.timestamp())}"
    key = (button or {}).get("id", "")
    parts = text.split()[2:]
    if key == "festival27:test" or (not key and not parts):
        body = instructions().replace("VOLUNTEER 1,2", "VOLUNTEER TEST 1,2")
        return f"{LABEL}\n{body}\nTest expires in 30 minutes.", "test." + stamp

    def valid(value):
        rev, _, seconds = value.partition(".")
        return (rev == str(window["revision"]) and re.fullmatch(r"[0-9]{10}", seconds)
                and 0 <= now.timestamp() - int(seconds) < 1800)

    if key.startswith("festival27:test:") or (parts and parts[0] in {"YES", "NO"}):
        choice = key.split(":")[2:] if key else parts
        if len(choice) != 2 or choice[0] not in {"YES", "NO"}:
            return EXPIRED, []
        stamp, _, token = choice[1].lower().rpartition(".")
        if not valid(stamp) or not re.fullmatch("[a-f0-9]{16}", token):
            return EXPIRED, []
        if choice[0] == "NO":
            cur.execute("""DELETE FROM festival_practice_2027 WHERE token=%s AND confirmed IS NULL
                           RETURNING member_id""", (token,))
            return ("Test cancelled." if cur.fetchone() else EXPIRED), []
        cur.execute("""UPDATE festival_practice_2027 SET confirmed=draft, draft=NULL, token=NULL, expires=NULL
                       WHERE token=%s AND confirmed IS NULL AND expires>clock_timestamp()
                       RETURNING member_id""", (token,))
        row = cur.fetchone()
        if not row:
            return EXPIRED, []
        return (f"{LABEL}\nTest volunteer #{row['member_id']} added. Send VOLUNTEER ADMIN TEST to assign duties.",
                [("duty27:test:home", "Test roster")])
    try:
        if key == "festival27:form":
            data = button["data"]
            if not valid(data["flow_token"].removeprefix("festival27.test.")):
                return EXPIRED, []
            slots, roles = data.get("slots"), data.get("roles")
        else:
            a, b = parts
            slots, roles = a.split(","), b.split(",")
        entry = dict(slots=selection(slots, SLOTS), roles=selection(roles, ROLES))
    except ValueError:
        return "Invalid test choices. Send VOLUNTEER TEST to try again.", []
    token = secrets.token_hex(8)
    cur.execute("DELETE FROM festival_practice_2027 WHERE confirmed IS NULL AND expires<=now()")
    cur.execute("""INSERT INTO festival_practice_2027(draft,token,expires)
                   VALUES (%s,%s,now()+interval '30 minutes')""", (Json(entry), token))
    stamp += "." + token
    return (f"{LABEL}\n{summary(entry)}\nSend VOLUNTEER TEST YES {stamp} or VOLUNTEER TEST NO {stamp}.",
            [(f"festival27:test:YES:{stamp}", "Confirm test"), (f"festival27:test:NO:{stamp}", "Cancel test")])
