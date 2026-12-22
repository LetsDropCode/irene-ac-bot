from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
from app.flows.webhook_dispatch import route_message


@patch.dict(os.environ, FESTIVAL_2027_COMMITTEE="27123456789")
class FestivalPreview(unittest.TestCase):
    def setUp(self):
        self.actions = Mock()
        self.actions.get_member.return_value = None
        self.actions.is_admin.return_value = False
        now = datetime(2027, 1, 1, tzinfo=timezone.utc)
        self.window = dict(instant=now, opens=now+timedelta(days=1),
                           closes=now+timedelta(days=2), revision=2)
        self.db = self.enterContext(patch("app.flows.festival_volunteers.get_cursor"))
        self.cur = self.db.return_value.__enter__.return_value
        self.cur.fetchone.return_value = self.window
        self.form = self.enterContext(patch("app.whatsapp.send_festival_form"))
        self.buttons = self.enterContext(patch("app.whatsapp.send_reply_buttons"))

    def send(self, text=None, button=None, sender="27123456789"):
        route_message(self.actions, sender, text, button)

    def test_rehearsal(self):
        self.send("VOLUNTEER TEST")
        token = self.form.call_args.args[1]
        reply = dict(id="festival27:form", data=dict(flow_token="festival27."+token, slots=["1"], roles=["3"]))
        self.send(button=reply)
        self.assertIn("Route marshal", self.buttons.call_args.args[1])
        yes, no = self.buttons.call_args.args[2]
        self.window["member_id"] = 4
        self.send(button=dict(id=yes[0]))
        self.assertIn("Test volunteer #4", self.buttons.call_args.args[1])
        self.send(button=dict(id=no[0]))
        self.assertIn("cancelled", self.actions.send_text.call_args.args[1])
        self.window["instant"] += timedelta(minutes=30)
        self.send(button=reply)
        self.assertIn("expired", self.actions.send_text.call_args.args[1])
        self.window["instant"] = self.window["opens"]
        self.send(button=dict(id=yes[0]))
        self.assertIn("only available", self.actions.send_text.call_args.args[1])
        for call in self.cur.execute.call_args_list:
            self.assertNotIn("festival_volunteers_2027", call.args[0])
        self.db.assert_called_with()

    def test_general_admin_denied(self):
        self.actions.is_admin.return_value = True
        for text, button in [("VOLUNTEER TEST", None), ("VOLUNTEER TEST 1 2", None),
                             (None, dict(id="festival27:test")),
                             (None, dict(id="festival27:form", data=dict(flow_token="festival27.test.2.1234567890"))),
                             (None, dict(id="festival27:test:YES:2.1234567890"))]:
            self.send(text, button, "27999999999")
            self.assertIn("reserved", self.actions.send_text.call_args.args[1])
        self.form.assert_not_called()
        self.buttons.assert_not_called()
        self.cur.execute.assert_not_called()
