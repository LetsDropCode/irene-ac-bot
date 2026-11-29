"""Captain-created dates: transactional confirmation and complete run lifecycle."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import festive_runs_integration as base

from app import db
from app.flows import festive_flow as chat
from app.migrations import upgrade_database
from app.migrations.versions import v20261129_festive_add_dates as migration
from app.services import festive_flow_service as flows
from app.services import festive_service as domain
from app.services import festive_weekly_service as weekly


@unittest.skipUnless(base.SAFE, "requires disposable local integration database")
class AddDatesIntegrationTests(unittest.TestCase):
    call = base.FestiveIntegrationTests.call
    sql = base.FestiveIntegrationTests.sql
    step = base.FestiveIntegrationTests.step

    def setUp(self):
        base.FestiveIntegrationTests.setUp(self)
        self.messages = []
        send = patch.object(base.t, "send", side_effect=self.messages.append)
        send.start()
        self.addCleanup(send.stop)
        self.actions = SimpleNamespace(
            get_member=lambda phone: next(
                m for m in self.members if m["phone"] == phone
            )
        )

    def send(self, text=None, key=None, who=3):
        return chat.handle(
            self.actions, self.members[who]["phone"], text, {"id": key} if key else None
        )

    def start(self, text=False):
        self.send("FESTIVE ADMIN TEXT" if text else "FESTIVE ADMIN")
        state = chat.chat_state(self.admin)
        if text:
            self.send(str(state["shown"].index("festive:admin:add") + 1))
        else:
            self.send(key="festive:admin:add")
        self.assertEqual(chat.chat_state(self.admin)["screen"], "ADD_DATE")

    def confirm(self):
        state = chat.chat_state(self.admin)
        self.send(key="festive:confirm:" + chat.callback_revision(state))

    def dates(self):
        return [
            str(r["run_date"])
            for r in self.sql(
                "SELECT run_date FROM festive_run_slots ORDER BY run_date"
            )
        ]

    def test_native_date_requires_confirmation_and_records_actor(self):
        self.start()
        self.send("04/12/2026")
        self.assertNotIn("2026-12-04", self.dates())
        state = chat.chat_state(self.admin)
        self.assertEqual(state["screen"], "REVIEW")
        self.assertIn(
            "before weekly announcements begin", state["response"]["data"]["summary"]
        )
        self.assertEqual(
            self.messages[-1]["interactive"]["action"]["buttons"][0]["reply"]["title"],
            "Add date",
        )
        self.confirm()
        self.assertIn("2026-12-04", self.dates())
        row = self.sql("SELECT * FROM festive_run_audit WHERE action='ADD_DATE'")[0]
        self.assertEqual(row["actor_member_id"], self.admin)
        self.assertEqual(row["revision"], 0)
        self.assertEqual(self.sql("SELECT * FROM festive_run_hosts"), [])
        self.assertEqual(self.sql("SELECT * FROM festive_run_details"), [])
        self.assertEqual(self.sql("SELECT * FROM submissions"), [])
        self.assertEqual(self.sql("SELECT * FROM job_queue"), [])

    def test_text_date_flow_and_return_to_dashboard(self):
        self.start(text=True)
        self.send("2026-12-14")
        self.assertIn("1. Add date", self.messages[-1]["text"]["body"])
        self.send("1")
        self.assertIn("2026-12-14", self.dates())
        self.send("1")  # Add another date is immediately available after success.
        self.assertEqual(chat.chat_state(self.admin)["screen"], "ADD_DATE")
        self.send("BACK")
        self.assertEqual(chat.chat_state(self.admin)["mode"], "admin_home")
        self.send("2")
        self.assertEqual(chat.chat_state(self.admin)["screen"], "CHOOSE")

    def test_back_change_date_and_cancel_do_not_insert(self):
        self.start(text=True)
        self.send("2026-12-14")
        self.send("2")
        self.assertEqual(chat.chat_state(self.admin)["screen"], "ADD_DATE")
        self.send("2026-12-18")
        self.send("3")
        self.assertEqual(len(self.dates()), 14)
        self.start(text=True)
        self.send("BACK")
        self.send("2")
        self.assertEqual(chat.chat_state(self.admin)["screen"], "CHOOSE")

    def test_commands_escape_date_entry(self):
        for command in ("RUNS", "HOST", "JOIN", "FESTIVE ADMIN"):
            self.start()
            self.send(command)
            self.assertNotEqual(chat.chat_state(self.admin).get("screen"), "ADD_DATE")
        self.assertEqual(len(self.dates()), 14)

    def test_invalid_dates_remain_editable(self):
        self.start()
        for value in (
            "31/12/26",
            "2026-02-30",
            "next Friday",
            "20261214",
            "2026-12-02",
            "2027-01-04",
        ):
            self.send(value)
            state = chat.chat_state(self.admin)
            self.assertEqual(state["screen"], "ADD_DATE")
            self.assertTrue(state["response"]["data"]["error"], value)
        self.assertEqual(len(self.dates()), 14)
        self.send("2026-12-03")
        self.confirm()
        self.assertIn("2026-12-03", self.dates())

    def test_boundaries_and_migration_preserve_original_dates(self):
        # The upper boundary is already seeded; remove only in this disposable DB
        # to verify the creation rule itself allows it.
        self.sql("DELETE FROM festive_run_slots WHERE run_date='2027-01-03'")
        self.call(domain.add_date, self.admin, "2027-01-03")
        self.call(domain.add_date, self.admin, "2026-12-03")
        self.call(migration.upgrade)
        self.call(base.migration.upgrade)
        self.assertTrue(set(domain.DATES) <= set(self.dates()))
        self.assertEqual(len(self.dates()), 15)
        self.assertEqual(upgrade_database(), [])
        for day in ("2026-12-02", "2027-01-04"):
            with self.assertRaises(Exception) as error:
                self.sql("INSERT INTO festive_run_slots(run_date) VALUES (%s)", (day,))
            self.assertEqual(error.exception.pgcode, "23514")

    def test_existing_cancelled_date_is_not_reset(self):
        self.call(domain.admin_action, self.admin, base.DAY, "CANCEL")
        with self.assertRaises(domain.FestiveError):
            self.call(domain.add_date, self.admin, base.DAY)
        self.assertEqual(
            self.sql(
                "SELECT status FROM festive_run_slots WHERE run_date=%s", (base.DAY,)
            )[0]["status"],
            "CANCELLED",
        )

    def test_past_date_and_midnight_revalidated_at_confirmation(self):
        self.start()
        self.send("2026-12-03")
        with patch.object(
            domain, "now", return_value=datetime(2026, 12, 4, 0, 1, tzinfo=domain.TZ)
        ):
            self.confirm()
            self.assertIn(
                "passed", chat.chat_state(self.admin)["response"]["data"]["error"]
            )
        self.assertNotIn("2026-12-03", self.dates())

    def test_non_admin_cannot_start_or_create(self):
        self.send(key="festive:admin:add", who=0)
        self.assertIn("administrator", self.messages[-1]["text"]["body"])
        with self.assertRaises(domain.FestiveError):
            self.call(domain.add_date, self.runner, "2026-12-04")
        with self.assertRaises(domain.FestiveError):
            flows.create_session(self.runner, "HOST", add_date=True)
        self.assertEqual(len(self.dates()), 14)

    def test_authorization_rechecked_at_confirmation(self):
        self.start()
        self.send("2026-12-04")
        with patch.object(domain, "ADMIN_NUMBERS", frozenset()):
            self.confirm()
        self.assertNotIn("2026-12-04", self.dates())
        self.assertIn("administrator", self.messages[-1]["text"]["body"])

    def test_old_and_expired_confirmations_cannot_create(self):
        self.start()
        self.send("2026-12-04")
        old = "festive:confirm:" + chat.callback_revision(chat.chat_state(self.admin))
        self.start()
        self.send("2026-12-05")
        self.send(key=old)
        self.assertEqual(len(self.dates()), 14)
        self.sql("UPDATE festive_run_sessions SET expires_at=now()-interval '1 minute'")
        self.confirm()
        self.assertEqual(len(self.dates()), 14)

    def test_retry_confirmation_is_idempotent_after_chat_write_failure(self):
        self.start()
        self.send("2026-12-04")
        key = "festive:confirm:" + chat.callback_revision(chat.chat_state(self.admin))
        with (
            patch.object(
                chat, "save_chat", side_effect=RuntimeError("interrupted reply")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.send(key=key)
        self.send(key=key)
        self.assertEqual(self.dates().count("2026-12-04"), 1)
        self.assertEqual(
            len(self.sql("SELECT * FROM festive_run_audit WHERE action='ADD_DATE'")), 1
        )

    def test_duplicate_captains_and_atomic_rollback(self):
        def add(_):
            try:
                self.call(domain.add_date, self.admin, "2026-12-04")
                return True
            except domain.FestiveError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(add, range(2))), [False, True])
        self.assertEqual(
            len(self.sql("SELECT * FROM festive_run_audit WHERE action='ADD_DATE'")), 1
        )
        with self.assertRaises(RuntimeError), db.get_cursor() as cur:
            domain.add_date(cur, self.admin, "2026-12-05")
            raise RuntimeError("abort transaction")
        self.assertNotIn("2026-12-05", self.dates())

    def test_new_date_through_native_host_approval_and_rsvp(self):
        day = "2026-12-14"
        self.call(domain.add_date, self.admin, day)
        token, response = flows.create_session(self.lead, "HOST")
        self.assertIn(day, [o["id"] for o in response["data"]["options"]])
        response = self.step(token, response, choice=day, role="LEAD")
        response = self.step(token, response, confirm=True)
        self.assertEqual(response["screen"], "DETAILS")
        self.call(domain.save_details, self.lead, day, base.DETAILS, True)
        self.call(domain.admin_action, self.admin, day, "APPROVE")
        token, response = flows.create_session(self.runner, "JOIN")
        response = self.step(token, response, choice=day)
        response = self.step(token, response, distance="5km", reminders=False)
        response = self.step(token, response, confirm=True)
        self.assertEqual(response["screen"], "DONE")
        self.send("RUNS")
        self.assertIn("15 festive dates", chat.chat_state(self.admin)["body"])
        self.assertEqual(
            len(self.sql("SELECT * FROM festive_run_rsvps WHERE status='ACTIVE'")), 1
        )

    def test_weekly_refresh_detects_added_date_without_new_schedules(self):
        with patch.dict(
            os.environ,
            {
                "FESTIVE_WEEKLY_DIGEST_ENABLED": "true",
                "FESTIVE_WEEKLY_BOT_LINK": "https://wa.me/27999990000?text=RUNS",
                "FESTIVE_WEEKLY_AUTO_GROUP_POST": "false",
            },
        ):
            week = weekly.WEEKS[1]
            first = weekly.generate(week, self.admin)
            self.call(domain.add_date, self.admin, "2026-12-14")
            second = weekly.generate(week, self.admin)
        self.assertEqual(second["revision"], first["revision"] + 1)
        self.assertIn("2026-12-14", [r["date"] for r in second["source_snapshot"]])
        self.assertEqual(
            second["changes"], [{"date": "2026-12-14", "fields": ["Calendar listing"]}]
        )
        self.assertIn("HOST NEEDED", " ".join(second["correction_messages"]))
        self.assertEqual(len(weekly.WEEKS), 4)
        self.assertEqual(self.sql("SELECT * FROM job_queue"), [])
