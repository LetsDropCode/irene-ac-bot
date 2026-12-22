import os
import time
import unittest
from unittest.mock import MagicMock, patch

from fastapi import BackgroundTasks

from app import webhook, whatsapp
from app.whatsapp_identity import observed_id


class WhatsAppV27(unittest.TestCase):
    @patch.object(whatsapp, "_send")
    def test_year_picker_keeps_every_season_within_list_limits(self, send):
        years = list(range(2026, 2001, -1))
        selected = []
        for offset in (0, 9, 18):
            whatsapp.send_history_years("270001", years, offset)
            rows = send.call_args.args[0]["interactive"]["action"]["sections"][0]["rows"]
            self.assertLessEqual(len(rows), 10)
            if offset < 18:
                self.assertEqual(rows[-1]["id"], f"history_older_{offset + 9}")
            selected.extend(int(row["title"]) for row in rows if row["id"].startswith("history_year_"))
        self.assertEqual(selected, years)

    @patch.object(whatsapp, "PHONE_NUMBER_ID", "123")
    @patch.object(whatsapp, "WHATSAPP_TOKEN", "dummy")
    @patch("app.whatsapp.requests.post")
    def test_feedback(self, post):
        now = str(int(time.time()))
        post.return_value.status_code = 200
        with patch.dict(os.environ, WHATSAPP_TYPING_ENABLED="true"):
            whatsapp.acknowledge_inbound("wamid.1", now)
        self.assertEqual(post.call_args.args[0], "https://graph.facebook.com/v27.0/123/messages")
        self.assertEqual(post.call_args.kwargs["json"], {
            "messaging_product": "whatsapp", "status": "read",
            "message_id": "wamid.1", "typing_indicator": {"type": "text"},
        })
        with patch.dict(os.environ, WHATSAPP_TYPING_ENABLED="false"):
            whatsapp.acknowledge_inbound("wamid.2", now)
            self.assertNotIn("typing_indicator", post.call_args.kwargs["json"])
        post.side_effect = TimeoutError()
        whatsapp.acknowledge_inbound("wamid.3", now)
        whatsapp.acknowledge_inbound("wamid.4", "1")
        whatsapp.acknowledge_inbound("wamid.4", None)
        whatsapp.acknowledge_inbound("fake", now)
        self.assertEqual(post.call_count, 3)

    def test_contact_matching(self):
        message = {"from": "270001"}
        value = {"contacts": [{"wa_id": "270002", "user_id": "ZA.b"},
                              {"wa_id": "270001", "profile": {"username": "admin"}}]}
        self.assertIsNone(observed_id(value, message))
        value["contacts"][1]["user_id"] = "ZA.a"
        self.assertEqual(observed_id(value, message), "ZA.a")
        message["from_user_id"] = "ZA.b"
        self.assertIsNone(observed_id(value, message))

    @patch.dict(os.environ, WHATSAPP_READ_RECEIPTS_ENABLED="true")
    @patch.object(webhook, "PHONE_NUMBER_ID", "123")
    @patch.object(webhook, "mark_inbound_message_processed")
    @patch.object(webhook, "_process_webhook_message", return_value={"status": "ok"})
    @patch.object(webhook, "register_inbound_message", side_effect=[True, False])
    @patch.object(webhook, "get_cursor", new=MagicMock())
    def test_verified_dispatch(self, register, route, mark):
        msg = {"from": "270001", "from_user_id": "ZA.member", "type": "text",
               "text": {"body": "menu"}, "id": "wamid.1", "timestamp": "1234"}
        value = {"metadata": {"phone_number_id": "123"}, "messages": [msg]}
        payload = {"entry": [{"changes": [{"value": value}]}]}
        def dispatch():
            tasks = BackgroundTasks()
            webhook.process_webhook_payload(payload, tasks, verified=True)
            return tasks.tasks
        tasks = dispatch()
        self.assertEqual(tasks[0].func, whatsapp.acknowledge_inbound)
        self.assertEqual(tasks[1].args, ("270001", "ZA.member"))
        self.assertFalse(dispatch())
        msg["from"] = "ZA.member"
        self.assertFalse(dispatch())
        del msg["from"]
        self.assertFalse(dispatch())
        value.clear()
        self.assertFalse(dispatch())
        route.assert_called_once()
        mark.assert_called_once()
