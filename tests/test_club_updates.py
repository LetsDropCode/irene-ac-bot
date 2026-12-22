import json
from datetime import date, datetime, timedelta
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from app import config, whatsapp
from app.services import club_updates as service, club_settings as settings
from app.flows import club_updates as flow
from app.flows.admin_dispatch import handle_admin_message
from app.services import submission_gate, engagement_service as engagement


class ClubUpdateTests(unittest.TestCase):
    def test_invalid_input_and_schedule_constraints(self):
        today = date(2027, 1, 4)
        with patch.object(service, "regular", return_value=dict(settings.LINKS, weekday="Tuesday",
                         opening="17:00", closing="22:00", deadline="13:00", reminder="11:00")):
            for kind, value, day in [
                ("cancel", "Past", "2027-01-01"), ("cancel", "Wrong day", "2027-01-06"),
                ("holiday", "21:00 07:00", "2027-01-07"), ("holiday", "29:15 33:15", "2027-01-05"),
                ("notice", "Old", "2027-01-03"), ("notice", "Blank", None),
                ("welcome", "https://untrusted.example", None), ("welcome", " ", None),
                ("targets", "1, 0, 3", None), ("targets", "5, 1", None), ("targets", "1,1", None),
            ]:
                with self.subTest(kind=kind, value=value), self.assertRaises(ValueError):
                    service.make(kind, value, day, today)
            self.assertEqual(service.make("welcome", "CLEAR", None, today)[2], {})
            self.assertEqual(service.make("notice", "CLEAR", "04/01/2027", today)[2], {})

    def test_consecutive_cancelled_weeks_pause_streak_without_bonus(self):
        history = [{"effective_monday": date(2027, 1, d), "special": True,
                    "settings": {"weekday": "Tuesday", "cancelled": True, "exception": "Cancelled",
                                 "opening": "17:00", "closing": "22:00", "deadline": "13:00", "reminder": "OFF"}}
                   for d in (4, 11)]
        with patch.object(settings, "versions", return_value=history):
            self.assertEqual(submission_gate.ensure_tt_open(datetime(2027, 1, 5, 18)), (False, "Cancelled"))
            self.assertIsNone(submission_gate.self_correctable_event_date(datetime(2027, 1, 6, 10)))
            stats = engagement.calculate_attendance_stats([date(2026, 12, 29), date(2027, 1, 19)], date(2027, 1, 20))
            self.assertEqual((stats["total"], stats["current_streak"], stats["longest_streak"]), (2, 2, 2))

    def test_admin_only_and_stale_tokens(self):
        actions = Mock()
        for key in ("update:cancel", "update:notice", "update:form", "update:yes:fake"):
            self.assertEqual(handle_admin_message(actions, "2701", None, None, {"id":key}, None, False)["status"],
                             "settings_forbidden")
        member = dict(id=1, popia_acknowledged=True, profile_state=service.PREFIX + json.dumps({
            "token":"new", "kind":"welcome", "expires":9999999999, "today":service.today().isoformat()}))
        with patch.object(config, "ADMIN_NUMBERS", {"2701"}), patch.object(service, "save") as save:
            for button in [{"id":"update:form","data":{"flow_token":"update.old"}}, {"id":"update:yes:old"}]:
                self.assertEqual(flow.handle(actions, "2701", member, None, button)["status"], "update_stale")
            save.assert_not_called()

    def test_bulletin_expiry_and_preserved_onboarding(self):
        day = date(2027, 1, 7)
        with patch.object(service, "latest", return_value={"text":"Race briefing", "until":day.isoformat()}):
            self.assertIn("Race briefing", service.bulletin(day))
            self.assertFalse(service.bulletin(day+timedelta(days=1)))
            with patch.object(whatsapp, "_send") as send:
                whatsapp.send_onboarding_actions("2701", private=True)
                text = send.call_args.args[0]["interactive"]["body"]["text"]
                for word in ("Race briefing", "private", "event code"):
                    self.assertIn(word, text)

    def test_form_schema_and_payload(self):
        screen = json.loads(Path("app/flows/assets/club_updates.json").read_text())["screens"][0]
        data = {k:v["__example__"] for k,v in screen["data"].items()}
        with patch.object(config, "WHATSAPP_CLUB_UPDATES_FLOW_ID", "123"), patch.object(whatsapp, "_send") as send:
            whatsapp.send_club_update_form("2701", "update.example", data, "Club Settings")
            params = send.call_args.args[0]["interactive"]["action"]["parameters"]
            self.assertEqual(params["flow_action_payload"], {"screen":screen["id"], "data":data})
            self.assertEqual(params["flow_token"], "update.example")

    def test_untouched_fields_and_prefilled_editor(self):
        assets = Path("app/flows/assets")
        original = json.loads((assets / "club_updates.json").read_text())
        blank = json.loads((assets / "club_updates_blank.json").read_text())
        screen = original["screens"][0]
        data = {k: v["__example__"] for k, v in screen["data"].items()}
        del screen["data"]["value"]
        form = screen["layout"]["children"][0]
        del form["init-values"]
        self.assertEqual(blank, original)
        self.assertTrue(next(c for c in form["children"] if c.get("name") == "value")["required"])
        with patch.object(config, "WHATSAPP_CLUB_UPDATES_FLOW_ID", "123"), patch.object(whatsapp, "_send") as send:
            for value, alternate, expected in [("", "456", "456"), ("  ", "456", "456"),
                                               ("1, 5", "456", "123"), ("Hi", "456", "123"), ("", "", "123")]:
                with self.subTest(value=value, alternate=alternate), patch.object(
                    config, "WHATSAPP_CLUB_UPDATES_BLANK_FLOW_ID", alternate
                ):
                    data["value"] = value
                    whatsapp.send_club_update_form("2701", "update.example", data, "Club Settings")
                    params = send.call_args.args[0]["interactive"]["action"]["parameters"]
                    self.assertEqual(params["flow_id"], expected)
                    payload = params["flow_action_payload"]["data"]
                    if expected == "456":
                        self.assertEqual(set(payload), set(screen["data"]))
                    else:
                        self.assertEqual(payload["value"], value)
                    self.assertEqual(data["value"], value)
