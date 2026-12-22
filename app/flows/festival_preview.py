"""Stateless committee rehearsal. Never create a signup, draft or assignment."""
import re

from app.flows import festival_window
from app.flows.festival_volunteers import ROLES, SLOTS, selection, summary, instructions

LABEL = "*Committee test · No signup will be saved*"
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
        if len(choice) != 2 or choice[0] not in {"YES", "NO"} or not valid(choice[1]):
            return EXPIRED, []
        result = "Test confirmation succeeded" if choice[0] == "YES" else "Test cancelled"
        return f"{result}. No registration was saved. Send VOLUNTEER TEST to repeat.", []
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
    return (f"{LABEL}\n{summary(entry)}\nSend VOLUNTEER TEST YES {stamp} or VOLUNTEER TEST NO {stamp}.",
            [(f"festival27:test:YES:{stamp}", "Confirm test"), (f"festival27:test:NO:{stamp}", "Cancel test")])
