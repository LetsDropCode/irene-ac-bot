"""Expire transport records only. No TT, attendance or engagement jobs are purged."""
import logging

from app.db import get_cursor

logger = logging.getLogger(__name__)


def run_daily():
    # The day marker rolls back with the work. Concurrent runners cannot both win.
    with get_cursor() as cur:
        cur.execute("SET LOCAL lock_timeout = '500ms'")
        cur.execute("SET LOCAL statement_timeout = '3s'")
        cur.execute("""
            INSERT INTO message_housekeeping (last_run)
            VALUES ((CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Johannesburg')::date)
            ON CONFLICT (singleton) DO UPDATE SET last_run = EXCLUDED.last_run
            WHERE message_housekeeping.last_run < EXCLUDED.last_run
            RETURNING last_run
        """)
        if not cur.fetchone():
            return None
        counts = {}
        # Only per-inbound replies and unkeyed sends are disposable. Other keys
        # (e.g. leaderboard broadcasts) must remain unique after cleanup.
        cur.execute("""
            DELETE FROM job_queue
            WHERE job_type = 'whatsapp_send'
              AND (dedupe_key IS NULL OR dedupe_key LIKE 'outbound:%')
              AND ((status = 'DONE' AND updated_at < CURRENT_TIMESTAMP - INTERVAL '30 days')
                OR (status = 'FAILED' AND updated_at < CURRENT_TIMESTAMP - INTERVAL '60 days'))
        """)
        counts["expired_sends"] = cur.rowcount
        cur.execute("""
            UPDATE job_queue SET payload = '{}'::jsonb, last_error = NULL
            WHERE job_type = 'whatsapp_send'
              AND (payload <> '{}'::jsonb OR last_error IS NOT NULL)
              AND status = 'DONE' AND updated_at < CURRENT_TIMESTAMP - INTERVAL '7 days'
        """)
        counts["redacted_sends"] = cur.rowcount
        # Retain message IDs to reject replay, including an old result confirmation.
        cur.execute("""
            UPDATE inbound_whatsapp_messages SET sender = NULL, error = NULL
            WHERE status = 'PROCESSED' AND (sender IS NOT NULL OR error IS NOT NULL)
              AND processed_at < CURRENT_TIMESTAMP - INTERVAL '30 days'
        """)
        counts["unlinked_inbound"] = cur.rowcount
        cur.execute("""
            UPDATE members SET member_form_token = NULL, member_form_expires = NULL
            WHERE member_form_expires <= CURRENT_TIMESTAMP
        """)
        counts["expired_forms"] = cur.rowcount
    logger.info("Daily message housekeeping completed: %s", counts)
    return counts
