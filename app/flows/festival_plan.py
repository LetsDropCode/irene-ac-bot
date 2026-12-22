"""Race-day shift setup and assignment constraints. The plan row serializes writes."""
import re
import secrets
from psycopg2.extras import Json

from app.flows import festival_responses as replies
from app.flows.festival_volunteers import SLOTS, ROLES

BACK = ("duty27:plan:0", "Duty setup", "See shifts and staffing")
HOME = ("duty27:home", "Volunteer overview", "Return to roster")
STALE = ("The plan changed or the preview expired. Reopen duty setup.", [BACK])


def load(cur, practice, lock=False):
    sql = "SELECT shifts, revision FROM festival_plan_2027 WHERE practice=%s"
    cur.execute(sql + (" FOR UPDATE" if lock else ""), (practice,))
    return cur.fetchone()


def counts(cur, practice):
    table = "festival_practice_2027" if practice else "festival_volunteers_2027"
    cur.execute(f"""SELECT d.value AS id, count(*) AS used FROM {table} v
                    CROSS JOIN LATERAL jsonb_each_text(v.duties) d
                    WHERE v.confirmed IS NOT NULL GROUP BY d.value""")
    return {r["id"]: r["used"] for r in cur.fetchall()}


def describe(s):
    return (f"{s['name']} · {s['role']}\nReport {s['report']} · {s['start']}–{s['end']} SAST"
            f"\nMeet: {s['point']}\nCoordinator: {s['lead']}\n{s['task']}")


def display(duties, shifts, full=False):
    return {slot: (describe(shifts[r]) if full else shifts[r]["name"]) if r in shifts else r
            for slot, r in duties.items()}


def parse(raw,cur,practice):
    fields = [x.strip() for x in raw.split("|")]
    if len(fields) != 5:
        raise ValueError
    args, name, point, lead, task = fields
    target, slot, role, report, start, end, needed = args.split()
    if not re.fullmatch(r"NEW|[1-9][0-9]{0,6}", target.upper()):
        raise ValueError
    if not re.fullmatch("[1-3]", slot) or not re.fullmatch("[1-7]", role):
        raise ValueError
    if not all(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t) for t in (report, start, end)):
        raise ValueError
    if not report <= start < end or not re.fullmatch("[1-9][0-9]{0,2}", needed):
        raise ValueError
    if not all(0 < len(v) <= n and v.isprintable() for v, n in [(name,24),(point,70),(task,90)]):
        raise ValueError
    lead = lead.removeprefix("+")
    if lead.startswith("0"):
        lead = "27" + lead[1:]
    if not replies.valid_lead(cur,practice,lead):
        raise ValueError
    return target.upper(), dict(slot=SLOTS[int(slot)-1], role=ROLES[int(role)-1], report=report,
        start=start, end=end, needed=int(needed), name=name, point=point, lead=lead, task=task, enabled=True)


def command(practice):
    return "VOLUNTEER TEST SHIFT" if practice else "VOLUNTEER SHIFT"


def guide(practice, sender):
    return (f"Send this format (22 March, SAST)\n{command(practice)} NEW 2 3 05:00 05:30 09:00 4"
            f" | East marshals | Gate B | {sender} | Direct runners\n"
            "After NEW enter period, role, report, start, end and people needed. Then add name, meeting point, "
            "coordinator phone and duties separated by |. Replace NEW with the shift number to edit.\n"
            "Periods: 1 Before · 2 During · 3 After\n" +
            " · ".join(f"{i} {r}" for i, r in enumerate(ROLES, 1)) +
            "\nOnce configured, only enabled shifts can be assigned in that period.")


