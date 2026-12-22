from datetime import datetime, timedelta
import unittest

from app.flows.festival_messages import due
from app.flows.festival_window import TZ


class ReminderTiming(unittest.TestCase):
    def test_reporting_windows(self):
        at = datetime(2027, 3, 22, 6, tzinfo=TZ)
        shift = {"enabled": True, "report": "06:00"}
        offer = {"status": "Accepted", "changed": at - timedelta(days=2)}
        for hours, expected in [(25, []), (24, ["Day before"]), (3, ["Day before"]),
                                (2, ["Two hours"]), (1, ["Two hours"]), (0, [])]:
            now = at - timedelta(hours=hours)
            self.assertEqual([rule for rule in ("Pending", "Day before", "Two hours")
                              if due(offer, shift, rule, now)], expected)
        offer["status"] = "Pending"
        self.assertFalse(due(offer, shift, "Pending", at - timedelta(hours=25)))
        self.assertTrue(due(offer, shift, "Pending", at - timedelta(hours=24)))
        self.assertFalse(due(offer, shift, "Pending", at))
        shift["enabled"] = False
        self.assertFalse(due(offer, shift, "Pending", at - timedelta(hours=1)))
