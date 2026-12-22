"""Short-lived, single-use previews of administrator batch operations."""
import hashlib
import secrets
import time

from app.db import get_cursor
from app.services import admin_workflow_service as service
from app.services.tt_status_service import latest_tt_date
from app.whatsapp import send_admin_workflow_buttons

KINDS = {"ADMIN_JOBS_RETRY": "retry", "ADMIN_RECOVER_TONIGHT": "recover"}


def snapshot(sender, kind):
    service.require_admin(sender)
    if kind == "retry":
        with get_cursor(commit=False) as cur:
            cur.execute("""SELECT id, updated_at, count(*) OVER () AS total FROM job_queue
                           WHERE status='FAILED' ORDER BY updated_at, id LIMIT 10""")
            rows = cur.fetchall()
        total = rows[0]["total"] if rows else 0
        return [(r["id"], r["updated_at"]) for r in rows], total
    day = latest_tt_date()
    targets = []
    page = 1
    while True:
        rows, more = service.pending_members(sender, day, page)
        targets.extend((r["id"], r["submission_id"]) for r in rows
                       if not r["prompt_status"] and service.prompt_eligibility(r, day)[0])
        if not more:
            return targets, day
        page += 1


def consume(member_id, state):
    with get_cursor() as cur:
        cur.execute("""UPDATE members SET profile_state=NULL WHERE id=%s AND profile_state=%s
                       RETURNING id""", (member_id, state))
        return bool(cur.fetchone())


def retry(targets):
    # Lock the exact reviewed versions. Never substitute a newer failure.
    with get_cursor() as cur:
        cur.execute("""SELECT id, updated_at FROM job_queue WHERE status='FAILED'
                       ORDER BY updated_at, id LIMIT 10 FOR UPDATE""")
        if [(r["id"], r["updated_at"]) for r in cur.fetchall()] != targets:
            return 0
        cur.execute("""UPDATE job_queue SET status='PENDING', attempts=0, run_after=now(),
                       locked_at=NULL, last_error=NULL, updated_at=now() WHERE id=ANY(%s)""",
                    ([key for key, _ in targets],))
        return cur.rowcount


def handle_bulk(actions, sender, member, text, button, menu_action):
    state = (member or {}).get("profile_state") or ""
    key = (button or {}).get("id", "")
    command = (text or "").lower()
    if not key and command.startswith("confirm "):
        key = "bulk_yes:" + command[8:]
    if command == "cancel" and state.startswith("ADMIN_BULK|"):
        key = "bulk_no:" + state.split("|")[2]
    kind = KINDS.get(menu_action)
    if not kind and not key.startswith(("bulk_yes:", "bulk_no:")):
        return None

    def reply(status, message):
        actions.send_text(sender, message + "\nSYSTEM · ADMIN")
        return {"status": status}

    if not member or not member.get("popia_acknowledged") or (state and not state.startswith("ADMIN_")):
        return reply("bulk_unavailable", "Complete your current member task and profile first.")
    if kind:
        actions.clear_admin_edit_state_if_needed(member)
        targets, scope = snapshot(sender, kind)
        if not targets:
            return reply("bulk_empty", "No failed jobs." if kind == "retry" else
                         f"No eligible TT reminders for {scope}.")
        nonce = secrets.token_hex(5)
        digest = hashlib.sha256(repr((targets, scope)).encode()).hexdigest()
        actions.set_profile_state(member["id"], f"ADMIN_BULK|{kind}|{nonce}|{int(time.time())+300}|{digest}")
        body = (f"Retry the oldest {len(targets)} of {scope} failed jobs? This can resend messages."
                if kind == "retry" else
                f"Queue one TT reminder for each of {len(targets)} eligible members on {scope}? "
                "Only verified unfinished entries with an open messaging window qualify.")
        body += "\nConfirm within 5 minutes or cancel."
        if not send_admin_workflow_buttons(sender, body, [
                ("bulk_yes:" + nonce, "Confirm " + kind), ("bulk_no:" + nonce, "Cancel")]):
            actions.send_text(sender, body + f"\nReply CONFIRM {nonce} or CANCEL.")
        return {"status": "bulk_preview", "count": len(targets)}

    parts = state.split("|")
    if (len(parts) != 5 or parts[0] != "ADMIN_BULK" or parts[2] != key.split(":", 1)[1]
            or not consume(member["id"], state)):
        return reply("bulk_stale", "This confirmation is no longer active.")
    _, kind, _, expires, digest = parts
    if key.startswith("bulk_no:"):
        return reply("bulk_cancelled", "Cancelled. No jobs queued.")
    if time.time() >= int(expires):
        return reply("bulk_stale", "Preview expired. Start again.")
    targets, scope = snapshot(sender, kind)
    if hashlib.sha256(repr((targets, scope)).encode()).hexdigest() != digest:
        return reply("bulk_stale", "Eligibility changed. Review a new preview.")
    if kind == "retry":
        count = retry(targets)
    else:
        count = sum(service.queue_member_prompt(sender, mid, scope)[0] for mid, _ in targets)
    return reply("bulk_complete", f"Queued {count} of {len(targets)} reviewed items. Check JOBS STATUS.")
