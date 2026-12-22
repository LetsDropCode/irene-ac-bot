import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
from app.flows.webhook_dispatch import route_message


class FestivalAdmin(unittest.TestCase):
    @patch.dict(os.environ, FESTIVAL_2027_COMMITTEE="")
    def test_private_roster(self):
        actions = Mock()
        actions.is_admin.return_value = True
        with patch("app.flows.festival_admin.get_cursor") as db:
            for text, button in [("volunteer admin", None), ("VOLUNTEER CLOSE", None), ("VOLUNTEER TEST SHIFT", None),
                                 ("VOLUNTEER SHIFT", None), ("VOLUNTEER ADMIN TEST", None),
                                 (None, {"id":"duty27:test:save:1:1:1:2"}), (None, {"id": "duty27:save:1:1:1:2"})]:
                result = route_message(actions, "2712345", text, button)
                self.assertEqual(result["status"], "festival_admin_denied")
            db.assert_not_called()

    @patch.dict(os.environ, FESTIVAL_2027_COMMITTEE="+2712345")
    def test_admin_text_and_menu(self):
        actions = Mock()
        actions.is_admin.return_value = False
        with patch("app.flows.festival_admin.get_cursor") as db, patch(
                "app.whatsapp.send_admin_workflow_list") as send:
            db.return_value.__enter__.return_value.fetchone.return_value = dict(total=10, waiting=3, opens=None, closes=None)
            for text, button in [("volunteer admin", None), (None, {"id": "duty27:home"})]:
                result = route_message(actions, "2712345", text, button)
                self.assertEqual(result["status"], "festival_admin")
                self.assertIn("7 assigned", send.call_args.args[1])

    @patch.dict(os.environ, FESTIVAL_2027_COMMITTEE="2712345")
    def test_practice_setup_routing(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        actions = Mock()
        actions.is_admin.return_value = False
        with patch("app.flows.festival_admin.get_cursor") as db, patch(
                "app.whatsapp.send_admin_workflow_list") as send:
            cur = db.return_value.__enter__.return_value
            cur.fetchone.return_value = dict(instant=now, opens=now+timedelta(days=1),
                                              closes=now+timedelta(days=2), revision=1, shifts={})
            cur.fetchall.return_value = []
            route_message(actions, "2712345", "volunteer test shift NEW 2 3 05:00 05:30 09:00 4 "
                          "| East marshals | Gate B | 2712345 | Direct runners", None)
            self.assertIn("TEST", send.call_args.args[1])
            self.assertIn("Gate B", send.call_args.args[1])
            for key, _, _ in send.call_args.args[2]:
                self.assertTrue(key.startswith("duty27:test:"))
            route_message(actions, "2712345", "volunteer shift", None)
            self.assertIn("OFFICIAL", send.call_args.args[1])

    @patch.dict(os.environ, FESTIVAL_2027_COMMITTEE="2712345")
    def test_dashboard_commands(self):
        actions = Mock()
        actions.is_admin.return_value = False
        with patch("app.flows.festival_admin.get_cursor"), patch(
                "app.flows.festival_admin.practice_screen", return_value=("Result", [])) as practice:
            for cmd, key in [("status","status"), ("vacancies","gaps:0"), ("find Alex","find")]:
                raw = "volunteer test " + cmd
                route_message(actions,"2712345",raw,None)
                self.assertEqual(practice.call_args.args[1:],(key,"2712345",raw))
        actions.is_admin.return_value = True
        for cmd in ["VOLUNTEER WEB","VOLUNTEER TEST WEB","VOLUNTEER STATUS","VOLUNTEER FIND Alex"]:
            self.assertTrue(route_message(actions,"2712346",cmd,None)["status"].endswith("denied"))
