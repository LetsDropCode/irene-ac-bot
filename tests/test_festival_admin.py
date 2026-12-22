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
            for text, button in [("volunteer admin", None), ("VOLUNTEER CLOSE", None), ("VOLUNTEER ADMIN TEST", None),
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
