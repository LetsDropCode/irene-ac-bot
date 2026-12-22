"""Race committee access and South African registration dates."""
from datetime import datetime
import os
import re
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Africa/Johannesburg")
LIMIT = datetime(2027, 3, 23, tzinfo=TZ)
GUIDE = ("Send VOLUNTEER WINDOW YYYY-MM-DD HH:MM YYYY-MM-DD HH:MM "
         "with the opening and closing times in SAST. Send VOLUNTEER CLOSE to stop signups.")
HOME = ("duty27:home", "Volunteer overview", "Return without changes")


def committee(sender):
    return bool(re.fullmatch(r"[0-9]{5,15}", sender or "")) and sender in {
        n.strip().removeprefix("+") for n in os.getenv("FESTIVAL_2027_COMMITTEE", "").split(",")
    }


def read(cur, *, edit=False, practice=False):
    table = "festival_test_window_2027" if practice else "festival_window_2027"
    lock = "FOR UPDATE" if edit else "FOR SHARE"
    cur.execute(f"SELECT opens, closes, revision, clock_timestamp() AS instant FROM {table} " + lock)
    row = cur.fetchone()
    start, end = row["opens"], row["closes"]
    if not start or row["instant"] >= end:
        return False, "Volunteer registration is closed.", row
    times = f"{start.astimezone(TZ):%d %b %Y %H:%M} to {end.astimezone(TZ):%d %b %Y %H:%M} SAST"
    active = start <= row["instant"]
    return active, ("Registration open " if active else "Registration scheduled ") + times, row


def manage(cur, key, text, practice=False):
    table = "festival_test_window_2027" if practice else "festival_window_2027"
    _, status, row = read(cur, edit=True, practice=practice)
    rev = row["revision"]
    if key.startswith("apply:"):
        match = re.fullmatch(r"apply:([0-9]+):(close|[0-9]{12}:[0-9]{12})", key)
        if not match or match[1] != str(rev):
            return "Schedule changed. Review the latest dates.", [HOME]
        value = match[2]
    elif text == "VOLUNTEER CLOSE":
        value = "close"
    elif re.fullmatch(r"VOLUNTEER WINDOW \d{4}-\d\d-\d\d \d\d:\d\d \d{4}-\d\d-\d\d \d\d:\d\d", text):
        digits = re.sub(r"\D", "", text)
        value = digits[:12] + ":" + digits[12:]
    else:
        return status + "\n" + GUIDE, [HOME]
    start = end = None
    change = "Close registration immediately and clear the schedule?"
    if value != "close":
        try:
            start, end = [datetime.strptime(d, "%Y%m%d%H%M").replace(tzinfo=TZ) for d in value.split(":")]
            if not start < end <= LIMIT or end <= row["instant"]:
                raise ValueError
        except ValueError:
            return "Use valid dates ending after now and by midnight after race day.\n" + GUIDE, [HOME]
        change = (f"Replace the schedule with {start:%d %b %Y %H:%M} to {end:%d %b %Y %H:%M} SAST?"
                  + (" Registration will open immediately." if start <= row["instant"] else ""))
    if key.startswith("apply:"):
        cur.execute(f"UPDATE {table} SET opens=%s, closes=%s, revision=revision+1", (start, end))
        return "Saved. " + read(cur,practice=practice)[1], [HOME]
    return status + "\n" + change, [(f"duty27:apply:{rev}:{value}", "Confirm schedule", "Update registration"), HOME]
