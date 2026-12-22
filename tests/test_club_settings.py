import json
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from app import whatsapp, config
from app.services import club_settings as service, submission_gate as gate
from app.services.incomplete_reminder_service import _reminder_window
from app.services.tt_status_service import latest_tt_date
from app.services.engagement_service import calculate_attendance_stats

PLAN = dict(service.LINKS, weekday="Thursday", opening="16:00", closing="21:30",
            deadline="12:30", reminder="10:30")


class ClubSettingsTests(unittest.TestCase):
    def test_invalid_combinations(self):
        for updates in [dict(weekday="Tomorrow"), dict(opening="7:00"), dict(closing="16:00"),
                        dict(deadline="24:00"), dict(reminder="12:30"), dict(reminder="12:31"),
                        dict(league="http://iac-league-web.onrender.com"),
                        dict(shop="https://store126837536.shop.netcash.co.za@evil.example"),
                        dict(shop=service.LINKS["shop"]+"?redirect=https://evil.example"),
                        dict(league=service.LINKS["league"]+".evil.example"), dict(league=None)]:
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                service.validate(dict(PLAN, **updates))
        self.assertEqual(service.validate(PLAN), PLAN)

    def test_date_boundaries_and_streaks(self):
        with patch.object(service, "versions", return_value=[
            {"effective_monday": date(2027, 1, 4), "settings": PLAN}
        ]):
            event = date(2027, 1, 7)
            for h, m, allowed in [(15, 59, False), (16, 0, True), (21, 30, True), (21, 31, False)]:
                self.assertEqual(gate.ensure_tt_open(datetime(2027, 1, 7, h, m))[0], allowed)
            for h, m, allowed, remind in [(10, 29, True, False), (10, 30, True, True),
                                          (12, 30, True, False), (12, 31, False, False)]:
                now = datetime(2027, 1, 8, h, m)
                self.assertEqual(gate.ensure_tt_open(now, submission_event_date=event)[0], allowed)
                self.assertEqual(_reminder_window(now), remind)
                self.assertEqual(gate.self_correctable_event_date(now), event)
            prior = date(2026, 12, 29)
            self.assertEqual(latest_tt_date(date(2027, 1, 6)), prior)
            self.assertEqual(latest_tt_date(event), event)
            stats = calculate_attendance_stats([prior, event], event)
            self.assertEqual(stats["current_streak"], 2)
            self.assertEqual(stats["longest_streak"], 2)
        with patch.object(service, "scheduled", return_value=dict(PLAN, reminder="OFF")):
            self.assertFalse(_reminder_window(datetime(2027, 1, 8, 11)))

    def test_form_matches_payload(self):
        screen = json.loads(Path("app/flows/assets/club_settings.json").read_text())["screens"][0]
        form = screen["layout"]["children"][0]
        self.assertEqual(set(PLAN), set(form["init-values"]))
        self.assertEqual(set(PLAN), set(form["children"][-1]["on-click-action"]["payload"]))
        with patch.object(config, "WHATSAPP_CLUB_SETTINGS_FLOW_ID", "123"), patch.object(whatsapp, "_send") as send:
            whatsapp.send_club_settings_form("27001", "club.test", PLAN, "Settings")
            p = send.call_args.args[0]["interactive"]["action"]["parameters"]
            self.assertEqual(p["flow_action_payload"], {"screen": screen["id"], "data": PLAN})
            self.assertEqual(p["flow_token"], "club.test")

    def test_sunday_late_window_survives_new_monday_schedule(self):
        sunday = date(2027, 1, 31)
        monday = date(2027, 2, 1)
        with patch.object(service, "versions", return_value=[
                {"effective_monday": monday, "settings": dict(PLAN, weekday="Monday", opening="18:00")},
                {"effective_monday": date(2027, 1, 25), "settings": dict(PLAN, weekday="Sunday", deadline="16:00")}]):
            morning = datetime(2027, 2, 1, 14)
            evening = datetime(2027, 2, 1, 18)
            self.assertEqual(gate.self_correctable_event_date(morning), sunday)
            self.assertTrue(gate.ensure_tt_open(morning, submission_event_date=sunday)[0])
            self.assertFalse(service.reporting_ready(morning))
            self.assertTrue(service.reporting_ready(evening))
            self.assertEqual(gate.self_correctable_event_date(evening), monday)
            self.assertTrue(gate.ensure_tt_open(evening)[0])
            self.assertFalse(gate.ensure_tt_open(evening, submission_event_date=sunday)[0])
            with self.assertRaises(ValueError):
                service.check_transition(dict(PLAN, weekday="Monday"), sunday)

    def test_non_admin_cannot_use_settings(self):
        from unittest.mock import Mock
        from app.flows.admin_dispatch import handle_admin_message
        for key in ["club_settings", "club_form", "club_apply:test", "club_restore"]:
            actions = Mock()
            result = handle_admin_message(actions, "2701", None, None, {"id": key}, None, False)
            self.assertEqual(result["status"], "settings_forbidden")
            actions.set_profile_state.assert_not_called()
