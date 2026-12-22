import os
import unittest

import psycopg2
from psycopg2.extras import RealDictCursor

from app.flows.festival_volunteers import process
from app.migrations.versions import v20261222_festival_volunteers


@unittest.skipUnless(os.getenv("INTEGRATION_DATABASE_URL"), "requires test database")
class FestivalSignup(unittest.TestCase):
    def test_signup(self):
        conn = psycopg2.connect(os.environ["INTEGRATION_DATABASE_URL"], cursor_factory=RealDictCursor)
        self.addCleanup(conn.close)
        cur = conn.cursor()
        cur.execute("""CREATE SCHEMA festival_test; SET LOCAL search_path TO festival_test;
                       CREATE TABLE members(id int PRIMARY KEY, popia_acknowledged boolean);
                       INSERT INTO members VALUES (1,true),(2,true)""")
        v20261222_festival_volunteers.upgrade(cur)

        def send(text="", button=None, mid=1):
            return process(cur, mid, text, button)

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
        _, buttons = send("VOLUNTEER WITHDRAW")
        send("VOLUNTEER YES " + buttons[0][0].split(":")[-1].upper())
        self.assertIn("No confirmed", send("MY VOLUNTEER")[0])
