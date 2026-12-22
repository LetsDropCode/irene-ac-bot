import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://localhost/test")
from app import whatsapp, webhook
from app.flows import member_forms
from app.flows.member_dispatch import handle_member_message
from app.flows.help_flow import resolve_interactive_action
from app.services.progress_formatter import format_progress


class MemberExperienceTests(unittest.TestCase):
    def test_registration_and_edit_offer_one_path_and_explicit_chat(self):
        actions = Mock()
        incomplete = dict(id=1, popia_acknowledged=True, first_name="Unknown", last_name="Member")
        member = dict(incomplete, first_name="Sam", last_name="Test", participation_type="RUNNER")
        with patch.object(member_forms, "offer", return_value=True) as offer:
            handle_member_message(actions, "123", "OK", "OK", None, None, None)
            offer.assert_called_once_with("123", "register")
            actions.send_text.assert_not_called()
            handle_member_message(actions, "123", "REGISTER CHAT", "register chat", None, "REGISTER_CHAT", incomplete)
            actions.send_text.assert_called_once()
            actions.save_onboarding_name_and_advance.assert_not_called()
            handle_member_message(actions, "123", "EDIT PROFILE", "edit profile", None, "EDIT_PROFILE", member)
            actions.send_profile_buttons.assert_not_called()
            handle_member_message(actions, "123", "EDIT CHAT", "edit chat", None, "EDIT_CHAT", member)
            actions.send_profile_buttons.assert_called_once()
            self.assertEqual(offer.call_count, 2)

    def test_club_hub_and_notifications(self):
        with patch.object(whatsapp, "_send") as send:
            def rows():
                return send.call_args.args[0]["interactive"]["action"]["sections"][0]["rows"]
            for enabled in (True, False):
                with patch("app.services.festive_config.enabled", return_value=enabled):
                    whatsapp.send_club_hub("123")
                ids = {r["id"] for r in rows()}
                self.assertEqual("club_runs" in ids, enabled)
                self.assertTrue({"menu_shop", "menu_news", "menu_league_standings"} <= ids)
            whatsapp.send_notification_settings("123", {"reminders_opt_in": True}, False)
            self.assertEqual([resolve_interactive_action(r["id"]) for r in rows()[:-1]],
                             ["REMINDERS_OFF", "MILESTONES_ON"])
            whatsapp.send_notification_settings("123", {"recaps_opt_in": True}, False)
            self.assertIn("pref_recaps_off", [r["id"] for r in rows()])
            self.assertTrue(all(len(r["title"]) <= 24 for r in rows()))

    def test_first_pb_is_one_celebration_with_navigation(self):
        with patch.object(whatsapp, "_send", return_value=True) as send, \
                patch.object(webhook, "get_user_profile", return_value={"total_runs": 1, "recent": []}), \
                patch.object(webhook, "get_runner_leaderboard", return_value=[]), \
                patch.object(webhook, "coach_for_result", return_value=None):
            webhook.send_post_confirm_messages("123", 1, "Sam",
                {"distance_text": "4", "time_text": "27:41", "seconds": 1661}, None)
            card = send.call_args.args[0]["interactive"]
            self.assertEqual(card["body"]["text"].count("first"), 1)
            self.assertEqual([b["reply"]["id"] for b in card["action"]["buttons"]], ["menu_progress", "back_menu"])

    def test_order_and_units(self):
        message = format_progress({}, {"pbs": [{"distance_text": d, "best_seconds": 1234} for d in ("8","4","6")],
            "recent": [{"event_date":"2026-12-01","distance_text":"4","time_text":"21:20","seconds":1280}]})
        self.assertLess(message.index("4 km"), message.index("6 km"))
        self.assertLess(message.index("6 km"), message.index("8 km"))
        self.assertIn("1 Dec 2026 · 4 km · 21:20", message)
