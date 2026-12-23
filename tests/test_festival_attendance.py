from datetime import timedelta
import unittest

from app.flows.festival_attendance import RACE, validate_time
from app.flows.festival_messages import due


class RaceDay(unittest.TestCase):
    def test_sast_boundaries(self):
        shift = {"report": "05:30"}
        for now in (RACE - timedelta(seconds=1), RACE + timedelta(days=1)):
            with self.assertRaises(ValueError):
                validate_time(False, "in", now, shift)
            validate_time(True, "absent", now, shift)
        validate_time(False, "in", RACE, shift)
        with self.assertRaises(ValueError):
            validate_time(False, "absent", RACE.replace(hour=5, minute=29), shift)
        validate_time(False, "absent", RACE.replace(hour=5, minute=30), shift)

    def test_reminders_skip_marked_duties(self):
        for attendance in ("Checked in", "No-show"):
            self.assertFalse(due({"attendance": attendance, "status": "Accepted"},
                                 {"report": "06:00", "enabled": True}, "Two hours",
                                 RACE.replace(hour=5)))
