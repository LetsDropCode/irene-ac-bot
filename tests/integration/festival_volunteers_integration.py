import os
import unittest

import psycopg2
from psycopg2.extras import RealDictCursor

from app.flows.festival_volunteers import process
from app.migrations.versions import v20261222_festival_volunteers, v20261222_festival_duties
from app.flows.festival_admin import screen, practice_screen
from app.flows import festival_preview
from app.migrations.versions import v20261222_festival_practice
from unittest.mock import patch
from app.flows.festival_window import manage


@unittest.skipUnless(os.getenv("INTEGRATION_DATABASE_URL"), "requires test database")
class FestivalSignup(unittest.TestCase):
    def test_signup(self):
        conn = psycopg2.connect(os.environ["INTEGRATION_DATABASE_URL"], cursor_factory=RealDictCursor)
        self.addCleanup(conn.close)
        cur = conn.cursor()
        cur.execute("""CREATE SCHEMA festival_test; SET LOCAL search_path TO festival_test;
                       CREATE TABLE members(id int PRIMARY KEY, popia_acknowledged boolean,
                         first_name text DEFAULT 'Irene', last_name text DEFAULT 'Test', phone text DEFAULT '123');
                       INSERT INTO members VALUES (1,true),(2,true)""")
        v20261222_festival_volunteers.upgrade(cur)

        v20261222_festival_duties.upgrade(cur)
        v20261222_festival_practice.upgrade(cur)

        def send(text="", button=None, mid=1):
            return process(cur, mid, text, button)

        self.assertIn("closed", send("VOLUNTEER")[0])
        self.assertIn("closed", send("VOLUNTEER 1 2")[0])

        def change(command):
            _, rows = manage(cur, "home", command)
            key = rows[0][0].removeprefix("duty27:")
            self.assertIn("Saved", manage(cur, key, "")[0])
            self.assertIn("changed", manage(cur, key, "")[0])

        schedule = "VOLUNTEER WINDOW 2020-01-01 00:00 2027-03-22 23:59"
        change(schedule)
        _, token = send("VOLUNTEER")
        form = dict(id="festival27:form", data=dict(flow_token="festival27."+token,
                                                  slots=["1","2"], roles=["3","4"]))
        self.assertIn("expired", send(button=form, mid=2)[0])
        _, buttons = send(button=form)
        yes = dict(id=buttons[0][0])
        self.assertIn("No confirmed", send("MY VOLUNTEER")[0])
        self.assertIn("Signup confirmed", send(button=yes)[0])
        self.assertIn("expired", send(button=yes)[0])
        self.assertIn("valid number", send("VOLUNTEER 1 9")[0])
        _, buttons = send("VOLUNTEER 3 5")
        send(button=dict(id=buttons[1][0]))
        self.assertIn("Route marshal", send("MY VOLUNTEER")[0])
        def choose(key, label):
            _, rows = screen(cur, key)
            return next(k.removeprefix("duty27:") for k, title, _ in rows if title == label)

        self.assertIn("1 unassigned", screen(cur, "home")[0])
        view = choose("waiting:0", "Irene Test")
        slot = choose(view, "During the race")
        preview = choose(slot, "Route marshal")
        save = choose(preview, "Confirm change")
        self.assertIn("No duties", send("MY DUTY")[0])
        self.assertIn("Updated", screen(cur, save)[0])
        self.assertIn("changed", screen(cur, save)[0])
        self.assertIn("During the race: Route marshal", send("MY DUTY")[0])
        self.assertIn("1 assigned", screen(cur, "home")[0])
        self.assertIn("No volunteers", screen(cur, "waiting:0")[0])
        self.assertIn("changed", screen(cur, "slot:1:1:3")[0])

        def assign(slot, role):
            preview = choose(choose(view, slot), role)
            return screen(cur, choose(preview, "Confirm change"))[0]

        self.assertIn("Water point", assign("During the race", "Water point"))
        self.assertIn("No duties", assign("During the race", "Remove duty"))
        assign("Before the race", "Parking")
        assign("During the race", "Water point")
        _, buttons = send("VOLUNTEER 2 4")
        send(button=dict(id=buttons[0][0]))
        self.assertNotIn("Parking", send("MY DUTY")[0])
        self.assertIn("During the race: Water point", send("MY DUTY")[0])
        cur.execute("""INSERT INTO members(id,popia_acknowledged) SELECT n,true FROM generate_series(3,18) n;
                       INSERT INTO festival_volunteers_2027(member_id,confirmed)
                       SELECT id, (SELECT confirmed FROM festival_volunteers_2027 WHERE member_id=1)
                       FROM members WHERE id>2""")
        page = choose("all:0", "Next page")
        self.assertEqual(len(screen(cur, page)[1]), 10)
        self.assertEqual(choose(page, "Previous page"), "all:0")
        _, pending = send("VOLUNTEER 1 1")
        change("VOLUNTEER CLOSE")
        self.assertIn("closed", send(button=dict(id=pending[0][0]))[0])
        self.assertIn("Water point", send("MY DUTY")[0])
        cur.execute("SELECT * FROM festival_volunteers_2027 ORDER BY member_id")
        before = cur.fetchall()
        change("VOLUNTEER WINDOW 2027-02-08 08:00 2027-03-21 17:00")
        with patch.dict(os.environ, FESTIVAL_2027_COMMITTEE="27123456789"):
            _, choices = festival_preview.process(cur, "27123456789", "VOLUNTEER TEST 1 2", None)
            confirm = dict(id=choices[0][0])
            self.assertIn("#4", festival_preview.process(cur, "27123456789", "", confirm)[0])
            self.assertIn("expired", festival_preview.process(cur, "27123456789", "", confirm)[0])

        def pick(key, label):
            _, rows = practice_screen(cur, key)
            for k, _, _ in rows:
                self.assertTrue(k.startswith("duty27:test:") or k == "festival27:test")
            return next(k.removeprefix("duty27:test:") for k, title, _ in rows if title == label)

        self.assertIn("4 confirmed", practice_screen(cur, "home")[0])
        for title in ["Test Alex", "Test volunteer"]:
            test_view = pick(pick("home", "Unassigned"), title)
            for role in ["Parking", "Registration", "Remove duty"]:
                slot = pick(test_view, "Before the race")
                save = pick(pick(slot, role), "Confirm change")
                self.assertIn("Only the practice", practice_screen(cur, save)[0])
                self.assertIn("changed", practice_screen(cur, save)[0])
        cur.execute("SELECT * FROM festival_volunteers_2027 ORDER BY member_id")
        self.assertEqual(before, cur.fetchall())
        change("VOLUNTEER CLOSE")
        self.assertFalse(practice_screen(cur, save)[1])
        _, buttons = send("VOLUNTEER WITHDRAW")
        send("VOLUNTEER YES " + buttons[0][0].split(":")[-1].upper())
        self.assertIn("No confirmed", send("MY VOLUNTEER")[0])
        self.assertIn("changed", screen(cur, view)[0])
