"""Focused PostgreSQL integration coverage; run only against a disposable DB."""

import json
import os
import unittest
from psycopg2.errors import NotNullViolation
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from unittest.mock import patch
from urllib.parse import urlparse

INTEGRATION_DATABASE_URL = os.getenv("INTEGRATION_DATABASE_URL")
# The integration suite always routes app.db to the explicitly supplied
# disposable database, even if the caller happens to have another DATABASE_URL.
if INTEGRATION_DATABASE_URL:
    os.environ["DATABASE_URL"] = INTEGRATION_DATABASE_URL
else:
    os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")

from app import db, config
from app.migrations import require_current_schema, upgrade_database
from app.migrations.versions import (
    v20261027_submission_mode_default,
    v20261027_submission_mode_nullable,
)
from app.flows.submission_dispatch import handle_submission_message
from app.flows.webhook_dispatch import route_message
from app.flows import admin_submission_flow
from app.flows.submission_state import resolve_pending_submission_state
from app import webhook
from app.services import (
    admin_submission_service,
    engagement_service,
    incomplete_reminder_service,
    job_queue_service,
    leaderboard_service,
    profile_service,
    monthly_attendance_report_service,
    privacy_service,
    submission_service,
)


def _is_safe_integration_url(url: str | None) -> bool:
    if not url:
        return False
    database_name = urlparse(url).path.rsplit("/", 1)[-1].lower()
    return "test" in database_name or "integration" in database_name


@contextmanager
def cursor():
    with db.get_cursor() as cur:
        yield cur


