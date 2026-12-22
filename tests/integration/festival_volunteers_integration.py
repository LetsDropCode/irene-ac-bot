import os
import unittest

import psycopg2
from psycopg2.extras import RealDictCursor

from app.flows.festival_volunteers import process
from app.migrations.versions import v20261222_festival_volunteers, v20261222_festival_duties
from app.flows.festival_admin import screen, practice_screen
from app.flows import festival_preview
from app.migrations.versions import v20261222_festival_practice, v20261222_festival_plan, v20261222_festival_dashboard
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
        v20261222_festival_plan.upgrade(cur)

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
        editor = "27123456789"
        with patch.dict(os.environ, FESTIVAL_2027_COMMITTEE=editor):
            def setup(fields, practice=True):
                if practice:
                    text = "VOLUNTEER TEST SHIFT " + fields
                    response, rows = practice_screen(cur, "planedit", editor, text)
                    self.assertIn("Review before", response)
                    key = rows[0][0].removeprefix("duty27:test:")
                    self.assertIn("expired", screen(cur, key, sender=editor)[0])
                    return practice_screen(cur, key, editor)[0]
                response, rows = screen(cur, "planedit", sender=editor, raw="VOLUNTEER SHIFT "+fields)
                self.assertIn("Review before", response)
                return screen(cur, rows[0][0].removeprefix("duty27:"), sender=editor)[0]

            fields = "NEW 2 3 05:00 05:30 09:00 1 | East marshals | Gate B | 27123456789 | Direct runners"
            self.assertIn("Saved", setup(fields))
            self.assertIn("Saved", setup(fields.replace("2 3", "1 2").replace("East marshals", "Parking team")))
            self.assertIn("Gate B", practice_screen(cur, "info:@1")[0])
            self.assertIn("Saved", setup(fields.replace("NEW","1").replace("Gate B","Gate C")))
            self.assertIn("Check times", practice_screen(cur,"planedit",editor,
                "VOLUNTEER TEST SHIFT "+fields.replace("05:00","07:00"))[0])
            self.assertIn("Check times", practice_screen(cur,"planedit",editor,
                "VOLUNTEER TEST SHIFT "+fields.replace(editor,"27999999999"))[0])

            def pending_shift(mid):
                slot = pick("view:"+mid, "During the race")
                preview = pick(slot, "East marshals")
                self.assertIn("Gate C", practice_screen(cur,preview)[0])
                return pick(preview,"Confirm change")

            first, second = pending_shift("1"), pending_shift("2")
            self.assertIn("Updated", practice_screen(cur, first)[0])
            self.assertIn("full", practice_screen(cur, second)[0])
            self.assertIn("Gate C", practice_screen(cur,pick("view:1","View duty card"))[0])
            self.assertIn("Reassign", practice_screen(cur,"toggle:@1",editor)[0])
            overlap = pick(pick("view:1","Before the race"),"Parking team")
            self.assertIn("overlap", practice_screen(cur,overlap)[0])
            toggle = pick("toggle:@2", "Confirm shift")
            self.assertIn("Disabled", practice_screen(cur,toggle)[0])
            self.assertIn("No other", practice_screen(cur,pick("view:1","Before the race"))[0])
            self.assertEqual(len(screen(cur,"plan:0")[1]),2)
            cur.execute("SELECT * FROM festival_volunteers_2027 ORDER BY member_id")
            self.assertEqual(before, cur.fetchall())
            self.assertIn("Saved", setup(fields,False))
            self.assertIn("Updated", assign("During the race", "East marshals"))
            for detail in ["05:00","05:30","09:00","Gate B",editor,"Direct runners"]:
                self.assertIn(detail,send("MY DUTY")[0])
            self.assertIn("Gate C", practice_screen(cur,"info:@1")[0])
            from app import festival_dashboard as web
            from app.flows.festival_report import snapshot, matches
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
            from contextlib import nullcontext
            from unittest.mock import Mock
            v20261222_festival_dashboard.upgrade(cur)
            self.assertTrue(matches(dict(phone="27812345678"),"081 234 5678"))
            self.assertIn("1 matching",practice_screen(cur,"find",editor,"VOLUNTEER TEST FIND Alex")[0])
            self.assertIn("4 confirmed",practice_screen(cur,"status")[0])
            self.assertIn("0 vacancies",practice_screen(cur,"gaps:0")[0])
            self.assertEqual(snapshot(cur,True)["filled"],1)
            self.assertEqual(snapshot(cur,False)["filled"],1)
            app = FastAPI()
            app.include_router(web.router)
            client = TestClient(app,base_url="https://testserver")
            actions = Mock()
            with patch.object(web,"get_cursor",side_effect=lambda *args: nullcontext(cur)):
                self.assertEqual(client.get("/festival/data").status_code,401)
                self.assertEqual(web.issue(actions,"27999999999")["status"],"festival_web_denied")
                web.issue(actions,editor,True)
                code=actions.send_text.call_args.args[1].splitlines()[-2]
                headers={"X-Festival-Code":code}
                self.assertEqual(client.post("/festival/login",headers=headers).status_code,200)
                self.assertEqual(client.post("/festival/login",headers=headers).status_code,401)
                self.assertEqual(client.get("/festival/data?practice=true").json()["filled"],1)
                self.assertEqual(len(client.get("/festival/data").json()["people"]),17)
                remove = pick(pick("view:1","During the race"),"Remove duty")
                practice_screen(cur,pick(remove,"Confirm change"))
                self.assertEqual(client.get("/festival/data?practice=true").json()["vacancies"],1)
                self.assertEqual(client.get("/festival/data").json()["vacancies"],0)
                self.assertIn("1 vacancy",practice_screen(cur,"gaps:0")[0])
                with patch.dict(os.environ,FESTIVAL_2027_COMMITTEE=""):
                    self.assertEqual(client.get("/festival/data").status_code,401)
                self.assertEqual(client.post("/festival/logout",headers={"X-Festival":"1"}).status_code,200)
                self.assertEqual(client.get("/festival/data").status_code,401)
                web.issue(actions,editor)
                code=actions.send_text.call_args.args[1].splitlines()[-2]
                self.assertEqual(client.post("/festival/login",headers={"X-Festival-Code":code}).status_code,200)
                cur.execute("UPDATE festival_dashboard_access_2027 SET expires=now()")
                self.assertEqual(client.get("/festival/data").status_code,401)
        change("VOLUNTEER CLOSE")
        self.assertFalse(practice_screen(cur, save)[1])
        _, buttons = send("VOLUNTEER WITHDRAW")
        send("VOLUNTEER YES " + buttons[0][0].split(":")[-1].upper())
        self.assertIn("No confirmed", send("MY VOLUNTEER")[0])
        self.assertIn("changed", screen(cur, view)[0])
