"""Real PostgreSQL captain journeys. All outbound transports are mocked."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import festive_runs_integration as base

from app.flows import festive_admin_flow as admin
from app.flows import festive_flow as chat
from app.services import festive_flow_service as flow


@unittest.skipUnless(base.SAFE, "requires disposable local integration database")
class CaptainUXIntegrationTests(unittest.TestCase):
    call = base.FestiveIntegrationTests.call
    sql = base.FestiveIntegrationTests.sql
    published = base.FestiveIntegrationTests.published
    step = base.FestiveIntegrationTests.step

    def setUp(self):
        base.FestiveIntegrationTests.setUp(self)
        self.messages = []
        p = patch.object(
            base.t,
            "send",
            side_effect=lambda payload, key=None: self.messages.append(payload),
        )
        p.start()
        self.addCleanup(p.stop)
        self.actions = SimpleNamespace(
            get_member=lambda phone: next(
                m for m in self.members if m["phone"] == phone
            )
        )

    def send(self, text=None, key=None, who=3):
        return chat.handle(
            self.actions, self.members[who]["phone"], text, {"id": key} if key else None
        )

    def pick(self, option):
        state = chat.chat_state(self.admin)
        index = next(
            i
            for i, o in enumerate(state["response"]["data"]["options"])
            if o["id"] == option
        )
        return self.send(key=f"festive:pick:{chat.callback_revision(state)}:{index}")

    def open_run(self):
        self.send("FESTIVE ADMIN")
        self.send(key=admin.PREFIX + "queue:all")
        self.pick(base.DAY)

    def confirm(self):
        state = chat.chat_state(self.admin)
        return self.send(key="festive:confirm:" + chat.callback_revision(state))

    def test_member_dates_roll_over_at_south_african_midnight(self):
        self.call(base.s.book, self.lead, base.DAY, "LEAD")
        self.call(base.s.book, self.lead, "2026-12-15", "LEAD")
        self.send("RUNS", who=0)
        self.send("HOST", who=1)
        with patch.object(
            base.s,
            "now",
            return_value=base.datetime(2026, 12, 15, 0, 0, tzinfo=base.s.TZ),
        ):
            self.send(key="festive:page:1", who=0)
            self.assertEqual(
                chat.chat_state(self.runner)["shown"][0], "festive:run:2026-12-15"
            )
            self.send(key="festive:run:" + base.DAY, who=0)
            self.assertNotIn(base.DAY, str(chat.chat_state(self.runner)["options"]))
            self.send("FESTIVE TEXT", who=0)
            self.assertIn("Tue 15 Dec", self.messages[-1]["text"]["body"])
            self.send(key="festive:resume:" + base.DAY, who=1)
            self.assertEqual(
                chat.chat_state(self.lead)["shown"][0], "festive:resume:2026-12-15"
            )
            self.send(key="festive:host:all", who=1)
            self.assertEqual(
                [
                    o["id"]
                    for o in chat.chat_state(self.lead)["response"]["data"]["options"]
                ],
                ["h:2026-12-15"],
            )
            self.send("HOST", who=2)
            self.assertEqual(
                chat.chat_state(self.cohost)["response"]["data"]["options"][0]["id"],
                "2026-12-15",
            )
            self.open_run()
            self.assertEqual(chat.chat_state(self.admin)["screen"], "ACTION")
        with patch.object(
            base.s, "now", return_value=base.datetime(2027, 1, 4, tzinfo=base.s.TZ)
        ):
            self.send("RUNS", who=0)
            self.assertIn("no upcoming", self.messages[-1]["text"]["body"])
            self.assertFalse(chat.chat_state(self.runner).get("shown"))

    def test_native_dashboard_and_weekly_shortcut(self):
        with patch.dict(os.environ, {"FESTIVE_WEEKLY_DIGEST_ENABLED": "true"}):
            self.send("FESTIVE ADMIN")
        rows = self.messages[-1]["interactive"]["action"]["sections"][0]["rows"]
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[0]["title"], "Ready for review")
        self.assertEqual(rows[-2]["id"], admin.PREFIX + "weekly")
        self.assertEqual(rows[-1]["id"], admin.PREFIX + "add")

    def test_text_empty_review_queue_and_return_home(self):
        self.send("FESTIVE ADMIN TEXT")
        self.assertIn("1. Ready for review", self.messages[-1]["text"]["body"])
        self.send("1")
        self.assertIn("You're all caught up", self.messages[-1]["text"]["body"])
        self.send("1")
        self.assertEqual(chat.chat_state(self.admin)["mode"], "admin_home")

    def test_readable_review_approval_and_next_review(self):
        self.call(base.s.book, self.lead, base.DAY, "LEAD")
        self.call(base.s.save_details, self.lead, base.DAY, base.DETAILS, True)
        self.send("FESTIVE ADMIN")
        self.send(key=admin.PREFIX + "queue:review")
        self.pick(base.DAY)
        text = chat.chat_state(self.admin)["response"]["data"]["summary"]
        self.assertIn("Start time: 06:00", text)
        self.assertNotIn('"meeting_point"', text)
        self.pick("APPROVE")
        self.assertIn(
            "become visible", chat.chat_state(self.admin)["response"]["data"]["summary"]
        )
        self.confirm()
        self.assertEqual(self.call(base.s.calendar)[0]["status"], "PUBLISHED")
        self.assertIn("Next review", str(self.messages[-1]))
        self.assertEqual(self.sql("SELECT * FROM submissions"), [])

    def test_name_search_assignment_confirm_and_back(self):
        self.open_run()
        self.pick("REASSIGN")
        self.send("Cohost")
        state = chat.chat_state(self.admin)
        target = next(k for k in state["shown"] if ":assign:" in k)
        self.assertNotIn(self.members[2]["phone"], str(self.messages[-1]))
        self.send(key=target)
        self.assertIn(
            "Cohost Test", chat.chat_state(self.admin)["response"]["data"]["summary"]
        )
        self.assertEqual(self.sql("SELECT * FROM festive_run_hosts"), [])
        self.confirm()
        self.assertEqual(
            self.sql("SELECT member_id FROM festive_run_hosts WHERE status='ACTIVE'")[
                0
            ]["member_id"],
            self.cohost,
        )

    def test_name_search_text_numbered_selection_and_back(self):
        self.send("FESTIVE ADMIN TEXT")
        self.send("2")
        self.pick(base.DAY)
        self.pick("REASSIGN")
        self.send("Cohost")
        self.send("1")
        self.assertEqual(chat.chat_state(self.admin)["screen"], "REVIEW")
        self.send("BACK")
        self.assertEqual(chat.chat_state(self.admin)["screen"], "ACTION")
        self.assertEqual(self.sql("SELECT * FROM festive_run_hosts"), [])

    def test_search_back_returns_to_run_without_reassignment(self):
        self.open_run()
        self.pick("REASSIGN")
        self.send("BACK")
        self.assertEqual(chat.chat_state(self.admin)["screen"], "ACTION")
        self.assertFalse(chat.chat_state(self.admin)["replacement_pending"])

    def test_search_does_not_swallow_runs_or_weekly_commands(self):
        self.open_run()
        self.pick("REASSIGN")
        self.send("RUNS")
        self.assertEqual(chat.chat_state(self.admin)["mode"], "calendar")

    def test_search_excludes_nonconsenting_and_treats_wildcards_literally(self):
        self.sql(
            "UPDATE members SET popia_acknowledged=FALSE WHERE id=%s", (self.cohost,)
        )
        self.open_run()
        self.pick("REASSIGN")
        self.send("Cohost")
        self.assertIn("No eligible member", self.messages[-1]["text"]["body"])
        self.send("%%")
        self.assertIn("No eligible member", self.messages[-1]["text"]["body"])

    def test_nonadmins_cannot_open_hub_search_or_use_forged_buttons(self):
        for text, key in [
            ("FESTIVE ADMIN", None),
            (None, admin.PREFIX + "queue:all"),
            (None, admin.PREFIX + "search"),
        ]:
            self.send(text, key, who=0)
            self.assertIn("administrator", self.messages[-1]["text"]["body"])
        self.assertEqual(self.sql("SELECT * FROM festive_run_sessions"), [])

    def test_stale_draft_is_not_approved_without_review(self):
        self.call(base.s.book, self.lead, base.DAY, "LEAD")
        self.call(base.s.save_details, self.lead, base.DAY, base.DETAILS, True)
        token, r = flow.create_session(self.admin, "ADMIN")
        r = self.step(token, r, choice=base.DAY)
        self.call(
            base.s.save_details,
            self.lead,
            base.DAY,
            {**base.DETAILS, "start_time": "07:00"},
            True,
        )
        r = self.step(token, r, choice="APPROVE")
        self.assertEqual(r["screen"], "ACTION")
        self.assertIn("changed", r["data"]["error"])
        self.assertEqual(self.call(base.s.calendar)[0]["status"], "PENDING_APPROVAL")

    def test_back_from_confirmation_refreshes_amended_draft(self):
        self.call(base.s.book, self.lead, base.DAY, "LEAD")
        self.call(base.s.save_details, self.lead, base.DAY, base.DETAILS, True)
        token, r = flow.create_session(self.admin, "ADMIN")
        r = self.step(token, r, choice=base.DAY)
        r = self.step(token, r, choice="APPROVE")
        self.call(
            base.s.save_details,
            self.lead,
            base.DAY,
            {**base.DETAILS, "start_time": "07:00"},
            True,
        )
        r = flow.exchange(
            {"flow_token": token, "action": "BACK", "screen": "REVIEW"}, self.admin
        )
        self.assertIn("07:00", r["data"]["summary"])
        r = self.step(token, r, choice="APPROVE")
        r = self.step(token, r, confirm=True)
        self.assertEqual(r["screen"], "DONE")
        self.assertEqual(
            self.call(base.s.calendar)[0]["published"]["start_time"], "07:00"
        )

    def test_old_review_buttons_cannot_confirm_new_session(self):
        self.open_run()
        self.pick("CANCEL")
        old = chat.callback_revision(chat.chat_state(self.admin))
        self.open_run()
        self.pick("CANCEL")
        self.send(key="festive:confirm:" + old)
        self.assertIn("old", self.messages[-1]["text"]["body"])
        self.assertEqual(self.call(base.s.calendar)[0]["status"], "OPEN")

    def test_same_lead_selection_keeps_existing_draft(self):
        self.call(base.s.book, self.lead, base.DAY, "LEAD")
        self.call(base.s.save_details, self.lead, base.DAY, base.DETAILS)
        token, r = flow.create_session(self.admin, "ADMIN")
        r = self.step(token, r, choice=base.DAY)
        r = self.step(token, r, choice="REASSIGN", replacement=self.lead)
        self.assertIn("already the lead", r["data"]["error"])
        self.assertEqual(
            self.sql("SELECT draft FROM festive_run_details")[0]["draft"][
                "meeting_point"
            ],
            base.DETAILS["meeting_point"],
        )

    def test_long_review_is_sent_in_full_and_menu_body_is_short(self):
        self.call(base.s.book, self.lead, base.DAY, "LEAD")
        details = {
            **base.DETAILS,
            "route_description": "r" * 600,
            "safety_notes": "s" * 480 + "LAST NOTE",
            "location_description": "l" * 300,
            "maps_url": "https://example.org/" + ("x" * 450),
            "route_url": "https://example.org/" + ("y" * 450),
        }
        self.call(base.s.save_details, self.lead, base.DAY, details, True)
        self.open_run()
        self.assertIn(
            "LAST NOTE",
            " ".join(m.get("text", {}).get("body", "") for m in self.messages),
        )
        self.assertLessEqual(
            len(self.messages[-1]["interactive"]["body"]["text"]), 1024
        )
        self.assertTrue(
            all(len(m.get("text", {}).get("body", "")) <= 4096 for m in self.messages)
        )

    def test_history_pages_keep_all_fourteen_dates(self):
        self.send("FESTIVE ADMIN")
        self.send(key=admin.PREFIX + "queue:all")
        first = chat.chat_state(self.admin)
        self.assertEqual(len(first["response"]["data"]["options"]), 14)
        self.assertLessEqual(len(first["shown"]), 10)
        self.send(key="festive:page:1")
        self.assertEqual(chat.chat_state(self.admin)["page"], 1)

    def test_member_search_pagination_and_search_again(self):
        for i in range(10):
            self.sql(
                "INSERT INTO members(phone,first_name,last_name,popia_acknowledged) VALUES (%s,%s,'Test',TRUE)",
                (f"279999910{i:02}", f"Volunteer {i}"),
            )
        self.open_run()
        self.pick("REASSIGN")
        self.send("Volunteer")
        state = chat.chat_state(self.admin)
        self.assertEqual(len(state["search_results"]), 9)
        self.assertLessEqual(len(state["shown"]), 10)
        self.send(key="festive:page:1")
        self.assertEqual(chat.chat_state(self.admin)["page"], 1)
        self.send(key=admin.PREFIX + "search")
        self.assertEqual(chat.chat_state(self.admin)["mode"], "admin_search")
        self.send("Volunteer 9")
        state = chat.chat_state(self.admin)
        self.assertEqual(len(state["search_results"]), 1)
        self.send(key=state["shown"][0])
        self.assertIn(
            "Volunteer 9", chat.chat_state(self.admin)["response"]["data"]["summary"]
        )

    def test_weekly_shortcut_and_return_to_captain_desk(self):
        from app.flows import festive_weekly_flow as weekly_ui

        with (
            patch.dict(os.environ, {"FESTIVE_WEEKLY_DIGEST_ENABLED": "true"}),
            patch.object(weekly_ui, "send", side_effect=self.messages.append),
        ):
            self.send("FESTIVE ADMIN")
            self.send(key=admin.PREFIX + "weekly")
            self.assertEqual(chat.chat_state(self.admin)["mode"], "weekly")
            self.assertIn("FESTIVE ADMIN", str(self.messages[-1]))
            self.send("FESTIVE ADMIN")
            self.assertEqual(chat.chat_state(self.admin)["mode"], "admin_home")

    def test_cancel_confirmation_distinguishes_closing_menu(self):
        self.open_run()
        self.pick("CANCEL")
        buttons = self.messages[-1]["interactive"]["action"]["buttons"]
        self.assertEqual(
            [b["reply"]["title"] for b in buttons],
            ["Cancel this run", "Back", "Close menu"],
        )

    def test_admin_edits_published_details_then_approves(self):
        self.published()
        self.open_run()
        self.pick("edit")
        self.send("start_time=06:30\nsave_mode=submit")
        self.assertEqual(
            self.call(base.s.calendar)[0]["published"]["start_time"], "06:00"
        )
        self.confirm()
        row = self.call(base.s.calendar, self.admin, admin=True)[0]
        self.assertEqual(row["draft"]["start_time"], "06:30")
        self.assertEqual(row["published"]["start_time"], "06:00")
        self.assertEqual(row["approval_status"], "PENDING")
        self.open_run()
        self.pick("APPROVE")
        self.confirm()
        self.assertEqual(
            self.call(base.s.calendar)[0]["published"]["start_time"], "06:30"
        )

    def test_admin_edit_permissions_and_stale_save(self):
        self.published()
        with self.assertRaises(base.s.FestiveError):
            self.call(
                base.s.save_details, self.runner, base.DAY, base.DETAILS, admin=True
            )
        self.open_run()
        self.pick("edit")
        self.send("start_time=06:30\nsave_mode=draft")
        self.call(
            base.s.save_details,
            self.lead,
            base.DAY,
            {**base.DETAILS, "start_time": "07:00"},
        )
        self.confirm()
        self.assertIn(
            "changed", chat.chat_state(self.admin)["response"]["data"]["error"]
        )
        row = self.call(base.s.calendar, self.admin, admin=True)[0]
        self.assertEqual(row["draft"]["start_time"], "07:00")
        self.assertEqual(row["published"]["start_time"], "06:00")

    def test_admin_edit_cancel_and_revoked_access_do_not_save(self):
        self.published()
        self.open_run()
        self.pick("edit")
        self.send("start_time=06:30\nsave_mode=draft")
        self.send("CANCEL")
        self.assertEqual(
            self.call(base.s.calendar, self.admin, admin=True)[0]["draft"][
                "start_time"
            ],
            "06:00",
        )
        self.open_run()
        self.pick("edit")
        self.send("start_time=06:30\nsave_mode=draft")
        with patch.object(base.s, "ADMIN_NUMBERS", frozenset()):
            self.confirm()
        self.assertEqual(
            self.call(base.s.calendar, self.admin, admin=True)[0]["draft"][
                "start_time"
            ],
            "06:00",
        )

    def test_guided_admin_multiple_fields_and_back(self):
        self.published()
        self.open_run()
        self.pick("edit")

        def choose(action):
            state = chat.chat_state(self.admin)
            self.send(key=next(k for k in state["shown"] if k.endswith(":" + action)))

        choose("start_time")
        self.assertIn("06:00", str(self.messages[-1]))
        self.send("25:99")
        self.assertIn("HH:MM", str(self.messages[-1]))
        self.send("06:45")
        choose("extras")
        choose("walkers_welcome")
        choose("no")
        choose("submit")
        self.send("BACK")
        choose("meeting_point")
        self.send("North gate")
        choose("submit")
        self.confirm()
        row = self.call(base.s.calendar, self.admin, admin=True)[0]
        self.assertEqual(row["draft"]["meeting_point"], "North gate")
        self.assertEqual(row["draft"]["start_time"], "06:45")
        self.assertFalse(row["draft"]["walkers_welcome"])
        self.assertEqual(row["published"]["start_time"], "06:00")
        self.assertEqual(row["approval_status"], "PENDING")

    def open_native_edit(self, admin=False):
        if admin:
            self.open_run()
            self.pick("edit")
        else:
            self.send("HOST", who=1)
            self.send(key="festive:resume:" + base.DAY, who=1)
        params = self.messages[-1]["interactive"]["action"]["parameters"]
        self.assertEqual(params["flow_id"], "edit-test")
        self.assertEqual(params["flow_action"], "navigate")
        launch = params["flow_action_payload"]
        self.assertEqual(launch["screen"], "DETAILS")
        self.assertEqual(
            set(launch["data"]),
            set(flow.DETAIL_FIELDS) | {"summary", "error", "revision", "save_mode"},
        )
        token = params["flow_token"]
        response = flow.exchange({"flow_token": token, "action": "INIT"})
        self.assertEqual(response["screen"], "DETAILS")
        self.assertEqual(launch["data"], response["data"])
        return token, launch

    @patch.dict(
        os.environ,
        {
            "FESTIVE_FLOWS_READY": "true",
            "FESTIVE_EDIT_FLOW_ID": "edit-test",
            "FESTIVE_FLOW_PRIVATE_KEY_PATH": "test",
        },
    )
    def test_recover_long_meeting_instructions_without_submitting(self):
        self.call(base.s.book, self.lead, base.DAY, "LEAD")
        for admin_role, n in ((False, 574), (True, 427)):
            token, r = self.open_native_edit(admin_role)
            self.assertEqual(r["data"]["location_description"], "")
            values = dict(
                base.DETAILS,
                location_description="A" * (n - 2) + "\nB",
                save_mode="submit",
            )
            with (
                patch.dict(base.s.TEXT_FIELDS, {"location_description": 300}),
                patch.object(
                    base.s,
                    "validate_details",
                    side_effect=base.s.FestiveError(
                        "Check location description (maximum 300 characters)."
                    ),
                ),
            ):
                failed = self.step(token, r, **values)
                self.assertEqual(failed["screen"], "DETAILS")
            token, r = self.open_native_edit(admin_role)
            self.assertEqual(
                r["data"]["location_description"], values["location_description"]
            )
            self.assertEqual(r["data"]["save_mode"], "draft")
            self.assertEqual(self.step(token, r, **values)["screen"], "REVIEW")
            self.assertFalse(self.sql("SELECT 1 FROM festive_run_details"))

    @patch.dict(
        os.environ,
        {
            "FESTIVE_FLOWS_READY": "true",
            "FESTIVE_HOST_FLOW_ID": "host-test",
            "FESTIVE_EDIT_FLOW_ID": "edit-test",
            "FESTIVE_FLOW_PRIVATE_KEY_PATH": "test",
        },
    )
    def test_native_review_private_until_confirmed(self):
        self.published()
        token, r = self.open_native_edit()
        edited = dict(base.DETAILS, start_time="08:15", save_mode="submit")
        review = self.step(token, r, **edited)
        self.assertEqual(review["screen"], "REVIEW")
        admin_token, admin_view = self.open_native_edit(True)
        self.assertEqual(admin_view["data"]["start_time"], "06:00")
        self.assertEqual(self.step(token, review, confirm=True)["screen"], "DONE")
        row = self.call(base.s.calendar, self.admin, admin=True)[0]
        self.assertEqual(row["approval_status"], "PENDING")
        self.assertEqual(row["published"]["start_time"], "06:00")
        with self.assertRaises(base.s.FestiveError):
            self.step(admin_token, admin_view, **edited)
        _, fresh = self.open_native_edit(True)
        self.assertEqual(fresh["data"]["start_time"], "08:15")

    @patch.dict(
        os.environ,
        {
            "FESTIVE_FLOWS_READY": "true",
            "FESTIVE_HOST_FLOW_ID": "host-test",
            "FESTIVE_EDIT_FLOW_ID": "edit-test",
            "FESTIVE_FLOW_PRIVATE_KEY_PATH": "test",
        },
    )
    def test_native_prefilled_host_and_admin(self):
        self.published()
        values = dict(
            base.DETAILS,
            title="Park run",
            route_url="https://example.org/route",
            pace_information="Social",
            coffee_arrangements="yes",
        )
        self.call(base.s.save_details, self.lead, base.DAY, values)
        for admin_role in (False, True):
            token, r = self.open_native_edit(admin_role)
            for k in flow.DETAIL_FIELDS:
                self.assertEqual(r["data"][k], values[k])
            r = flow.exchange({"flow_token": token, "action": "BACK"})
            self.assertEqual(r["screen"], "DETAILS")
            changed = dict(values, start_time="07:15" if admin_role else "06:15")
            r = self.step(token, r, **changed, save_mode="draft")
            self.assertEqual(r["screen"], "REVIEW")
            r = flow.exchange({"flow_token": token, "action": "BACK"})
            self.assertEqual(r["data"]["start_time"], changed["start_time"])
            token, r = self.open_native_edit(admin_role)
            self.assertEqual(r["data"]["start_time"], changed["start_time"])
            self.assertEqual(
                self.call(base.s.calendar, self.admin, admin=True)[0]["draft"][
                    "start_time"
                ],
                values["start_time"],
            )
            r = self.step(token, r, **changed, save_mode="draft")
            self.assertEqual(self.step(token, r, confirm=True)["screen"], "DONE")
            values = changed
            row = self.call(base.s.calendar, self.admin, admin=True)[0]
            self.assertEqual(row["draft"]["start_time"], values["start_time"])
            self.assertEqual(row["published"]["start_time"], "06:00")

    @patch.dict(
        os.environ,
        {
            "FESTIVE_FLOWS_READY": "true",
            "FESTIVE_HOST_FLOW_ID": "host-test",
            "FESTIVE_EDIT_FLOW_ID": "edit-test",
            "FESTIVE_FLOW_PRIVATE_KEY_PATH": "test",
        },
    )
    def test_native_edit_access_and_fallback(self):
        self.published()
        self.send("MY HOSTS", who=1)
        self.send("1", who=1)
        self.send("1", who=1)
        token = chat.chat_state(self.lead)["token"]
        self.assertEqual(self.messages[-1]["interactive"]["type"], "flow")
        with self.assertRaises(base.s.FestiveError):
            flow.exchange({"flow_token": token, "action": "INIT"}, self.cohost)
        self.send("FESTIVE SIMPLE", who=1)
        self.send("1", who=1)
        self.send("07:30", who=1)
        self.assertEqual(
            self.call(base.s.calendar, self.admin, admin=True)[0]["draft"][
                "start_time"
            ],
            "07:30",
        )
        admin_token, _ = self.open_native_edit(True)
        self.call(base.s.save_details, self.lead, base.DAY, base.DETAILS)
        with self.assertRaises(base.s.FestiveError):
            flow.exchange({"flow_token": admin_token, "action": "INIT"})

    def test_host_autosave_resume_and_submit_essentials(self):
        from app.flows import help_flow

        self.actions.resolve_menu_action = help_flow.resolve_menu_action

        def send(text):
            self.send(text, who=1)
            return chat.chat_state(self.lead)

        with patch.dict(
            os.environ,
            {
                "FESTIVE_FLOWS_READY": "true",
                "FESTIVE_HOST_FLOW_ID": "test",
                "FESTIVE_FLOW_PRIVATE_KEY_PATH": "test",
            },
        ):
            self.assertEqual(send("HOST")["screen"], "CHOOSE")
            send("1")
            self.assertIn("0 of 4", send("1")["body"])
            send("1")
            self.assertIn("HH:MM", send("25:50")["body"])
            self.assertIn("1 of 4", send("06:15")["body"])
            self.sql("UPDATE festive_run_sessions SET expires_at=now()")
            self.sql("DELETE FROM festive_chat_sessions")
            self.assertIn("1 of 4", send("HOST")["body"])
            send("FESTIVE SIMPLE")
            self.assertEqual(send("1")["editing"]["start_time"], "06:15")
            self.assertEqual(send("7")["screen"], "DETAILS")
            for text in ("2", "Main gate", "3", "5km", "4", "One park loop"):
                state = send(text)
            self.assertIn("4 of 4", state["body"])
            self.assertEqual(send("6"), {})
            send("HOST")
            send("FESTIVE SIMPLE")
            self.assertEqual(send("1")["editing"]["route_description"], "One park loop")
            self.assertEqual(send("7")["screen"], "REVIEW")
            self.assertEqual(send("1")["screen"], "DONE")
            send("HOST")
            self.assertIn("Awaiting approval", send("1")["body"])
            send("2")
            self.assertEqual(
                self.call(base.s.calendar, self.admin, admin=True)[0][
                    "approval_status"
                ],
                "PENDING",
            )
            self.call(base.s.admin_action, self.admin, base.DAY, "APPROVE")
            self.assertEqual(
                self.call(base.s.calendar)[0]["published"]["start_time"], "06:15"
            )

    def test_host_native_resume_and_optional_draft_protection(self):
        self.published()
        self.send("HOST", who=1)

        def tap(suffix):
            state = chat.chat_state(self.lead)
            self.send(
                key=next(k for k in state["shown"] if k.endswith(":" + suffix)), who=1
            )

        tap(base.DAY)
        tap("optional")
        tap("safety_notes")
        tap("clear")
        self.send("CANCEL", who=1)
        row = self.call(base.s.calendar, self.admin, admin=True)[0]
        self.assertEqual(row["draft"]["safety_notes"], "")
        self.assertEqual(row["published"]["safety_notes"], base.DETAILS["safety_notes"])
        self.send("HOST", who=1)
        tap("new")
        self.assertNotIn(
            base.DAY,
            [
                o["id"]
                for o in chat.chat_state(self.lead)["response"]["data"]["options"]
            ],
        )

    def test_host_cohost_has_no_resume_or_draft_access(self):
        self.published()
        self.call(base.s.book, self.cohost, base.DAY, "COHOST")
        self.send("HOST", who=2)
        state = chat.chat_state(self.cohost)
        self.assertIn("co-host", state["body"])
        self.assertEqual(state["shown"], ["festive:host:new", "festive:host:all"])
        self.send(key="festive:resume:" + base.DAY, who=2)
        self.assertNotIn("editing", chat.chat_state(self.cohost))

    def test_guided_lead_numbered_editor_with_flows_enabled(self):
        from app.flows import help_flow

        self.actions.resolve_menu_action = help_flow.resolve_menu_action
        self.published()
        with patch.dict(
            os.environ,
            {
                "FESTIVE_FLOWS_READY": "true",
                "FESTIVE_MANAGE_FLOW_ID": "test",
                "FESTIVE_FLOW_PRIVATE_KEY_PATH": "test",
            },
        ):
            self.send("MY HOSTS", who=1)
            self.assertEqual(chat.chat_state(self.lead)["screen"], "CHOOSE")
            self.send("FESTIVE TEXT", who=1)
            for reply in ("1", "1", "3", "5km, 12km", "6"):
                self.send(reply, who=1)
        row = self.call(base.s.calendar, self.admin, admin=True)[0]
        self.assertEqual(row["draft"]["distances"], ["5km", "12km"])
        self.assertEqual(row["approval_status"], "DRAFT")
        self.assertEqual(row["published"]["distances"], ["5km", "10km"])

    def test_guided_editor_rejects_stale_taps_and_cancel_discards(self):
        self.published()
        self.open_run()
        self.pick("edit")
        old = chat.chat_state(self.admin)["shown"][0]
        self.send(key=old)
        self.send("07:15")
        self.send(key=old)
        self.assertIn("old", str(self.messages[-1]))
        self.send("CANCEL")
        self.assertEqual(
            self.call(base.s.calendar, self.admin, admin=True)[0]["draft"][
                "start_time"
            ],
            "06:00",
        )