@unittest.skipUnless(
    _is_safe_integration_url(INTEGRATION_DATABASE_URL),
    "requires an INTEGRATION_DATABASE_URL with a test/integration database name",
)
class PostgreSQLIntegrationTests(unittest.TestCase):
    """Runs against PostgreSQL, never mocks database access."""

    def setUp(self):
        self._reset_public_schema()
        upgrade_database()

    def _reset_public_schema(self):
        conn = db.get_db()
        try:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute("DROP SCHEMA public CASCADE")
                cur.execute("CREATE SCHEMA public")
                cur.execute("GRANT ALL ON SCHEMA public TO CURRENT_USER")
        finally:
            conn.close()

    def _insert_member(self, phone: str, first_name="Integration", last_name="Member", **fields):
        columns = ["phone", "first_name", "last_name"] + list(fields)
        values = [phone, first_name, last_name] + list(fields.values())
        placeholders = ", ".join(["%s"] * len(columns))
        with cursor() as cur:
            cur.execute(
                f"INSERT INTO members ({', '.join(columns)}) VALUES ({placeholders}) RETURNING *",
                tuple(values),
            )
            return cur.fetchone()

    def _insert_submission(self, member_id: int, **overrides):
        row = {
            "activity": "TT",
            "distance_text": "4",
            "time_text": "27:41",
            "seconds": 1661,
            "event_date": date.today(),
            "status": "COMPLETE",
            "tt_code_verified": True,
            "confirmed": True,
            "mode": "RUN",
        }
        row.update(overrides)
        columns = ["member_id"] + list(row)
        values = [member_id] + list(row.values())
        with cursor() as cur:
            cur.execute(
                f"INSERT INTO submissions ({', '.join(columns)}) "
                f"VALUES ({', '.join(['%s'] * len(columns))}) RETURNING *",
                tuple(values),
            )
            return cur.fetchone()

    def test_whatsapp_identity_never_reassigns_or_creates_members(self):
        from app.whatsapp_identity import remember_identity

        a = self._insert_member("270001")
        b = self._insert_member("270002")
        remember_identity("270003", "ZA.unknown")
        remember_identity(a["phone"], "ZA.first")
        remember_identity(a["phone"], "ZA.second")
        remember_identity(b["phone"], "ZA.first")
        with cursor() as cur:
            cur.execute("SELECT * FROM whatsapp_member_identities")
            rows = cur.fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["member_id"], a["id"])
            self.assertEqual(rows[0]["business_user_id"], "ZA.first")
            cur.execute("SELECT * FROM members ORDER BY id")
            self.assertEqual(cur.fetchall(), [a, b])
            cur.execute("DELETE FROM members WHERE id=%s", (a["id"],))
            cur.execute("SELECT * FROM whatsapp_member_identities")
            self.assertFalse(cur.fetchall())

    def test_message_retention_preserves_members_results_achievements_and_retries(self):
        from app.services.message_housekeeping import run_daily
        from app.services.idempotency_service import register_inbound_message

        member = self._insert_member("270000111", milestones_opt_in=True, popia_acknowledged=True,
                                     profile_state="ONBOARDING_PARTICIPATION")
        result = self._insert_submission(member["id"])
        with cursor() as cur:
            cur.execute("INSERT INTO attendance(member_id,event,event_date) VALUES (%s,'TT',CURRENT_DATE) RETURNING *",
                        (member["id"],))
            attendance = cur.fetchone()
            cur.execute("""
                UPDATE members SET member_form_token='expired', member_form_expires=now()-interval '1 day';
                INSERT INTO inbound_whatsapp_messages(message_id,sender,status,processed_at)
                VALUES ('old','270000111','PROCESSED',now()-interval '31 days'),
                       ('new','270000111','PROCESSED',now()), ('active','270000111','RECEIVED',NULL);
                INSERT INTO job_queue(job_type,status,dedupe_key,payload,updated_at)
                SELECT kind, state, key, '{"test":true}'::jsonb, now()-age*interval '1 day'
                FROM (VALUES
                    ('whatsapp_send','DONE','outbound:old',31),
                    ('whatsapp_send','DONE','outbound:week',8),
                    ('whatsapp_send','DONE','outbound:new',6),
                    ('whatsapp_send','DONE','leaderboard:old',90),
                    ('whatsapp_send','PENDING','outbound:pending',100),
                    ('whatsapp_send','RUNNING','outbound:running',100),
                    ('whatsapp_send','FAILED','outbound:retry',59),
                    ('whatsapp_send','FAILED','outbound:expired',61),
                    ('attendance_milestone','DONE','milestone',365),
                    ('post_confirm_messages','PENDING','followup',365)
                ) AS jobs(kind,state,key,age)
            """)
        self.assertEqual(run_daily(), dict(expired_sends=2, redacted_sends=2, unlinked_inbound=1, expired_forms=1))
        self.assertIsNone(run_daily())
        self.assertFalse(register_inbound_message("old", member["phone"]))
        with cursor() as cur:
            for table, expected in (("members", member), ("submissions", result), ("attendance", attendance)):
                cur.execute(f"SELECT * FROM {table}")
                self.assertEqual(cur.fetchall(), [expected])
            cur.execute("SELECT dedupe_key, payload FROM job_queue")
            payloads = {r["dedupe_key"]:r["payload"] for r in cur.fetchall()}
            self.assertEqual({k for k,v in payloads.items() if not v}, {"outbound:week","leaderboard:old"})
            self.assertEqual({k for k,v in payloads.items() if v == {"test": True}},
                             {"outbound:new","outbound:pending","outbound:running","outbound:retry","milestone","followup"})
            cur.execute("SELECT message_id FROM inbound_whatsapp_messages WHERE sender IS NOT NULL")
            self.assertEqual({r["message_id"] for r in cur.fetchall()}, {"new", "active"})

    def test_clean_database_migration_creates_schema_constraints_indexes_and_events(self):
        with cursor() as cur:
            cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            tables = {row["tablename"] for row in cur.fetchall()}
            cur.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'members'
            """)
            member_columns = {row["column_name"] for row in cur.fetchall()}
            cur.execute("SELECT indexdef FROM pg_indexes WHERE tablename = 'submissions'")
            indexes = "\n".join(row["indexdef"] for row in cur.fetchall())
            cur.execute("SELECT indexdef FROM pg_indexes WHERE tablename = 'job_queue'")
            job_indexes = "\n".join(row["indexdef"] for row in cur.fetchall())
            cur.execute("SELECT event FROM event_config ORDER BY event")
            events = [row["event"] for row in cur.fetchall()]

        self.assertTrue({"members", "submissions", "job_queue", "schema_migrations"} <= tables)
        self.assertTrue({
            "profile_state", "leaderboard_visibility_set", "leaderboard_opt_out",
            "reminders_opt_in", "milestones_opt_in",
        } <= member_columns)
        self.assertIn("idx_submissions_one_pending_per_member_event_date", indexes)
        self.assertIn("idx_job_queue_dedupe_key", job_indexes)
        self.assertIn("WHERE (status = 'PENDING'::text)", indexes)
        self.assertEqual(events, ["SUNSOCIAL", "TT", "WEDLSD"])

    def test_opted_in_reminder_targets_only_unfinished_verified_result(self):
        member = self._insert_member(
            "27999999999", popia_acknowledged=True, reminders_opt_in=True,
        )
        pending = self._insert_submission(
            member["id"], event_date=date(2026, 10, 6), status="PENDING",
            confirmed=False,
        )
        rows = incomplete_reminder_service.get_incomplete_submissions(date(2026, 10, 6))
        self.assertEqual([row["submission_id"] for row in rows], [pending["id"]])
        with cursor() as cur:
            cur.execute("UPDATE submissions SET status = 'COMPLETE' WHERE id = %s", (pending["id"],))
        self.assertEqual(incomplete_reminder_service.get_incomplete_submissions(date(2026, 10, 6)), [])

    def test_attendance_streak_reads_weekly_tt_dates(self):
        member = self._insert_member("27999999999", popia_acknowledged=True)
        with cursor() as cur:
            for event_date in (date(2026, 9, 22), date(2026, 9, 29), date(2026, 10, 6)):
                cur.execute(
                    "INSERT INTO attendance (member_id, event, event_date) VALUES (%s, 'TT', %s)",
                    (member["id"], event_date),
                )
        stats = engagement_service.get_attendance_stats(member["id"], today=date(2026, 10, 6))
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["current_streak"], 3)

    def test_confirmed_erasure_removes_member_and_related_active_data(self):
        target = self._insert_member("27999999999", popia_acknowledged=True)
        other = self._insert_member("27888888888", popia_acknowledged=True)
        own_result = self._insert_submission(target["id"])
        other_result = self._insert_submission(other["id"])
        with cursor() as cur:
            cur.execute(
                "INSERT INTO attendance (member_id, event, event_date) VALUES (%s, 'TT', %s)",
                (target["id"], date.today()),
            )
            cur.execute(
                "INSERT INTO member_self_corrections (member_id, submission_id, mode) VALUES (%s, %s, 'RUN')",
                (target["id"], own_result["id"]),
            )
            cur.execute(
                "INSERT INTO admin_corrections (member_id, submission_id, admin_member_id) VALUES (%s, %s, %s)",
                (target["id"], own_result["id"], target["id"]),
            )
            cur.execute(
                "INSERT INTO admin_corrections (member_id, submission_id, admin_member_id) VALUES (%s, %s, %s)",
                (other["id"], other_result["id"], target["id"]),
            )
            cur.execute(
                "INSERT INTO inbound_whatsapp_messages (message_id, sender) VALUES ('erase-test', %s)",
                (target["phone"],),
            )
            cur.execute(
                "INSERT INTO job_queue (job_type, payload) VALUES ('whatsapp_send', %s::jsonb)",
                ('{"payload": {"to": "27999999999", "type": "text"}}',),
            )

        self.assertTrue(privacy_service.withdraw_consent_and_request_erasure(target["phone"]))
        self.assertTrue(privacy_service.erase_member_after_confirmation(target["phone"]))
        with cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM members WHERE id = %s", (target["id"],))
            self.assertEqual(cur.fetchone()["n"], 0)
            cur.execute("SELECT COUNT(*) AS n FROM submissions WHERE member_id = %s", (target["id"],))
            self.assertEqual(cur.fetchone()["n"], 0)
            cur.execute("SELECT COUNT(*) AS n FROM job_queue")
            self.assertEqual(cur.fetchone()["n"], 0)
            cur.execute("SELECT COUNT(*) AS n FROM inbound_whatsapp_messages WHERE sender = %s", (target["phone"],))
            self.assertEqual(cur.fetchone()["n"], 0)
            cur.execute("SELECT sender FROM inbound_whatsapp_messages WHERE message_id = 'erase-test'")
            self.assertIsNone(cur.fetchone()["sender"])
            cur.execute("SELECT admin_member_id FROM admin_corrections WHERE member_id = %s", (other["id"],))
            self.assertIsNone(cur.fetchone()["admin_member_id"])
            cur.execute("SELECT COUNT(*) AS n FROM members WHERE id = %s", (other["id"],))
            self.assertEqual(cur.fetchone()["n"], 1)

    def test_populated_legacy_migration_preserves_data_and_does_not_reclassify_onboarding(self):
        self._reset_public_schema()
        conn = db.get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE members (
                        id SERIAL PRIMARY KEY, phone TEXT UNIQUE NOT NULL,
                        first_name TEXT NOT NULL, last_name TEXT NOT NULL,
                        profile_state TEXT, leaderboard_opt_out BOOLEAN DEFAULT FALSE,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    CREATE TABLE submissions (
                        id SERIAL PRIMARY KEY, member_id INTEGER NOT NULL REFERENCES members(id),
                        activity TEXT NOT NULL, distance_text TEXT, time_text TEXT NOT NULL,
                        seconds INTEGER NOT NULL, status TEXT DEFAULT 'PENDING',
                        tt_code_verified BOOLEAN DEFAULT FALSE, confirmed BOOLEAN DEFAULT FALSE,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("INSERT INTO members (phone, first_name, last_name) VALUES ('27001', 'Legacy', 'Public')")
                cur.execute("INSERT INTO members (phone, first_name, last_name, leaderboard_opt_out) VALUES ('27002', 'Legacy', 'Private', TRUE)")
                cur.execute("""
                    INSERT INTO members (phone, first_name, last_name, profile_state)
                    VALUES ('27003', 'New', 'Interrupted', 'ONBOARDING_LEADERBOARD')
                """)
                cur.execute("INSERT INTO submissions (member_id, activity, distance_text, time_text, seconds, status, tt_code_verified, confirmed) VALUES (1, 'TT', '8', '43:21', 2601, 'COMPLETE', TRUE, TRUE)")
                cur.execute("INSERT INTO submissions (member_id, activity, distance_text, time_text, seconds, status, tt_code_verified, confirmed) VALUES (2, 'TT', NULL, '45 min walk', 0, 'COMPLETE', TRUE, TRUE)")
                cur.execute("INSERT INTO submissions (member_id, activity, distance_text, time_text, seconds) VALUES (1, 'TT', NULL, '', 0)")
                cur.execute("INSERT INTO submissions (member_id, activity, distance_text, time_text, seconds) VALUES (1, 'TT', '4', '28:00', 1680)")
            conn.commit()
        finally:
            conn.close()

        upgrade_database()

        with cursor() as cur:
            cur.execute("SELECT phone, participation_type, leaderboard_opt_out, leaderboard_visibility_set FROM members ORDER BY phone")
            members = {row["phone"]: row for row in cur.fetchall()}
            cur.execute("SELECT distance_text, time_text, mode, event_date, status FROM submissions ORDER BY id")
            submissions = cur.fetchall()

        self.assertTrue(members["27001"]["leaderboard_visibility_set"])
        self.assertFalse(members["27001"]["leaderboard_opt_out"])
        self.assertTrue(members["27002"]["leaderboard_visibility_set"])
        self.assertTrue(members["27002"]["leaderboard_opt_out"])
        self.assertFalse(members["27003"]["leaderboard_visibility_set"])
        self.assertIsNone(members["27003"]["participation_type"])
        self.assertEqual(submissions[0]["mode"], "RUN")
        self.assertEqual(submissions[1]["mode"], "WORKOUT")
        self.assertTrue(all(row["event_date"] for row in submissions))
        self.assertEqual(sum(row["status"] == "PENDING" for row in submissions), 1)

    def test_pending_submission_uniqueness_holds_under_concurrent_creation(self):
        member = self._insert_member("27101")
        with ThreadPoolExecutor(max_workers=2) as pool:
            rows = list(pool.map(lambda _unused: submission_service.get_or_create_submission(member["id"]), range(2)))

        self.assertEqual({row["id"] for row in rows}, {rows[0]["id"]})
        with cursor() as cur:
            cur.execute("SELECT COUNT(*) AS count FROM submissions WHERE member_id = %s AND status = 'PENDING'", (member["id"],))
            self.assertEqual(cur.fetchone()["count"], 1)

    def test_legacy_run_default_does_not_block_walker_or_both_free_text(self):
        with cursor() as cur:
            cur.execute("ALTER TABLE submissions ALTER COLUMN mode SET DEFAULT 'RUN'")

        for index, (participation, expected) in enumerate((
            ("WALKER", "awaiting_workout"),
            ("BOTH", "awaiting_both_choice"),
            ("RUNNER", "awaiting_distance"),
        )):
            with self.subTest(participation=participation):
                member = self._insert_member(f"27800{index}", participation_type=participation)
                row = submission_service.get_or_create_submission(member["id"])
                self.assertIsNone(row["mode"])
                self.assertEqual(resolve_pending_submission_state(member, row), expected)
                if participation == "RUNNER":
                    continue

                with cursor() as cur:
                    cur.execute("UPDATE submissions SET tt_code_verified = TRUE WHERE id = %s", (row["id"],))
                note = "Pyramid walk, 5.54km, 41:35"
                with patch.object(webhook, "ensure_tt_open", return_value=(True, None)), patch.object(
                    webhook, "send_workout_confirm_buttons"
                ) as review, patch.object(webhook, "send_text"), patch.object(
                    webhook, "send_distance_buttons"
                ) as distances:
                    if participation == "BOTH":
                        result = handle_submission_message(
                            webhook, member["phone"], None, None,
                            {"id": "submit_workout"}, None, member,
                        )
                        self.assertEqual(result, {"status": "both_workout"})
                    result = handle_submission_message(webhook, member["phone"], note.upper(), note, None, None, member)
                    prefix = "both" if participation == "BOTH" else "walker"
                    self.assertEqual(result, {"status": f"{prefix}_workout_confirm"})
                    review.assert_called_once_with(member["phone"], note)
                    distances.assert_not_called()
                    result = handle_submission_message(webhook, member["phone"], None, None, {"id": "confirm"}, None, member)
                    self.assertEqual(result, {"status": "workout_confirmed"})
                saved = submission_service.get_completed_submission_for_current_event(member["id"])
                self.assertEqual(saved["time_text"], note)
                self.assertEqual(saved["mode"], "WORKOUT")
                self.assertIsNone(saved["distance_text"])

    def test_mode_default_migration_preserves_existing_results_and_choices(self):
        member = self._insert_member("278010", participation_type="WALKER")
        existing = self._insert_submission(member["id"], status="PENDING", time_text="", seconds=0)
        with cursor() as cur:
            cur.execute("ALTER TABLE submissions ALTER COLUMN mode SET DEFAULT 'RUN'")
            cur.execute("DELETE FROM schema_migrations WHERE name = %s", (v20261027_submission_mode_default.VERSION,))
        self.assertEqual(upgrade_database(), [v20261027_submission_mode_default.VERSION])
        self.assertEqual(upgrade_database(), [])
        with cursor() as cur:
            cur.execute("SELECT column_default FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'submissions' AND column_name = 'mode'")
            self.assertIsNone(cur.fetchone()["column_default"])
            cur.execute("SELECT * FROM submissions WHERE id = %s", (existing["id"],))
            self.assertEqual(cur.fetchone(), existing)

    def test_mode_default_migration_recovers_only_empty_pending_walker_checkins(self):
        cases = (
            ("WALKER", "PENDING", None, "", 0, "WORKOUT"),
            ("WALKER", "PENDING", "", "", 0, "WORKOUT"),
            ("WALKER", "PENDING", "4", "", 0, "RUN"),
            ("WALKER", "PENDING", None, "Saved note", 0, "RUN"),
            ("WALKER", "COMPLETE", None, "", 0, "RUN"),
            ("WALKER", "PENDING", None, "", 1800, "RUN"),
            ("BOTH", "PENDING", None, "", 0, "RUN"),
            ("RUNNER", "PENDING", None, "", 0, "RUN"),
        )
        originals = []
        for index, (participation, status, distance, note, seconds, expected_mode) in enumerate(cases):
            member = self._insert_member(f"27802{index}", participation_type=participation)
            row = self._insert_submission(
                member["id"], status=status, distance_text=distance, time_text=note, seconds=seconds,
            )
            originals.append((row, expected_mode))
        with cursor() as cur:
            v20261027_submission_mode_default.upgrade(cur)
            for original, expected_mode in originals:
                cur.execute("SELECT * FROM submissions WHERE id = %s", (original["id"],))
                self.assertEqual(cur.fetchone(), {**original, "mode": expected_mode,
                    "revision": original["revision"] + int(original["mode"] != expected_mode)})

    def test_legacy_not_null_mode_migration_restores_both_checkin_entry_paths(self):
        existing_member = self._insert_member("278030")
        existing = self._insert_submission(existing_member["id"])
        returning = self._insert_member("278031", participation_type="RUNNER")
        with cursor() as cur:
            cur.execute("ALTER TABLE submissions ALTER COLUMN mode SET NOT NULL")
            cur.execute("DELETE FROM schema_migrations WHERE name = %s", (v20261027_submission_mode_nullable.VERSION,))
            cur.execute("""
                INSERT INTO event_codes (event, code, event_date)
                VALUES ('TT', '5444', (CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Johannesburg')::date)
            """)

        # Reproduce the production failure: validation succeeds, but creating
        # the check-in fails before any welcome or activity prompt is sent.
        with self.assertRaises(NotNullViolation):
            submission_service.get_or_create_submission(returning["id"])

        self.assertEqual(upgrade_database(), [v20261027_submission_mode_nullable.VERSION])
        self.assertEqual(upgrade_database(), [])
        with cursor() as cur:
            cur.execute("SELECT * FROM submissions WHERE id = %s", (existing["id"],))
            self.assertEqual(cur.fetchone(), existing)

        for via_menu in (False, True):
            for index, (participation, expected_status, expected_prompt) in enumerate((
                ("RUNNER", "distance", "send_distance_buttons"),
                ("WALKER", "walk", "send_text"),
                ("BOTH", "both_choice", "send_both_submission_buttons"),
            )):
                with self.subTest(via_menu=via_menu, participation=participation):
                    member = self._insert_member(
                        f"27804{int(via_menu)}{index}", participation_type=participation,
                    )
                    with patch.object(webhook, "ensure_tt_open", return_value=(True, None)), patch.object(
                        webhook, "send_text"
                    ) as text_reply, patch.object(webhook, "send_distance_buttons") as distances, patch.object(
                        webhook, "send_both_submission_buttons"
                    ) as choices:
                        if via_menu:
                            result = handle_submission_message(webhook, member["phone"], None, None, None, "SUBMIT", member)
                            self.assertEqual(result, {"status": "await_code"})
                            text_reply.assert_called_once()
                            self.assertIsNone(submission_service.get_active_submission(member["id"]))
                            text_reply.reset_mock()

                        result = handle_submission_message(webhook, member["phone"], "5444", "5444", None, None, member)
                        self.assertEqual(result, {"status": f"code_ok_{expected_status}"})
                        prompt = {"send_text": text_reply, "send_distance_buttons": distances,
                                  "send_both_submission_buttons": choices}[expected_prompt]
                        prompt.assert_called_once()
                        self.assertIn("You’re checked in", prompt.call_args.args[1])
                        if expected_prompt == "send_text":
                            self.assertIn("Workout selected", text_reply.call_args_list[-1].args[1])
                            distances.assert_not_called()
                            choices.assert_not_called()
                        elif expected_prompt == "send_distance_buttons":
                            text_reply.assert_not_called()
                            choices.assert_not_called()
                        else:
                            text_reply.assert_not_called()
                            distances.assert_not_called()

                    saved = submission_service.get_active_submission(member["id"])
                    self.assertTrue(saved["tt_code_verified"])
                    self.assertIsNone(saved["mode"])
                    with cursor() as cur:
                        cur.execute("SELECT COUNT(*) AS count FROM attendance WHERE member_id = %s", (member["id"],))
                        self.assertEqual(cur.fetchone()["count"], 1)

    def test_queue_claim_uses_postgresql_skip_locked_across_two_workers(self):
        job_id = job_queue_service.enqueue_job("integration", {"kind": "claim"})
        claimed_by_a = job_queue_service._claim_next_job()
        claimed_by_b = job_queue_service._claim_next_job()

        self.assertEqual(claimed_by_a["id"], job_id)
        self.assertIsNone(claimed_by_b)

    def test_immediate_replies_bypass_backlog_and_coaching_without_five_job_limit(self):
        backlog = [job_queue_service.enqueue_whatsapp_text("2770", "Broadcast") for _ in range(8)]
        coaching = job_queue_service.enqueue_job(job_queue_service.JOB_POST_CONFIRM_MESSAGES, {})
        replies = [job_queue_service.enqueue_whatsapp_text("2771", f"Reply {i}") for i in range(7)]
        with patch("app.whatsapp._send_direct", return_value=True) as send:
            self.assertEqual(job_queue_service.run_reply_jobs(replies), 7)
            self.assertEqual(job_queue_service.run_reply_jobs(replies), 0)

        self.assertEqual([call.args[0]["text"]["body"] for call in send.call_args_list],
                         [f"Reply {i}" for i in range(7)])
        with cursor() as cur:
            cur.execute("SELECT id, status FROM job_queue")
            statuses = {row["id"]: row["status"] for row in cur.fetchall()}
        self.assertTrue(all(statuses[job_id] == "PENDING" for job_id in backlog + [coaching]))
        self.assertTrue(all(statuses[job_id] == "DONE" for job_id in replies))

    def test_tt_schedule_integer_and_legacy_boolean_layouts(self):
        from datetime import datetime
        from app.services import submission_gate as gate

        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                with cursor() as cur:
                    if legacy:
                        cur.execute("ALTER TABLE event_config ALTER COLUMN active DROP DEFAULT")
                        cur.execute("ALTER TABLE event_config ALTER COLUMN active TYPE boolean USING active = 1")
                        cur.execute("UPDATE event_config SET day_of_week = (day_of_week + 1) % 7")
                        cur.execute("ALTER TABLE event_config ADD COLUMN submissions_open boolean DEFAULT false")
                    cur.execute("UPDATE event_config SET open_time='17:15', close_time='21:45' WHERE event='TT'")
                    cur.execute("""
                        INSERT INTO event_config(event, day_of_week, open_time, close_time, active)
                        VALUES ('TT', 4, '10:00', '11:00', %s)
                    """, (False if legacy else 0,))
                self.assertEqual(gate._get_event_config("TT")["day_of_week"], 1)
                self.assertEqual(gate._get_event_config("SUNSOCIAL")["day_of_week"], 6)
                self.assertEqual(gate._get_event_config("WEDLSD")["day_of_week"], 2)
                for h, m, allowed in [(17, 14, False), (17, 15, True), (21, 45, True), (21, 46, False)]:
                    self.assertEqual(gate.ensure_tt_open(datetime(2026, 6, 16, h, m))[0], allowed)
                wed = datetime(2026, 6, 17, 12)
                self.assertFalse(gate.ensure_tt_open(wed)[0])
                self.assertEqual(gate.self_correctable_event_date(wed), date(2026, 6, 16))
                self.assertTrue(gate.ensure_tt_open(wed, submission_event_date=date(2026, 6, 16))[0])

    def test_concurrent_webhooks_serialize_only_the_same_phone(self):
        from threading import Event
        from fastapi import BackgroundTasks

        entered, release, waiting = Event(), Event(), Event()
        sequence = []

        def route(sender, text, button, tasks):
            sequence.append(text)
            if text == "submit":
                entered.set()
                self.assertTrue(release.wait(5))
            return {"status": "ok"}

        def request(phone, text):
            msg = {"id": "wamid." + text, "timestamp": "12345", "from": phone,
                   "type": "text", "text": {"body": text}}
            value = {"metadata": {"phone_number_id": "123"}, "messages": [msg]}
            if text == "menu":
                waiting.set()
            return webhook.process_webhook_payload({"entry": [{"changes": [{"value": value}]}]},
                                                   BackgroundTasks(), verified=True)

        with patch.object(webhook, "PHONE_NUMBER_ID", "123"), patch.object(
                webhook, "_process_webhook_message", side_effect=route), ThreadPoolExecutor(3) as pool:
            first = pool.submit(request, "270001", "submit")
            self.assertTrue(entered.wait(3))
            second = pool.submit(request, "270001", "menu")
            try:
                self.assertTrue(waiting.wait(2))
                pool.submit(request, "270002", "help").result(3)
                self.assertFalse(second.done())
            finally:
                release.set()
            first.result(3)
            second.result(3)
        self.assertEqual(sequence, ["submit", "help", "menu"])

    def test_direct_reply_order_across_workers_and_recipients(self):
        q = job_queue_service
        first, second, other = [
            q.enqueue_whatsapp_text(phone, key, "outbound:" + key)
            for phone, key in [("270001", "one"), ("270001", "two"), ("270002", "other")]
        ]
        self.assertIsNone(q._claim_next_job([second]))
        claimed = q._claim_next_job([first])
        self.assertIsNone(q._claim_next_job([second]))
        self.assertEqual(q._claim_next_job()["id"], other)
        with patch("app.whatsapp._send_direct", return_value=True):
            q._run_job(claimed)
        self.assertEqual(q._claim_next_job([second])["id"], second)

    def test_reversed_navigation_ignores_only_superseded_prompt(self):
        q = job_queue_service
        def insert(kind, at, phone="270001"):
            return q.enqueue_whatsapp_send({"to": phone, "type": "text", "text": {"body": kind}},
                dedupe_key=f"outbound:{phone}:{kind}:{at}", navigation={"kind": kind, "at": at})
        insert("menu", 500)
        insert("submit", 499)
        insert("submit", 501)
        insert("submit", 499, "270002")
        insert("submit", 502)
        insert("menu", 502)
        with patch("app.whatsapp._send_direct", return_value=True) as send:
            q.run_due_jobs(10)
        self.assertEqual([c.args[0]["text"]["body"] for c in send.call_args_list],
                         ["menu", "submit", "menu"])

    def test_immediate_reply_claim_respects_locks_type_retry_time_and_attempts(self):
        running = job_queue_service.enqueue_whatsapp_text("2771", "Already claimed")
        self.assertEqual(job_queue_service._claim_next_job()["id"], running)
        delayed = job_queue_service.enqueue_whatsapp_text("2771", "Retry later")
        exhausted = job_queue_service.enqueue_whatsapp_text("2771", "Exhausted")
        coaching = job_queue_service.enqueue_job(job_queue_service.JOB_POST_CONFIRM_MESSAGES, {})
        locked = job_queue_service.enqueue_whatsapp_text("2771", "Locked")
        ready = job_queue_service.enqueue_whatsapp_text("2771", "Ready")
        with cursor() as cur:
            cur.execute("UPDATE job_queue SET run_after = CURRENT_TIMESTAMP + INTERVAL '1 hour' WHERE id = %s", (delayed,))
            cur.execute("UPDATE job_queue SET attempts = max_attempts WHERE id = %s", (exhausted,))
        with cursor() as cur:
            cur.execute("SELECT id FROM job_queue WHERE id = %s FOR UPDATE", (locked,))
            with patch("app.whatsapp._send_direct", return_value=True) as send:
                self.assertEqual(job_queue_service.run_reply_jobs([running, delayed, exhausted, coaching, locked, ready]), 1)
        self.assertEqual(send.call_args.args[0]["text"]["body"], "Ready")
        self.assertEqual(job_queue_service._claim_next_job(job_ids=[locked])["id"], locked)

    def test_immediate_reply_failure_keeps_durable_scheduled_retry(self):
        @contextmanager
        def sa_cursor(commit=True):
            with db.get_cursor(commit=commit) as cur:
                cur.execute("SET LOCAL TIME ZONE 'Africa/Johannesburg'")
                yield cur

        with patch.object(job_queue_service, "get_cursor", side_effect=sa_cursor):
            reply = job_queue_service.enqueue_whatsapp_text("2771", "Retry me")
            with patch("app.whatsapp._send_direct", return_value=False) as send:
                self.assertEqual(job_queue_service.run_reply_jobs([reply]), 1)
                self.assertEqual(job_queue_service.run_reply_jobs([reply]), 0)
            send.assert_called_once()
            with sa_cursor() as cur:
                cur.execute("SELECT status, attempts, run_after > CURRENT_TIMESTAMP AS delayed FROM job_queue WHERE id = %s", (reply,))
                row = cur.fetchone()
        self.assertEqual(row["status"], "PENDING")
        self.assertEqual(row["attempts"], 1)
        self.assertTrue(row["delayed"])

    def _admin_entry_members(self):
        admin = self._insert_member("270001", popia_acknowledged=True)
        member = self._insert_member("270002", popia_acknowledged=True)
        return admin, member

    def test_backdated_admin_tt_reaches_event_leaderboard_progress_and_attendance(self):
        admin, member = self._admin_entry_members()
        with cursor() as cur:
            cur.execute("UPDATE members SET leaderboard_visibility_set = TRUE, leaderboard_opt_out = FALSE WHERE id = %s", (member["id"],))
        recent_date = date(2026, 10, 20)
        recent = self._insert_submission(member["id"], event_date=recent_date, created_at="2026-10-20 19:00:00")
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})):
            run = admin_submission_service.save_admin_submission(admin["phone"], member["id"], "2026-10-06", "RUN", "26:00", "4")["submission"]
            walk = admin_submission_service.save_admin_submission(admin["phone"], member["id"], "2026-10-13", "WORKOUT", "Pyramid walk, 5.54km, 41:35")["submission"]
        run_date, walk_date = run["event_date"], walk["event_date"]
        board = leaderboard_service.get_runner_leaderboard(run_date)
        self.assertEqual([(r["member_id"], r["time_text"]) for r in board], [(member["id"], "26:00")])
        self.assertEqual(leaderboard_service.get_runner_leaderboard(walk_date), [])
        self.assertEqual([r["time_text"] for r in leaderboard_service.get_runner_leaderboard(recent_date)], [recent["time_text"]])
        self.assertEqual([r["time_text"] for r in leaderboard_service.get_walker_feed(walk_date)], [walk["time_text"]])
        self.assertEqual(leaderboard_service.get_walker_feed(run_date), [])
        ranged = leaderboard_service.get_runner_leaderboards_for_range(run_date, walk_date)
        self.assertEqual([r["event_date"] for r in ranged], [run_date])
        self.assertEqual([r["event_date"] for r in leaderboard_service.get_walker_feeds_for_range(run_date, walk_date)], [walk_date])
        profile = profile_service.get_user_profile(member["id"])
        self.assertEqual(profile["total_runs"], 3)
        self.assertEqual(profile["latest"]["id"], recent["id"])
        self.assertEqual([r["event_date"] for r in profile["recent"]], [recent_date, run_date])
        self.assertEqual(profile["pbs"], [{"distance_text": "4", "best_seconds": 1560}])
        attendance = monthly_attendance_report_service.fetch_attendance_rows(recent_date)
        self.assertEqual([r["event_date"] for r in attendance], [run_date, walk_date])
        self.assertTrue(all(r["submitted_result"] and not r["pending_result"] for r in attendance))
        stats = engagement_service.get_attendance_stats(member["id"], today=walk_date)
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["longest_streak"], 2)
        self.assertEqual(stats["latest_date"], walk_date)
        # Public sharing preferences still apply to admin-entered results.
        with cursor() as cur:
            cur.execute("UPDATE members SET leaderboard_opt_out = TRUE WHERE id = %s", (member["id"],))
        self.assertEqual(leaderboard_service.get_runner_leaderboard(run_date), [])
        self.assertEqual(leaderboard_service.get_walker_feed(walk_date), [])
        self.assertEqual(profile_service.get_user_profile(member["id"])["total_runs"], 3)

    def test_admin_missing_run_and_workout_save_selected_date_with_audit_and_attendance(self):
        admin, member = self._admin_entry_members()
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})):
            for event_date, mode, note, distance in (
                ("2026-10-06", "RUN", "27:41", "4"),
                ("2026-10-13", "WORKOUT", "Pyramid walk, 5.54km, 41:35", None),
            ):
                result = admin_submission_service.save_admin_submission(admin["phone"], member["id"], event_date, mode, note, distance)
                row = result["submission"]
                self.assertEqual(result["status"], "saved")
                self.assertEqual(row["event_date"], date.fromisoformat(event_date))
                self.assertEqual(row["mode"], mode)
                self.assertEqual(row["time_text"], note)
                self.assertEqual(row["status"], "COMPLETE")
                self.assertTrue(row["tt_code_verified"])
                self.assertTrue(row["confirmed"])
                with cursor() as cur:
                    cur.execute("SELECT * FROM attendance WHERE member_id = %s AND event_date = %s", (member["id"], event_date))
                    self.assertEqual(cur.fetchone()["source"], "whatsapp_admin")
                    cur.execute("SELECT * FROM admin_corrections WHERE submission_id = %s", (row["id"],))
                    audit = cur.fetchone()
                    self.assertEqual(audit["admin_member_id"], admin["id"])
                    self.assertEqual(audit["reason"], "admin_missing_tt_submission")
                    self.assertEqual(audit["new_time_text"], note)
                    self.assertIsNone(audit["old_time_text"])
            with cursor() as cur:
                cur.execute("SELECT COUNT(*) AS n FROM job_queue")
                self.assertEqual(cur.fetchone()["n"], 0)

    def test_admin_missing_tt_completes_pending_row_and_never_overwrites_complete(self):
        admin, member = self._admin_entry_members()
        pending = self._insert_submission(member["id"], event_date=date(2026, 10, 6), status="PENDING", confirmed=False, time_text="", seconds=0)
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})):
            saved = admin_submission_service.save_admin_submission(admin["phone"], member["id"], "2026-10-06", "RUN", "27:41", "6")
            self.assertEqual(saved["submission"]["id"], pending["id"])
            again = admin_submission_service.save_admin_submission(admin["phone"], member["id"], "2026-10-06", "WORKOUT", "Walk")
            self.assertEqual(again, {"status": "exists"})
        with cursor() as cur:
            cur.execute("SELECT * FROM submissions WHERE id = %s", (pending["id"],))
            self.assertEqual(cur.fetchone(), saved["submission"])
            cur.execute("SELECT * FROM admin_corrections WHERE submission_id = %s", (pending["id"],))
            audits = cur.fetchall()
            self.assertEqual(len(audits), 1)
            self.assertEqual(audits[0]["old_distance_text"], "4")

    def test_admin_missing_tt_rejects_non_admin_future_date_invalid_result_and_withdrawn_consent(self):
        admin, member = self._admin_entry_members()
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})):
            with self.assertRaises(PermissionError):
                admin_submission_service.save_admin_submission(member["phone"], member["id"], "2026-10-06", "RUN", "27:41", "4")
            for event_date, mode, note, distance in (
                ("2999-01-01", "RUN", "27:41", "4"),
                ("2026-10-06", "RUN", "00:00", "4"),
                ("2026-10-06", "RUN", "27:41", "5"),
                ("2026-10-06", "WORKOUT", "", None),
            ):
                with self.assertRaises(ValueError):
                    admin_submission_service.save_admin_submission(admin["phone"], member["id"], event_date, mode, note, distance)
            with cursor() as cur:
                cur.execute("UPDATE members SET popia_acknowledged = FALSE WHERE id = %s", (member["id"],))
            with self.assertRaises(ValueError):
                admin_submission_service.save_admin_submission(admin["phone"], member["id"], "2026-10-06", "RUN", "27:41", "4")
        with cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM submissions")
            self.assertEqual(cur.fetchone()["n"], 0)

    def test_concurrent_admin_submissions_save_only_one_result(self):
        admin, member = self._admin_entry_members()
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: admin_submission_service.save_admin_submission(
                admin["phone"], member["id"], "2026-10-06", "RUN", "27:41", "4"), range(2)))
        self.assertEqual(sorted(result["status"] for result in results), ["exists", "saved"])
        with cursor() as cur:
            for table in ("submissions", "attendance", "admin_corrections"):
                cur.execute(f"SELECT COUNT(*) AS n FROM {table}")
                self.assertEqual(cur.fetchone()["n"], 1)

    def test_admin_save_and_member_checkin_cannot_create_duplicate_rows(self):
        admin, member = self._admin_entry_members()
        with cursor() as cur:
            cur.execute("SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Johannesburg')::date AS today")
            today = cur.fetchone()["today"].isoformat()
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})), ThreadPoolExecutor(max_workers=2) as pool:
            save = pool.submit(admin_submission_service.save_admin_submission, admin["phone"], member["id"], today, "RUN", "27:41", "4")
            checkin = pool.submit(submission_service.get_or_create_submission, member["id"])
            result = save.result()
            row = checkin.result()
            self.assertEqual(result["submission"]["id"], row["id"])
        with cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM submissions WHERE member_id = %s", (member["id"],))
            self.assertEqual(cur.fetchone()["n"], 1)

    def test_admin_save_rolls_back_result_if_audit_fails(self):
        admin, member = self._admin_entry_members()
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})), patch.object(
            admin_submission_service, "_record_admin_correction", side_effect=RuntimeError("audit unavailable")
        ):
            with self.assertRaises(RuntimeError):
                admin_submission_service.save_admin_submission(admin["phone"], member["id"], "2026-10-06", "RUN", "27:41", "4")
        with cursor() as cur:
            for table in ("submissions", "attendance", "admin_corrections"):
                cur.execute(f"SELECT COUNT(*) AS n FROM {table}")
                self.assertEqual(cur.fetchone()["n"], 0)

    def test_admin_whatsapp_journey_uses_persisted_draft_and_saves_only_on_confirm(self):
        admin, member = self._admin_entry_members()
        with patch.object(config, "ADMIN_NUMBERS", frozenset({admin["phone"]})), patch.object(
            webhook, "ADMIN_NUMBERS", frozenset({admin["phone"]})
        ), patch.object(admin_submission_flow, "send_text"), patch.object(
            admin_submission_flow, "send_admin_submission_buttons"
        ) as buttons, patch.object(admin_submission_flow, "send_admin_date_calendar", return_value=True) as calendar:
            for message, expected in (
                ("ADMIN SUBMIT", "admin_add_search"),
                (member["phone"], "admin_add_choose_member"),
                ("1", "admin_add_date"),
            ):
                result = route_message(webhook, admin["phone"], message, None)
                self.assertEqual(result["status"], expected)
            token = calendar.call_args.args[2]
            payload = {"entry": [{"changes": [{"value": {"messages": [{
                "id": "integration-calendar", "from": admin["phone"], "type": "interactive",
                "interactive": {"type": "nfm_reply", "nfm_reply": {"response_json": json.dumps({
                    "flow_token": token, "event_date": "2026-10-06",
                })}},
            }]}}]}]}
            _, sender, text, button = webhook.extract_whatsapp_message(payload)
            self.assertEqual(route_message(webhook, sender, text, button)["status"], "admin_add_mode")
            for message, expected in (
                ("WORKOUT", "admin_add_workout"),
                ("Pyramid walk, 5.54km, 41:35", "admin_add_review"),
            ):
                self.assertEqual(route_message(webhook, admin["phone"], message, None)["status"], expected)
            with cursor() as cur:
                cur.execute("SELECT COUNT(*) AS n FROM submissions")
                self.assertEqual(cur.fetchone()["n"], 0)
            confirm_id = buttons.call_args.args[2][0][0]
            result = route_message(webhook, admin["phone"], None, {"id": confirm_id})
            self.assertEqual(result["status"], "admin_add_saved")
            repeated = route_message(webhook, admin["phone"], None, {"id": confirm_id})
            self.assertEqual(repeated["status"], "admin_add_expired")
            with cursor() as cur:
                cur.execute("SELECT * FROM submissions WHERE id = %s", (result["submission_id"],))
                row = cur.fetchone()
                self.assertEqual(row["member_id"], member["id"])
                self.assertEqual(row["event_date"], date(2026, 10, 6))
                self.assertEqual(row["time_text"], "Pyramid walk, 5.54km, 41:35")

    def test_club_updates_admin_form_member_gate_and_cancellation(self):
        from app.services import club_settings as base, club_updates as update
        from app.services import submission_gate as gate, engagement_service as engagement
        from app.services.incomplete_reminder_service import _reminder_window
        from app import whatsapp
        from datetime import datetime, timedelta, time
        admin, member = self._admin_entry_members()
        a, b = admin["phone"], member["phone"]
        now = update.today()
        monday = base.monday(now) + timedelta(days=14)
        tt = monday + timedelta(days=1)
        moved = monday + timedelta(days=3)

        def run(text=None, key=None, sender=a):
            return route_message(webhook, sender, text, {"id": key} if key else None)["status"]

        with patch.object(config, "ADMIN_NUMBERS", {a}), patch.object(webhook, "ADMIN_NUMBERS", {a}), \
                patch.object(whatsapp, "send_club_update_form") as form, patch.object(webhook, "send_text") as say, \
                patch.object(whatsapp, "send_admin_workflow_list") as menu, patch.object(whatsapp, "send_admin_workflow_buttons") as buttons:
            def confirm():
                yes = buttons.call_args.args[2][0][0]
                self.assertEqual(run(key=yes), "update_saved")
                self.assertEqual(run(key=yes), "update_stale")

            self.assertEqual(run(key="update:cancel", sender=b), "settings_forbidden")
            self.assertEqual(run("SETTINGS"), "settings")
            rows = menu.call_args.args[2]
            self.assertEqual(len(rows), 10)
            self.assertTrue(all(len(r[1]) <= 24 and len(r[2]) <= 72 for r in rows))
            self.assertEqual(run(key="update:holiday"), "update_edit")
            _, token, data, _ = form.call_args.args
            self.assertTrue(data["dated"])
            payload = {"entry": [{"changes": [{"value": {"messages": [{
                "id": "holiday", "from": a, "type": "interactive",
                "interactive": {"type": "nfm_reply", "nfm_reply": {
                    "response_json": json.dumps(dict(day=str(moved), value="07:00 10:00", flow_token=token))}},
            }]}}]}]}
            _, sender, text, button = webhook.extract_whatsapp_message(payload)
            self.assertEqual(route_message(webhook, sender, text, button)["status"], "update_review")
            self.assertEqual(base.event_for_week(tt), tt)
            confirm()
            self.assertEqual(base.event_for_week(tt), moved)
            self.assertEqual(base.event_for_week(tt + timedelta(days=7)), tt + timedelta(days=7))
            self.assertEqual(base.link("shop"), base.LINKS["shop"])
            self.assertFalse(gate.ensure_tt_open(datetime.combine(tt, time(18)))[0])
            self.assertTrue(gate.ensure_tt_open(datetime.combine(moved, time(7)))[0])
            self.assertFalse(gate.ensure_tt_open(datetime.combine(moved, time(10, 1)))[0])
            self.assertTrue(_reminder_window(datetime.combine(moved + timedelta(days=1), time(11))))
            self.assertEqual(run("SETTINGS CANCEL"), "update_edit")
            self.assertEqual(run(f"UPDATE {tt} Rain"), "update_invalid")
            self.assertEqual(run(f"UPDATE {moved} Rain"), "update_review")
            confirm()
            self.assertFalse(gate.ensure_tt_open(datetime.combine(moved, time(8)))[0])
            self.assertFalse(_reminder_window(datetime.combine(moved + timedelta(days=1), time(11))))
            self.assertIn("Rain", update.bulletin(monday))
            prior, after = tt - timedelta(days=7), tt + timedelta(days=7)
            for when, dates in [(moved, [prior]), (after, [prior, after])]:
                stats = engagement.calculate_attendance_stats(dates, when)
                self.assertEqual(stats["current_streak"], len(dates))
                self.assertEqual(stats["total"], len(dates))
            self.assertEqual(run("SETTINGS HOLIDAY"), "update_edit")
            self.assertEqual(run(f"UPDATE {moved} RESET"), "update_review")
            confirm()
            self.assertEqual(base.event_for_week(tt), tt)
            self.assertEqual(run(key="update:targets"), "update_edit")
            self.assertEqual(run("UPDATE 1, 3, 3"), "update_invalid")
            self.assertEqual(run("UPDATE 1, 3, 10"), "update_review")
            confirm()
            self.assertEqual(update.targets(now), update.DEFAULT_TARGETS)
            self.assertEqual(update.targets(tt), (1, 3, 10))
            self.assertEqual(engagement.calculate_attendance_stats([prior], prior)["next_milestone"], 3)
            self.assertEqual(run("SETTINGS WELCOME"), "update_edit")
            self.assertEqual(run("UPDATE Great to see you!"), "update_review")
            confirm()
            self.assertIn("Great to see you", update.welcome())
            self.assertEqual(run("SETTINGS NOTICE"), "update_edit")
            self.assertEqual(run(f"UPDATE {now} Club picnic"), "update_review")
            confirm()
            self.assertIn("Club picnic", update.bulletin())
            self.assertNotIn("Club picnic", update.bulletin(now + timedelta(days=1)))
            self.assertEqual(run("NEWS", sender=b), "news")
            self.assertIn("Club picnic", say.call_args.args[1])
            self.assertEqual(run("SETTINGS NOTICE"), "update_edit")
            self.assertEqual(run(f"UPDATE {now} CLEAR"), "update_review")
            self.assertEqual(run(key=buttons.call_args.args[2][1][0]), "update_cancel")
            self.assertIn("Club picnic", update.bulletin())
            self.assertEqual(run("SETTINGS UPDATES"), "update_history")
            self._insert_submission(member["id"], event_date=tt)
            self.assertEqual(run("SETTINGS CANCEL"), "update_edit")
            self.assertEqual(run(f"UPDATE {tt} Closed"), "update_invalid")
            self.assertEqual(run("CANCEL"), "update_cancel")
            with cursor() as cur:
                for table, count in (("submissions", 1), ("attendance", 0), ("members", 2), ("job_queue", 0)):
                    cur.execute(f"SELECT count(*) AS n FROM {table}")
                    self.assertEqual(cur.fetchone()["n"], count)

    def test_club_settings_flow_chat_concurrency_and_restore(self):
        from app.services import club_settings as settings
        from app import whatsapp
        from datetime import timedelta, datetime
        admin, other = self._admin_entry_members()
        a, b = admin["phone"], other["phone"]
        def run(sender, text=None, key=None):
            return route_message(webhook, sender, text, {"id": key} if key else None)["status"]
        with patch.object(config, "ADMIN_NUMBERS", {a,b}), patch.object(webhook, "ADMIN_NUMBERS", {a,b}), \
                patch.object(whatsapp, "send_club_settings_form") as form, patch.object(webhook, "send_text"), \
                patch.object(whatsapp, "send_admin_workflow_list"), patch.object(whatsapp, "send_admin_workflow_buttons") as buttons:
            self.assertEqual(run(a, key="club_settings"), "settings")
            self.assertEqual(run(a, key="club_edit"), "settings_edit")
            _, token, old, _ = form.call_args.args
            new = dict(old, shop=old["shop"]+"/kit", weekday="Thursday", reminder="OFF")
            payload = {"entry": [{"changes": [{"value": {"messages": [{
                "id": "settings-response", "from": a, "type": "interactive",
                "interactive": {"type": "nfm_reply", "nfm_reply": {
                    "response_json": json.dumps(dict(new, flow_token=token))}},
            }]}}]}]}
            _, sender, text, button = webhook.extract_whatsapp_message(payload)
            self.assertEqual(route_message(webhook, b, text, button)["status"], "settings_stale")
            self.assertEqual(route_message(webhook, sender, text, button)["status"], "settings_review")
            yes, no = buttons.call_args.args[2]
            self.assertEqual(settings.versions(), [])
            form.return_value = False
            self.assertEqual(run(b, "SETTINGS EDIT"), "settings_edit")
            self.assertEqual(run(b, "SET DEADLINE 10:00"), "settings_invalid")
            self.assertEqual(run(b, "SET CLOSING 21:30"), "settings_review")
            stale = buttons.call_args.args[2][0][0]
            self.assertEqual(run(a, key=yes[0]), "settings_saved")
            self.assertEqual(run(a, key=yes[0]), "settings_stale")
            self.assertEqual(run(b, key=stale), "settings_stale")
            self.assertEqual(run(b, "CANCEL"), "settings_cancel")
            today = datetime.now(settings.TZ).date()
            self.assertIsNone(settings.scheduled(today))
            self.assertEqual(settings.scheduled(today + timedelta(days=7)), new)
            self.assertEqual(settings.link("shop"), new["shop"])
            self.assertEqual(run(a, "SETTINGS RESTORE"), "settings_review")
            self.assertEqual(run(a, key=buttons.call_args.args[2][1][0]), "settings_cancel")
            self.assertEqual(settings.link("shop"), new["shop"])
            self.assertEqual(run(a, "SETTINGS RESTORE"), "settings_review")
            self.assertEqual(run(a, key=buttons.call_args.args[2][0][0]), "settings_saved")
            self.assertEqual(settings.link("shop"), old["shop"])
            with cursor() as cur:
                cur.execute("SELECT count(*) AS n FROM club_settings_history")
                self.assertEqual(cur.fetchone()["n"], 2)
                cur.execute("SELECT count(*) AS n FROM members WHERE profile_state IS NOT NULL")
                self.assertEqual(cur.fetchone()["n"], 0)

    def test_admin_overview_and_batch_confirmations(self):
        admin, member = self._admin_entry_members()
        sender = admin["phone"]
        for i in range(12):
            job_queue_service.enqueue_job("integration", {"index": i})
        with cursor() as cur:
            cur.execute("UPDATE job_queue SET status='FAILED'")
            cur.execute("SELECT count(*) n FROM event_codes")
            before = cur.fetchone()["n"]
        with patch.object(config, "ADMIN_NUMBERS", {sender}), patch.object(
            webhook, "ADMIN_NUMBERS", {sender}
        ), patch.object(webhook, "send_admin_menu_list", return_value=True) as menu, patch.object(
            webhook, "send_text"
        ), patch("app.flows.admin_bulk.send_admin_workflow_buttons") as buttons:
            def run(text=None, key=None):
                return route_message(webhook, sender, text, {"id": key} if key else None)
            self.assertEqual(run("ADMIN")["status"], "admin_menu")
            menu.assert_called_once()
            with cursor() as cur:
                cur.execute("SELECT count(*) n FROM event_codes")
                self.assertEqual(before, cur.fetchone()["n"])
            self.assertEqual(run("JOBS RETRY")["count"], 10)
            yes, no = buttons.call_args.args[2]
            self.assertEqual(run(key=no[0])["status"], "bulk_cancelled")
            self.assertEqual(run(key=yes[0])["status"], "bulk_stale")
            run("JOBS RETRY")
            with cursor() as cur:
                cur.execute("UPDATE job_queue SET updated_at=now() WHERE id=(SELECT min(id) FROM job_queue)")
            self.assertEqual(run(key=buttons.call_args.args[2][0][0])["status"], "bulk_stale")
            run(key="admin_jobs_retry")
            confirm = buttons.call_args.args[2][0][0]
            self.assertEqual(run(key=confirm)["status"], "bulk_complete")
            self.assertEqual(run(key=confirm)["status"], "bulk_stale")
            with cursor() as cur:
                cur.execute("SELECT count(*) n FROM job_queue WHERE status='FAILED'")
                self.assertEqual(cur.fetchone()["n"], 2)

    def _tt_delivery_pair(self):
        from datetime import datetime
        from app.services import attendance_service, club_settings
        day = date(2026, 10, 6)
        now = datetime(2026, 10, 7, 11, 5, tzinfo=incomplete_reminder_service.SA_TZ)
        self.enterContext(patch.dict(os.environ, WHATSAPP_REMINDER_TEMPLATE_NAME="test_reminder",
                                     WHATSAPP_MILESTONE_TEMPLATE_NAME="test_milestone"))
        clock = self.enterContext(patch.object(incomplete_reminder_service, "datetime"))
        clock.now.return_value = now
        member = self._insert_member("27000001", popia_acknowledged=True, reminders_opt_in=True,
                                     milestones_opt_in=True)
        self._insert_submission(member["id"], event_date=day, status="PENDING", confirmed=False)
        incomplete_reminder_service.queue_incomplete_submission_reminders()
        # Attendance uses PostgreSQL's Johannesburg date, regardless of the CI host.
        with cursor() as cur:
            cur.execute("SELECT (now() AT TIME ZONE 'Africa/Johannesburg')::date AS day")
            today = cur.fetchone()["day"]
        self.enterContext(patch.object(club_settings, "event_for_week", return_value=today))
        attendance_service.mark_attendance(member["id"])
        return member

    def test_tt_interruption_never_replays_and_admin_can_inspect(self):
        from app.services import admin_workflow_service as admin
        from app.flows import admin_bulk
        member = self._tt_delivery_pair()
        queue = job_queue_service
        with patch("app.whatsapp._send_direct", side_effect=SystemExit) as transport:
            for _ in range(2):
                with self.assertRaises(SystemExit):
                    queue.run_due_jobs()
            self.assertEqual(transport.call_count, 2)
            with cursor() as cur:
                cur.execute("UPDATE job_queue SET locked_at=now()-interval '1 hour' WHERE status='SENDING'")
                self.assertEqual(cur.rowcount, 2)
            self.assertEqual(queue.run_due_jobs(), 0)
            self.assertEqual(queue.get_queue_health()["uncertain_jobs"], 2)
            self.assertEqual(queue.retry_failed_jobs(), 0)
            incomplete_reminder_service.queue_incomplete_submission_reminders()
            from app.services.attendance_service import mark_attendance
            mark_attendance(member["id"])
            self.assertEqual(queue.run_due_jobs(), 0)
            self.assertEqual(transport.call_count, 2)
        sender = self._insert_member("270001", popia_acknowledged=True)["phone"]
        with patch.object(config, "ADMIN_NUMBERS", {sender}), patch.object(
            webhook, "ADMIN_NUMBERS", {sender}
        ), patch.object(webhook, "send_text") as send:
            self.assertEqual(admin_bulk.snapshot(sender, "retry"), ([], 0))
            with cursor() as cur:
                cur.execute("""UPDATE job_queue SET updated_at =
                               TIMESTAMPTZ '2026-12-22 17:26:00+00' WHERE status='UNCERTAIN'""")
            with self.assertRaises(PermissionError):
                admin.uncertain_deliveries(member["phone"])
            for text, button in [("JOBS UNCERTAIN", None), (None, {"id": "admin_jobs_uncertain"})]:
                result = route_message(webhook, sender, text, button)
                self.assertEqual(result["status"], "jobs_uncertain")
                body = send.call_args.args[1]
                self.assertIn("Reminder", body)
                self.assertIn("Milestone", body)
                self.assertIn("19:26", body)
                self.assertNotIn(member["phone"], body)
            self.assertIn("No uncertain", admin.uncertain_deliveries(sender, 1))

    def test_tt_stale_worker_cannot_send_or_finish_another_lease(self):
        self._tt_delivery_pair()
        queue = job_queue_service
        old = queue._claim_next_job()
        with cursor() as cur:
            cur.execute("UPDATE job_queue SET locked_at=now()-interval '1 hour' WHERE id=%s", (old["id"],))
        queue.recover_stale_running_jobs()
        with cursor() as cur:
            cur.execute("UPDATE job_queue SET run_after=now()+interval '1 hour' WHERE id<>%s", (old["id"],))
        current = queue._claim_next_job()
        self.assertEqual(current["id"], old["id"])
        with patch("app.whatsapp._send_direct", return_value=True) as transport:
            queue._run_job(old)
            transport.assert_not_called()
            queue._run_job(current)
            queue._run_job(current)
            transport.assert_called_once()
            self.assertEqual(queue.get_queue_health()["done_jobs"], 1)

    def test_tt_transport_ambiguity_and_definite_rejection(self):
        import requests
        from app import whatsapp
        self._tt_delivery_pair()
        queue = job_queue_service
        with patch.object(whatsapp, "WHATSAPP_TOKEN", "test"), patch.object(
            whatsapp, "PHONE_NUMBER_ID", "1"
        ), patch.object(whatsapp._session, "post") as post:
            post.side_effect = requests.ReadTimeout()
            queue.run_due_jobs(1)
            self.assertEqual(queue.get_queue_health()["uncertain_jobs"], 1)
            post.side_effect = None
            post.return_value.status_code = 429
            post.return_value.json.return_value = {"error": {"code": 4}}
            with self.assertLogs(queue.logger, level="ERROR"):
                queue.run_due_jobs()
            self.assertEqual(queue.get_queue_health()["pending_jobs"], 1)
            with cursor() as cur:
                cur.execute("UPDATE job_queue SET run_after=now() WHERE status='PENDING'")
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"messages": [{"id": "test-id"}]}
            queue.run_due_jobs()
            self.assertEqual(post.call_count, 3)
            self.assertEqual(queue.get_queue_health()["done_jobs"], 1)
            self.assertEqual(queue.get_queue_health()["uncertain_jobs"], 1)
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            with cursor() as cur:
                cur.execute("SELECT status FROM job_queue WHERE payload ? 'accepted_at'")
                self.assertEqual([r["status"] for r in cur.fetchall()], ["DONE"])

    def test_manual_retry_reenters_claim_and_done_lifecycle(self):
        job_id = job_queue_service.enqueue_job("integration", {"kind": "retry"}, max_attempts=3)
        with cursor() as cur:
            cur.execute("""
                UPDATE job_queue SET status = 'FAILED', attempts = max_attempts,
                    last_error = 'test failure' WHERE id = %s
            """, (job_id,))

        self.assertEqual(job_queue_service.retry_failed_jobs(), 1)
        claimed = job_queue_service._claim_next_job()
        self.assertEqual(claimed["id"], job_id)
        self.assertEqual(claimed["attempts"], 1)
        with patch.object(job_queue_service, "_dispatch_job"):
            job_queue_service._run_job(claimed)
        with cursor() as cur:
            cur.execute("SELECT status FROM job_queue WHERE id = %s", (job_id,))
            self.assertEqual(cur.fetchone()["status"], "DONE")

    def test_outbound_dedupe_key_returns_one_job_on_repeated_enqueue(self):
        payload = {"messaging_product": "whatsapp", "to": "2771", "type": "text", "text": {"body": "Hi"}}
        first = job_queue_service.enqueue_whatsapp_send(payload, dedupe_key="outbound:wamid.1:0")
        second = job_queue_service.enqueue_whatsapp_send(payload, dedupe_key="outbound:wamid.1:0")
        self.assertEqual(first, second)
        with cursor() as cur:
            cur.execute("SELECT COUNT(*) AS count FROM job_queue WHERE dedupe_key = %s", ("outbound:wamid.1:0",))
            self.assertEqual(cur.fetchone()["count"], 1)

    def test_confirmation_rolls_back_if_followup_cannot_be_queued(self):
        member = self._insert_member("27106")
        submission = self._insert_submission(member["id"], status="PENDING", confirmed=False)
        followup = {"sender": member["phone"], "member": member, "previous_best": None}

        with patch.object(submission_service, "enqueue_post_confirm_messages", side_effect=RuntimeError("queue unavailable")):
            with self.assertRaisesRegex(RuntimeError, "queue unavailable"):
                submission_service.confirm_submission(submission["id"], followup=followup)

        with cursor() as cur:
            cur.execute("SELECT status, confirmed FROM submissions WHERE id = %s", (submission["id"],))
            saved = cur.fetchone()
        self.assertEqual(saved["status"], "PENDING")
        self.assertFalse(saved["confirmed"])

    def test_concurrent_confirmation_is_idempotent(self):
        member = self._insert_member("27102")
        submission = self._insert_submission(member["id"], status="PENDING", confirmed=False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _unused: submission_service.confirm_submission(submission["id"]), range(2)))

        self.assertEqual(sum(row is not None for row in outcomes), 1)
        with cursor() as cur:
            cur.execute("SELECT status, confirmed, distance_text, time_text, seconds FROM submissions WHERE id = %s", (submission["id"],))
            saved = cur.fetchone()
        self.assertEqual(saved["status"], "COMPLETE")
        self.assertTrue(saved["confirmed"])
        self.assertEqual((saved["distance_text"], saved["time_text"], saved["seconds"]), ("4", "27:41", 1661))

    def test_incomplete_onboarding_is_non_public_after_repeated_startup(self):
        public_member = self._insert_member("27103", leaderboard_visibility_set=True, leaderboard_opt_out=False)
        incomplete_member = self._insert_member(
            "27104", first_name="New", last_name="Interrupted",
            profile_state="ONBOARDING_LEADERBOARD", leaderboard_visibility_set=False,
        )
        private_member = self._insert_member("27105", leaderboard_visibility_set=True, leaderboard_opt_out=True)
        for member in (public_member, incomplete_member, private_member):
            self._insert_submission(member["id"])

        self.assertEqual(upgrade_database(), [])
        require_current_schema()
        rows = leaderboard_service.get_runner_leaderboard(date.today())
        self.assertEqual([row["member_id"] for row in rows], [public_member["id"]])
        with cursor() as cur:
            cur.execute("SELECT leaderboard_visibility_set FROM members WHERE id = %s", (incomplete_member["id"],))
            self.assertFalse(cur.fetchone()["leaderboard_visibility_set"])


if __name__ == "__main__":
    unittest.main()
