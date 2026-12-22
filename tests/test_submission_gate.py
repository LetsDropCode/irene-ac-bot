import unittest
from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from app.services import submission_gate

SA_TZ = ZoneInfo("Africa/Johannesburg")


class SubmissionGateTests(unittest.TestCase):
    def test_default_gate_blocks_before_open_time(self):
        with patch.object(submission_gate, "_get_event_config", return_value=None):
            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 6, 16, 16, 59, tzinfo=SA_TZ)
            )

        self.assertFalse(allowed)
        self.assertEqual(reason, "⏱ Submissions open at *17:00*.")

    def test_default_gate_allows_tuesday_during_window(self):
        with patch.object(submission_gate, "_get_event_config", return_value=None):
            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 6, 16, 18, 0, tzinfo=SA_TZ)
            )

        self.assertTrue(allowed)
        self.assertIsNone(reason)

    def test_default_gate_blocks_after_close_time(self):
        with patch.object(submission_gate, "_get_event_config", return_value=None):
            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 6, 16, 22, 1, tzinfo=SA_TZ)
            )

        self.assertFalse(allowed)
        self.assertEqual(reason, "⏱ Submissions close at *22:00*.")

    def test_default_gate_blocks_wrong_day(self):
        with patch.object(submission_gate, "_get_event_config", return_value=None):
            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 6, 17, 18, 0, tzinfo=SA_TZ)
            )

        self.assertFalse(allowed)
        self.assertEqual(reason, "⛔ Time Trials only happen on *Tuesdays*.")

    def test_verified_tuesday_submission_can_be_finished_before_wednesday_deadline(self):
        with patch.object(submission_gate, "_get_event_config", return_value=None):
            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 9, 2, 12, 59, tzinfo=SA_TZ),
                submission_event_date=date(2026, 9, 1),
            )

        self.assertTrue(allowed)
        self.assertIsNone(reason)

    def test_verified_tuesday_submission_closes_after_wednesday_deadline(self):
        with patch.object(submission_gate, "_get_event_config", return_value=None):
            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 9, 2, 13, 1, tzinfo=SA_TZ),
                submission_event_date=date(2026, 9, 1),
            )

        self.assertFalse(allowed)
        self.assertEqual(reason, "⛔ The deadline for the 1 September TT was *13:00* today.")

    def test_self_correctable_event_date_selects_only_tuesday_or_its_recovery_day(self):
        with patch.object(submission_gate, "_get_event_config", return_value=None):
            self.assertEqual(
                submission_gate.self_correctable_event_date(
                    now=datetime(2026, 9, 8, 18, 0, tzinfo=SA_TZ)
                ),
                date(2026, 9, 8),
            )
            self.assertEqual(
                submission_gate.self_correctable_event_date(
                    now=datetime(2026, 9, 9, 8, 0, tzinfo=SA_TZ)
                ),
                date(2026, 9, 8),
            )
            self.assertIsNone(
                submission_gate.self_correctable_event_date(
                    now=datetime(2026, 9, 10, 8, 0, tzinfo=SA_TZ)
                )
            )

    def test_custom_schedule_exact_boundaries_and_recovery(self):
        config = {"day_of_week": 1, "open_time": "18:15:00", "close_time": "20:45:00"}
        with patch.object(submission_gate, "_get_event_config", return_value=config):
            for hour, minute, second, expected in [
                (18, 14, 59, False), (18, 15, 0, True), (20, 45, 0, True), (20, 45, 1, False)
            ]:
                with self.subTest(hour=hour, minute=minute, second=second):
                    now = datetime(2026, 6, 16, hour, minute, second, tzinfo=SA_TZ)
                    self.assertEqual(submission_gate.ensure_tt_open(now)[0], expected)
                    self.assertEqual(submission_gate.ensure_tt_open(now.astimezone(ZoneInfo("UTC")))[0], expected)
            for second, expected in [(0, True), (1, False)]:
                now = datetime(2026, 6, 17, 13, 0, second, tzinfo=SA_TZ)
                self.assertFalse(submission_gate.ensure_tt_open(now)[0])
                self.assertEqual(submission_gate.ensure_tt_open(
                    now, submission_event_date=date(2026, 6, 16))[0], expected)

    def test_wrong_day_message_uses_configured_weekday(self):
        with patch.object(submission_gate, "_get_event_config", return_value={"day_of_week": 2}):
            self.assertIn("Wednesdays", submission_gate.ensure_tt_open(datetime(2026, 6, 16, 18))[1])

    def test_gate_uses_database_event_config(self):
        config = {
            "day_of_week": 2,
            "open_time": "18:30",
            "close_time": "20:00",
        }

        with patch.object(submission_gate, "_get_event_config", return_value=config):
            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 6, 17, 18, 29, tzinfo=SA_TZ)
            )
            self.assertFalse(allowed)
            self.assertEqual(reason, "⏱ Submissions open at *18:30*.")

            allowed, reason = submission_gate.ensure_tt_open(
                now=datetime(2026, 6, 17, 18, 30, tzinfo=SA_TZ)
            )
            self.assertTrue(allowed)
            self.assertIsNone(reason)


if __name__ == "__main__":
    unittest.main()