def manage(cur, practice, sender, key, raw):
    plan = load(cur, practice, True)
    shifts, rev = plan["shifts"], plan["revision"]
    used = counts(cur, practice)
    if key == "planhelp":
        return guide(practice, sender), [BACK]
    if match := re.fullmatch(r"plan:([0-9]{1,6})", key):
        offset = int(match[1])
        items = sorted(shifts.items(), key=lambda pair: (pair[1]["start"], pair[0]))
        rows = [("duty27:planhelp", "Create or edit", "See format and example")]
        for sid, s in items[offset:offset+6]:
            state = f"{used.get(sid,0)}/{s['needed']}" if s["enabled"] else "Disabled"
            rows.append(("duty27:info:"+sid, s["name"], f"{sid} · {s['start']}–{s['end']} · {state}"))
        if offset:
            rows.append((f"duty27:plan:{offset-6}", "Previous", "Earlier shifts"))
        if len(items) > offset+6:
            rows.append((f"duty27:plan:{offset+6}", "Next", "Later shifts"))
        return "Duty setup · 22 March 2027 · SAST\nEach shift shows assigned / required.", rows + [HOME]
    if key.startswith("commitplan:"):
        cur.execute("""DELETE FROM festival_plan_preview_2027 WHERE practice=%s AND editor=%s
                       AND token=%s AND expires>now() AND revision=%s RETURNING shift_id,settings""",
                    (practice,sender,key.split(":")[1],rev))
        draft = cur.fetchone()
        if not draft:
            return STALE
        sid, s = draft["shift_id"], draft["settings"]
    elif key.startswith(("info:", "toggle:")):
        sid = key.split(":")[1]
        if sid not in shifts:
            return STALE
        s = shifts[sid].copy()
        if key.startswith("info:"):
            action = "Disable" if s["enabled"] else "Enable"
            edit = (f"{command(practice)} {sid[1:]} {SLOTS.index(s['slot'])+1} {ROLES.index(s['role'])+1} "
                    f"{s['report']} {s['start']} {s['end']} {s['needed']} | {s['name']} | {s['point']} | {s['lead']} | {s['task']}")
            return (f"{sid} · {s['slot']} · {used.get(sid,0)}/{s['needed']}\n{describe(s)}\nCopy and edit:\n{edit}",
                    [("duty27:toggle:"+sid, action, "Preview change"), BACK])
        s["enabled"] = not s["enabled"]
    elif raw:
        try:
            target, s = parse(raw[len(command(practice)):].strip(),cur,practice)
        except ValueError:
            return "Check times, headcount, fields and coordinator number.\n"+guide(practice,sender), [BACK]
        sid = "@"+(str(len(shifts)+1) if target == "NEW" else target)
        if target != "NEW":
            if sid not in shifts:
                return STALE
            s["enabled"] = shifts[sid]["enabled"]
    else:
        return STALE
    old = shifts.get(sid, {})
    if used.get(sid,0) and (not s["enabled"] or any(old.get(k) != s[k] for k in ("slot","report","start","end"))):
        return "Reassign volunteers before disabling or changing shift times.", [BACK]
    if used.get(sid,0) > s["needed"]:
        return "Required headcount cannot be below current assignments.", [BACK]
    if not replies.valid_lead(cur,practice,s["lead"]) and s["enabled"]:
        return "Choose a current coordinator.", [BACK]
    if any(k != sid and v["name"].casefold()==s["name"].casefold() and v["start"]==s["start"]
           for k,v in shifts.items()):
        return "Use a distinct shift name or start time.", [BACK]
    state = "Enabled" if s["enabled"] else "Disabled"
    body = f"{sid} · {state} · {s['slot']} · {used.get(sid,0)}/{s['needed']} assigned\n{describe(s)}"
    if key.startswith("commitplan:"):
        shifts[sid] = s
        cur.execute("UPDATE festival_plan_2027 SET shifts=%s,revision=revision+1 WHERE practice=%s",
                    (Json(shifts),practice))
        if old and any(old[k]!=s[k] for k in ("role","name","point","lead","task")):
            table = "festival_practice_2027" if practice else "festival_volunteers_2027"
            cur.execute(f"SELECT member_id,duties FROM {table} WHERE duties->>%s=%s ORDER BY member_id FOR UPDATE",
                        (s["slot"],sid))
            for person in cur.fetchall():
                replies.sync(cur,practice,person["member_id"],person["duties"],shifts,refresh=sid)
        return "Saved. "+body, [BACK, HOME]
    token = secrets.token_hex(10)
    cur.execute("""INSERT INTO festival_plan_preview_2027 VALUES (%s,%s,%s,now()+interval '15 minutes',%s,%s,%s)
                   ON CONFLICT(practice,editor) DO UPDATE SET token=excluded.token,expires=excluded.expires,
                   revision=excluded.revision,shift_id=excluded.shift_id,settings=excluded.settings""",
                (practice,sender,token,rev,sid,Json(s)))
    return "Review before saving · 15 minutes\n"+body, [("duty27:commitplan:"+token,"Confirm shift","Save configuration"), BACK]


def conflict(s, duties, shifts):
    return any(other != s["slot"] and r in shifts and s["report"] < shifts[r]["end"]
               and shifts[r]["report"] < s["end"] for other,r in duties.items())
