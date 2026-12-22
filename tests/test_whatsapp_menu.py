import unittest
from unittest.mock import patch

from app import whatsapp


class WhatsAppMenuTests(unittest.TestCase):
    def test_repeated_menu_only_collapses_inside_same_reply(self):
        with patch("app.services.job_queue_service.enqueue_whatsapp_send", side_effect=[11, 12]) as enqueue:
            for message_id in ("first", "second"):
                with whatsapp.queue_inbound_replies(message_id) as jobs:
                    for _ in range(2):
                        whatsapp.send_main_menu_list("2771", member={"first_name": "Sam"})
                    self.assertEqual(len(jobs), 1)
        self.assertEqual(enqueue.call_count, 2)
        menu = enqueue.call_args.args[0]["interactive"]
        self.assertIn("Hi Sam", menu["body"]["text"])
        self.assertIn("NEWS", menu["footer"]["text"])

    def test_profile_overview_exposes_edit_progress_and_menu(self):
        with patch.object(whatsapp, "_send") as send:
            whatsapp.send_profile_buttons("2771", "Profile", overview=True)
        buttons = send.call_args.args[0]["interactive"]["action"]["buttons"]
        self.assertEqual([b["reply"]["id"] for b in buttons],
                         ["menu_edit_profile", "menu_progress", "back_menu"])

    def test_onboarding_confirmation_includes_sharing_choice_and_next_step(self):
        for private, phrase in [(True, "stay private"), (False, "public leaderboards")]:
            with patch.object(whatsapp, "_send") as send:
                whatsapp.send_onboarding_actions("2771", private=private)
            send.assert_called_once()
            body = send.call_args.args[0]["interactive"]["body"]["text"]
            self.assertIn(phrase, body)
            self.assertIn("event code", body)

    def test_admin_calendar_uses_published_flow_and_current_sa_date(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        with patch.object(whatsapp, "WHATSAPP_ADMIN_DATE_FLOW_ID", "12345"), patch.object(whatsapp, "_send", return_value=True) as send:
            self.assertTrue(whatsapp.send_admin_date_calendar("2771", "Test Member", "session-token"))
        payload = send.call_args.args[0]
        self.assertEqual(payload["interactive"]["type"], "flow")
        params = payload["interactive"]["action"]["parameters"]
        self.assertEqual(params["flow_id"], "12345")
        self.assertEqual(params["flow_token"], "session-token")
        self.assertEqual(params["flow_action_payload"], {
            "screen": "TT_DATE", "data": {"max_date": datetime.now(ZoneInfo("Africa/Johannesburg")).date().isoformat()},
        })

    def test_unconfigured_calendar_keeps_manual_entry_available(self):
        with patch.object(whatsapp, "WHATSAPP_ADMIN_DATE_FLOW_ID", ""), patch.object(whatsapp, "_send") as send:
            self.assertFalse(whatsapp.send_admin_date_calendar("2771", "Test Member", "session-token"))
        send.assert_not_called()

    def test_outside_webhook_send_is_still_queued(self):
        with patch("app.services.job_queue_service.enqueue_whatsapp_send", return_value=11) as enqueue, patch.object(
            whatsapp, "_send_direct"
        ) as direct:
            self.assertTrue(whatsapp.send_text("2771", "Campaign message"))

        self.assertIsNone(enqueue.call_args.kwargs["dedupe_key"])
        direct.assert_not_called()

    def test_webhook_replies_are_queued_with_stable_keys(self):
        with patch("app.services.job_queue_service.enqueue_whatsapp_send", side_effect=[11, 12]) as enqueue, patch.object(
            whatsapp, "_send_direct"
        ) as direct:
            with whatsapp.queue_inbound_replies("wamid.123") as job_ids:
                self.assertTrue(whatsapp.send_text("2771", "First"))
                self.assertTrue(whatsapp.send_text("2771", "Second"))

        self.assertEqual(job_ids, [11, 12])
        keys = [call.kwargs["dedupe_key"] for call in enqueue.call_args_list]
        self.assertTrue(keys[0].startswith("outbound:wamid.123:0:"))
        self.assertTrue(keys[1].startswith("outbound:wamid.123:1:"))
        direct.assert_not_called()

    def test_reply_collection_is_isolated_and_restores_outer_context(self):
        with patch("app.services.job_queue_service.enqueue_whatsapp_send", side_effect=[11, 12, 13, 14]):
            with whatsapp.queue_inbound_replies(None) as outer:
                whatsapp.send_text("2771", "First")
                with whatsapp.queue_inbound_replies("job:1") as inner:
                    whatsapp.send_text("2772", "Follow-up")
                whatsapp.send_text("2771", "Second")
            whatsapp.send_text("2773", "Campaign")
        self.assertEqual(outer, [11, 13])
        self.assertEqual(inner, [12])

    def test_failed_queue_write_does_not_advance_reply_sequence(self):
        with patch("app.services.job_queue_service.enqueue_whatsapp_send", side_effect=[RuntimeError("db down"), 11]) as enqueue:
            with whatsapp.queue_inbound_replies("wamid.123"):
                with self.assertRaises(RuntimeError):
                    whatsapp.send_text("2771", "First")
                self.assertTrue(whatsapp.send_text("2771", "First"))

        keys = [call.kwargs["dedupe_key"] for call in enqueue.call_args_list]
        self.assertEqual(keys[0], keys[1])
        self.assertTrue(keys[0].startswith("outbound:wamid.123:0:"))

    def test_main_menu_shows_only_hide_option_for_members_sharing_results(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            result = whatsapp.send_main_menu_list(
                "27999999999", member={"leaderboard_opt_out": False}
            )

        self.assertTrue(result)
        payload = send.call_args.args[0]
        interactive = payload["interactive"]
        rows = interactive["action"]["sections"][0]["rows"]
        row_ids = [row["id"] for row in rows]

        self.assertEqual(interactive["type"], "list")
        self.assertEqual(interactive["action"]["button"], "Open menu")
        self.assertEqual(interactive["header"]["text"], "🌳 Irene AC")
        self.assertIn("Serious about our frun", interactive["body"]["text"])
        self.assertIn("menu_submit", row_ids)
        self.assertIn("menu_season", row_ids)
        self.assertIn("menu_leaderboard", row_ids)
        self.assertIn("menu_club", row_ids)
        self.assertIn("menu_notifications", row_ids)
        self.assertNotIn("menu_overall_leaderboard", row_ids)
        self.assertIn("menu_opt_out", row_ids)
        self.assertNotIn("menu_opt_in", row_ids)
        sharing_row = next(row for row in rows if row["id"] == "menu_opt_out")
        self.assertEqual(sharing_row["title"], "Hide my results")
        self.assertEqual(sharing_row["description"], "Hide my results from public leaderboards.")
        self.assertNotIn("menu_edit_profile", row_ids)
        self.assertNotIn("admin_tt_code", row_ids)

    def test_main_menu_shows_only_show_option_for_members_hiding_results(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            whatsapp.send_main_menu_list(
                "27999999999", member={"leaderboard_opt_out": True}
            )

        rows = send.call_args.args[0]["interactive"]["action"]["sections"][0]["rows"]
        row_ids = [row["id"] for row in rows]

        self.assertIn("menu_opt_in", row_ids)
        self.assertNotIn("menu_opt_out", row_ids)
        sharing_row = next(row for row in rows if row["id"] == "menu_opt_in")
        self.assertEqual(sharing_row["title"], "Show my results")
        self.assertEqual(
            sharing_row["description"], "Show my results on public leaderboards again."
        )

    def test_leaderboard_menu_has_member_leaderboard_options(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            result = whatsapp.send_leaderboard_menu_list("27999999999")

        self.assertTrue(result)
        rows = send.call_args.args[0]["interactive"]["action"]["sections"][0]["rows"]
        row_ids = [row["id"] for row in rows]

        self.assertEqual(row_ids, [
            "leaderboard_tonight",
            "leaderboard_season",
            "leaderboard_overall",
            "leaderboard_my_ranking",
        ])
        interactive = send.call_args.args[0]["interactive"]
        self.assertEqual(interactive["header"]["text"], "🌳 Irene AC leaderboards")
        self.assertEqual(interactive["footer"]["text"], "Irene AC • Serious about our frun")

    def test_profile_actions_keep_edit_and_menu_controls_compact(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            whatsapp.send_profile_buttons("27999999999", "Profile body")

        buttons = send.call_args.args[0]["interactive"]["action"]["buttons"]
        self.assertEqual(
            [button["reply"]["id"] for button in buttons],
            ["edit_name", "edit_type", "back_menu"],
        )

    def test_admin_menu_includes_admin_rows(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            whatsapp.send_main_menu_list(
                "27722135094", admin=True, member={"leaderboard_opt_out": False}
            )

        rows = send.call_args.args[0]["interactive"]["action"]["sections"][0]["rows"]
        row_ids = [row["id"] for row in rows]

        self.assertIn("admin_menu", row_ids)
        self.assertIn("menu_history", row_ids)
        self.assertIn("menu_privacy", row_ids)
        self.assertLessEqual(len(rows), 10)
        self.assertNotIn("admin_tt_code", row_ids)

    def test_admin_lists_fit_cloud_api_and_route_every_row(self):
        from app.flows.help_flow import resolve_interactive_action
        for render in (whatsapp.send_admin_menu_list, whatsapp.send_admin_leaderboard_menu_list):
            with self.subTest(view=render.__name__), patch.object(whatsapp, "_send") as send:
                render("270001")
                action = send.call_args.args[0]["interactive"]["action"]
                self.assertLessEqual(len(action["button"]), 20)
                rows = [r for section in action["sections"] for r in section["rows"]]
                self.assertLessEqual(len(rows), 10)
                self.assertEqual(len(set(r["id"] for r in rows)), len(rows))
                for row in rows:
                    if row["id"] == "admin_recent_changes":
                        from unittest.mock import Mock
                        from app.flows import admin_workflow_flow as workflow
                        with patch.object(workflow, "show_changes") as show:
                            workflow.handle_admin_workflow(Mock(), "270001", None, row, None, {})
                            show.assert_called_once_with("270001", None)
                    else:
                        self.assertTrue(resolve_interactive_action(row["id"]), row["id"])
                    self.assertLessEqual(len(row["title"]), 24)
                    self.assertLessEqual(len(row.get("description", "")), 72)

    def test_admin_tools_menu_includes_operational_actions(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            result = whatsapp.send_admin_menu_list("27722135094")

        self.assertTrue(result)
        sections = send.call_args.args[0]["interactive"]["action"]["sections"]
        row_ids = [
            row["id"]
            for section in sections
            for row in section["rows"]
        ]

        self.assertIn("admin_tt_code", row_ids)
        self.assertIn("admin_tt_status", row_ids)
        self.assertIn("admin_pending", row_ids)
        self.assertIn("admin_recent_changes", row_ids)
        self.assertIn("admin_find", row_ids)
        self.assertIn("admin_correct", row_ids)
        self.assertIn("admin_jobs_status", row_ids)
        self.assertIn("admin_jobs_failed", row_ids)
        self.assertIn("admin_jobs_retry", row_ids)
        self.assertIn("admin_leaderboards", row_ids)
        self.assertEqual(len(row_ids), 10)
        self.assertEqual(
            [section["title"] for section in sections],
            ["Tonight", "Members", "System", "Leaderboards"],
        )

    def test_admin_leaderboard_submenu_includes_date_range_view(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            result = whatsapp.send_admin_leaderboard_menu_list("27722135094")

        self.assertTrue(result)
        rows = send.call_args.args[0]["interactive"]["action"]["sections"][0]["rows"]
        self.assertEqual(
            [row["id"] for row in rows],
            [
                "admin_tonight_leaderboard",
                "admin_overall_leaderboard",
                "admin_date_range_leaderboard",
            ],
        )

    def test_admin_pending_actions_has_follow_up_buttons(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            result = whatsapp.send_admin_pending_actions("27722135094", "Pending body")

        self.assertTrue(result)
        buttons = send.call_args.args[0]["interactive"]["action"]["buttons"]
        button_ids = [button["reply"]["id"] for button in buttons]

        self.assertEqual(button_ids, [
            "admin_recover_tonight",
            "admin_tt_status",
            "admin_menu",
        ])

    def test_admin_member_center_has_member_action_buttons(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            result = whatsapp.send_admin_member_center_buttons("27722135094", "Member body")

        self.assertTrue(result)
        buttons = send.call_args.args[0]["interactive"]["action"]["buttons"]
        button_ids = [button["reply"]["id"] for button in buttons]

        self.assertEqual(button_ids, [
            "admin_member_history",
            "admin_member_correct",
            "admin_add_tt",
        ])

    def test_confirm_buttons_include_pace_and_clear_action_copy(self):
        with patch.object(whatsapp, "_send", return_value=True) as send:
            whatsapp.send_confirm_buttons("27999999999", "4", "27:41")

        body = send.call_args.args[0]["interactive"]["body"]["text"]
        self.assertIn("Ready to save this TT result?", body)
        self.assertIn("Distance: 4 km", body)
        self.assertIn("Time: 27:41", body)
        self.assertIn("Pace: 6:55/km", body)
        self.assertIn("Confirm to lock it in", body)


if __name__ == "__main__":
    unittest.main()
