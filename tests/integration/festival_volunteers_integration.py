import os
import unittest

import psycopg2
from psycopg2.extras import RealDictCursor

from app.flows.festival_volunteers import process
from app.migrations.versions import v20261222_festival_volunteers, v20261222_festival_duties
from app.flows.festival_admin import screen, practice_screen
from app.flows import festival_preview
from app.migrations.versions import v20261223_festival_manual, v20261222_festival_thanks, v20261222_festival_attendance, v20261222_festival_messages, v20261222_festival_history, v20261222_festival_responses
from app.migrations.versions import v20261222_festival_practice, v20261222_festival_plan, v20261222_festival_dashboard
from unittest.mock import patch
from app.flows.festival_window import manage


@unittest.skipUnless(os.getenv("INTEGRATION_DATABASE_URL"), "requires test database")
class FestivalSignup(unittest.TestCase):
    def test_signup(self):
        conn = psycopg2.connect(os.environ["INTEGRATION_DATABASE_URL"], cursor_factory=RealDictCursor)
        self.addCleanup(conn.close)
        conn.set_client_encoding("UTF8")
        cur = conn.cursor()
        cur.execute("""CREATE SCHEMA festival_test; SET LOCAL search_path TO festival_test;
                       CREATE TABLE members(id int PRIMARY KEY, popia_acknowledged boolean,
                         first_name text DEFAULT 'Irene', last_name text DEFAULT 'Test', phone text DEFAULT '123');
                       INSERT INTO members VALUES (1,true),(2,true)""")
        v20261222_festival_volunteers.upgrade(cur)

        v20261222_festival_duties.upgrade(cur)
        v20261222_festival_practice.upgrade(cur)
        v20261222_festival_plan.upgrade(cur)
        v20261222_festival_history.upgrade(cur)
        v20261222_festival_responses.upgrade(cur)
        v20261222_festival_messages.upgrade(cur)
        v20261222_festival_attendance.upgrade(cur)
        v20261222_festival_thanks.upgrade(cur)
        v20261223_festival_manual.upgrade(cur)
        pdf=b"%PDF-test"
        cur.execute("INSERT INTO festival_manual_2027(pdf) VALUES (%s)",(pdf,))
        cur.execute("""CREATE TABLE job_queue(id serial PRIMARY KEY,job_type text,payload jsonb,
                     run_after timestamp,max_attempts integer,dedupe_key text unique)""")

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
                self.assertEqual(client.get("/festival/manual").status_code,401)
                self.assertEqual(web.issue(actions,"27999999999")["status"],"festival_web_denied")
                with patch.object(web.secrets,"randbelow",return_value=42):
                    web.issue(actions,editor,True)
                code=actions.send_text.call_args.args[1].splitlines()[-2]
                self.assertEqual(code,"00042")
                for invalid in ["0042","000042","ABCDE","A"*20]:
                    self.assertEqual(client.post("/festival/login",headers={"X-Festival-Code":invalid}).status_code,401)
                headers={"X-Festival-Code":code}
                self.assertEqual(client.post("/festival/login",headers=headers).status_code,200)
                self.assertEqual(client.post("/festival/login",headers=headers).status_code,401)
                from app.services import festival_manual as manual
                from app.flows.webhook_dispatch import route_message
                with patch.object(manual,"get_cursor",side_effect=lambda *args:nullcontext(cur)), patch.object(
                        manual.requests,"post") as upload, patch("app.services.job_queue_service.enqueue_whatsapp_send") as queue:
                    upload.return_value.json.return_value={"id":"mock-media"}
                    for test in (False,True):
                        res=client.get("/festival/manual",params={"practice":test})
                        self.assertEqual(res.content,pdf)
                        self.assertEqual(res.headers["content-type"],"application/pdf")
                        self.assertIn("no-store",res.headers["cache-control"])
                        command="VOLUNTEER TEST MANUAL" if test else "VOLUNTEER MANUAL"
                        key="duty27:test:manual" if test else "duty27:manual"
                        self.assertIn(key,[r[0] for r in (practice_screen if test else screen)(cur,"status")[1]])
                        for text,button in [(command,None),(None,{"id":key})]:
                            self.assertEqual(route_message(actions,editor,text,button)["status"],"festival_manual")
                            self.assertEqual(upload.call_args.kwargs["files"]["file"][1],pdf)
                            payload=queue.call_args.args[0]
                            self.assertEqual(payload["to"],editor)
                            self.assertEqual(payload["document"]["id"],"mock-media")
                            self.assertEqual("page 10" in payload["document"]["caption"],test)
                    self.assertEqual(route_message(actions,"27999999999","VOLUNTEER MANUAL",None)["status"],"festival_manual_denied")
                    self.assertEqual(upload.call_count,4)
                    upload.side_effect=manual.requests.Timeout()
                    self.assertEqual(route_message(actions,editor,"VOLUNTEER MANUAL",None)["status"],"festival_manual_unavailable")
                    self.assertEqual(queue.call_count,4)
                self.assertEqual(client.get("/festival/data?practice=true").json()["filled"],1)
                self.assertEqual(len(client.get("/festival/data").json()["people"]),17)
                remove = pick(pick("view:1","During the race"),"Remove duty")
                practice_screen(cur,pick(remove,"Confirm change"))
                self.assertEqual(client.get("/festival/data?practice=true").json()["vacancies"],1)
                self.assertEqual(client.get("/festival/data").json()["vacancies"],0)
                self.assertIn("1 vacancy",practice_screen(cur,"gaps:0")[0])
                from io import BytesIO
                from openpyxl import load_workbook
                from app.festival_exports import TITLES
                def fetch(test=True):
                    return client.get("/festival/data",params={"practice":test}).json()
                def post(d,action,code=200,**kw):
                    r=client.post("/festival/change",headers={"X-Festival":"practice" if d["practice"] else "official"},
                        json=dict(practice=d["practice"],revision=d["revision"],window=d["window"],action=action,**kw))
                    self.assertEqual(r.status_code,code,r.text)
                d=fetch()
                live=fetch(False)
                post(d,"schedule",target="close")
                self.assertFalse(fetch()["start"])
                self.assertEqual(fetch(False)["start"],live["start"])
                d=fetch()
                post(d,"schedule",target="202701010800:202703011700")
                d=fetch()
                fields=["NEW","3","6","10:00","10:30","11:30","2","Clean up","Gate 4",editor,"Collect cups"]
                post(d,"shift",fields=fields)
                post(d,"shift",409,fields=fields)
                d=fetch()
                self.assertIn("Clean up",practice_screen(cur,"info:@3")[0])
                post(d,"toggle",target="@3")
                self.assertIn("@3",[s["id"] for s in fetch()["disabled"]])
                post(fetch(),"toggle",target="@3")
                d=fetch()
                post(d,"signup",slots=["3"],roles=["6"])
                d=fetch()
                who=max(d["people"],key=lambda p:p["id"])
                args=dict(member=who["id"],version=who["revision"],slot=3,target="@3")
                post(d,"assign",**args)
                self.assertIn("Clean up",practice_screen(cur,"view:"+str(who["id"]))[0])
                post(d,"assign",409,**args)
                self.assertEqual(fetch(False)["shifts"],live["shifts"])
                self.assertIn("Assignment",[r["kind"] for r in fetch()["events"] if r["channel"]=="Web"])
                # Practice can rehearse both responses and a new external water-point lead.
                contact=["Test coordinator","0821234567","Water point 2","on"]
                post(fetch(),"contact",fields=contact)
                self.assertIn("27821234567",fetch()["leads"])
                self.assertNotIn("27821234567",fetch(False)["leads"])
                water=["NEW","2","4","05:30","06:00","08:30","3","Water point 2","North","27821234567","Hand out water"]
                post(fetch(),"shift",fields=water)
                post(fetch(),"contact",409,fields=contact[:3]+["off"])
                post(fetch(),"assign",member=who["id"],version=1,slot=2,target="@4",code=409)
                o=next(o for o in fetch()["offers"] if o["volunteer"]==who["id"])
                self.assertTrue(any(r[0].startswith("duty27:test:reply:") for r in practice_screen(cur,"card:"+str(who["id"]))[1]))
                post(fetch(),"accept",member=who["id"],target=str(o["id"]))
                post(fetch(),"decline",409,member=who["id"],target=str(o["id"]))
                self.assertEqual(fetch()["offers"][0]["status"],"Accepted")
                alex=next(p for p in fetch()["people"] if p["id"]==1)
                post(fetch(),"assign",member=1,version=alex["revision"],slot=2,target="@4")
                o=fetch()["offers"][0]
                update = dict(target="shift:@4", recipients=[1],
                              fields=["Meet at North", "8dc9c048-09cb-4a16-9ec6-424598aa50f1"])
                post(fetch(), "broadcast", **update)
                self.assertEqual(fetch()["alerts"][0]["status"], "Simulated")
                post(fetch(), "broadcast", 409, **update)
                post(fetch(), "reminders", fields=["Pending"])
                self.assertEqual(fetch(False)["reminders"], [])
                post(fetch(False), "simulate", 409, target="2027-03-22T04:00")
                for _ in range(2):
                    post(fetch(), "simulate", target="2027-03-22T04:00")
                self.assertEqual(sum(a["kind"]=="Reminder" and a["offer"]==o["id"]
                                     for a in fetch()["alerts"]), 1)
                def attendance(code, status=200):
                    d=fetch()
                    v=next(p["revision"] for p in d["people"] if p["id"]==1)
                    post(d,"attendance",status,member=1,target=str(o["id"]),version=v,fields=[code])
                def check_button():
                    return next(row[0].removeprefix("duty27:test:") for row in practice_screen(cur,"roll:1")[1]
                                if row[0].endswith(f":{o['id']}:in"))
                stale=check_button()
                attendance("absent")
                self.assertEqual(fetch()["offers"][0]["attendance"],"No-show")
                self.assertIn("changed",practice_screen(cur,stale)[0])
                self.assertIn("Checked in",practice_screen(cur,check_button())[0])
                attendance("absent",409)
                self.assertTrue(fetch()["offers"][0]["recorded"])
                self.assertFalse(any(e["kind"]=="Attendance" for e in fetch(False)["events"]))
                attendance("reset")
                self.assertIsNone(fetch()["offers"][0]["recorded"])
                post(fetch(),"decline",member=1,target=str(o["id"]))
                post(fetch(), "broadcast", 409, **update)
                declined=fetch()
                self.assertEqual(declined["alerts"][0]["kind"],"Declined")
                self.assertEqual(declined["alerts"][0]["recipient"],"27821234567")
                self.assertEqual(declined["alerts"][0]["status"],"Simulated")
                self.assertEqual(next(s for s in declined["shifts"] if s["id"]=="@4")["vacant"],3)
                cur.execute("SELECT count(*) AS n FROM job_queue")
                self.assertEqual(cur.fetchone()["n"],0)
                alex=next(p for p in fetch()["people"] if p["id"]==1)
                post(fetch(),"assign",member=1,version=alex["revision"],slot=2,target="@4")
                o=fetch()["offers"][0]
                attendance("absent")
                v=next(p["revision"] for p in fetch()["people"] if p["id"]==1)
                post(fetch(),"assign",member=1,version=v,slot=2,target="0")
                released=fetch()
                self.assertEqual(next(s for s in released["shifts"] if s["id"]=="@4")["vacant"],3)
                self.assertEqual(next(a for a in released["offers"] if a["id"]==o["id"])["attendance"],"No-show")
                attendance("in",409)
                v=next(p["revision"] for p in released["people"] if p["id"]==1)
                post(released,"assign",member=1,version=v,slot=2,target="@4")
                o=fetch()["offers"][0]
                self.assertEqual(o["attendance"],"Expected")
                attendance("in")
                self.assertEqual(fetch()["offers"][0]["attendance"],"Checked in")
                summary=fetch()["postrace"]
                self.assertEqual((summary["present"],summary["checkins"],summary["absent"]),(1,1,1))
                post(fetch(False),"testThanksConsent",409,member=1,target="on")
                post(fetch(),"testThanksConsent",member=1,target="off")
                post(fetch(),"thanks",409,recipients=[1])
                post(fetch(),"testThanksConsent",member=1,target="on")
                post(fetch(),"thanks",409,recipients=[1,2])
                post(fetch(),"thanks",member=1,recipients=[1])
                post(fetch(),"thanks",409,recipients=[1])
                self.assertEqual(fetch()["postrace"]["recognition"][0]["thanks"],"Simulated")
                self.assertEqual(fetch(False)["postrace"]["recognition"],[])
                cur.execute("SELECT count(*) AS n FROM job_queue")
                self.assertEqual(cur.fetchone()["n"],0)
                post(declined,"seen",member=declined["alerts"][0]["id"])
                post(fetch(),"notifications",fields=["off","on"])
                self.assertFalse(fetch()["notifications"]["notify_volunteers"])
                self.assertTrue(fetch(False)["notifications"]["notify_volunteers"])
                for kind in TITLES:
                    for fmt in (("pdf",) if kind=="certificates" else ("xlsx","pdf")):
                        res=client.post("/festival/export",params=dict(practice=True,kind=kind,fmt=fmt,shift="@3"),
                                        headers={"X-Festival":"practice"})
                        self.assertEqual(res.status_code,200,(kind,fmt,res.content[:200]))
                        if fmt=="xlsx":
                            book=load_workbook(BytesIO(res.content))
                            self.assertIn("PRACTICE ONLY",book.active["A1"].value)
                            if kind=="attendance":
                                values={row[6] for row in book.active.iter_rows(min_row=4,values_only=True)}
                                self.assertTrue({"No-show (archived)","Checked in"} <= values)
                        else:
                            self.assertTrue(res.content.startswith(b"%PDF"))
                post(fetch(),"withdraw",member=who["id"],version=who["revision"]+2)
                self.assertIn("Withdrawal",[r["kind"] for r in fetch()["events"]])
                self.assertEqual(client.post("/festival/change",json=dict(action="schedule",practice=True,
                                 revision=1,window=1,target="close")).status_code,403)
                post(live,"shift",fields=fields)
                self.assertIn("Clean up",screen(cur,"info:@2")[0])
                post(fetch(False),"assign",member=1,version=next(p["revision"] for p in live["people"] if p["id"]==1),
                     slot=2,target="0")
                self.assertIn("No duties",send("MY DUTY")[0])
                self.assertEqual(fetch(False)["filled"],0)
                cur.execute("UPDATE members SET phone=%s WHERE id=2",(editor,))
                post(fetch(False),"signup",409,member=1,version=1,roles=["1"],slots=["1"])
                post(fetch(False),"signup",409,roles=["1"],slots=["1"])
                post(fetch(False),"schedule",target="202001010800:202703211700")
                self.assertEqual(client.get("/festival/manual?practice=true").status_code,403)
                self.assertEqual(client.get("/festival/manual").status_code,200)
                with patch.object(manual,"get_cursor",side_effect=lambda *args:nullcontext(cur)), patch.object(manual.requests,"post") as upload:
                    self.assertEqual(route_message(actions,editor,"VOLUNTEER TEST MANUAL",None)["status"],"festival_practice_closed")
                    upload.assert_not_called()
                post(fetch(False),"signup",roles=["1"],slots=["1"])
                own=fetch(False)
                self.assertEqual(own["me"],2)
                self.assertIn("Registration",send("MY VOLUNTEER",mid=2)[0])
                from app.services import festival_delivery as worker
                from app.flows import festival_responses as replies
                post(own,"contact",fields=contact)
                self.assertFalse(web.festival_window.committee("27821234567"))
                post(fetch(False),"subscribe",target="on")
                post(fetch(False),"memberAlerts",member=2,target="on")
                v=next(p for p in own["people"] if p["id"]==2)["revision"]
                post(fetch(False),"assign",member=2,version=v,slot=1,target="2")
                offer=fetch(False)["offers"][0]
                revision=next(p["revision"] for p in fetch(False)["people"] if p["id"]==2)
                post(fetch(False),"attendance",409,member=2,version=revision,target=str(offer["id"]),fields=["in"])
                self.assertIn("DUTY ACCEPT",send("MY DUTY",mid=2)[0])
                post(fetch(False),"accept",409,member=1,target=str(offer["id"]))
                with patch.object(worker,"get_cursor",side_effect=lambda *args:nullcontext(cur)), patch.object(worker.requests,"post") as outbound:
                    outbound.return_value.json.return_value={"messages":[{"id":"example"}]}
                    alert=fetch(False)["alerts"][0]
                    worker.deliver(alert["id"])
                    worker.deliver(alert["id"])
                    outbound.assert_called_once()
                    self.assertEqual(outbound.call_args.kwargs["json"]["to"],editor)
                    self.assertEqual(fetch(False)["alerts"][0]["status"],"Meta accepted")
                    post(fetch(False), "broadcast", target="person:2", recipients=[2],
                         fields=["Check in at North", "a996479b-ccdd-4111-ad8c-57687746af98"])
                    update_id = fetch(False)["alerts"][0]["id"]
                    worker.deliver(update_id)
                    worker.deliver(update_id)
                    self.assertEqual(outbound.call_count, 2)
                    payload = outbound.call_args.kwargs["json"]
                    self.assertEqual(payload["to"], editor)
                    self.assertEqual(payload["template"]["components"][0]["parameters"][0]["text"],
                                     "Check in at North")
                    outbound.reset_mock()
                    post(fetch(False), "broadcast", target="Pending", recipients=[2],
                         fields=["Check your duty", "86abb424-6a52-4be9-949a-c2dbc43de203"])
                    pending = fetch(False)["alerts"][0]
                    with patch.object(replies,"get_cursor",return_value=nullcontext(cur)):
                        replies.handle(actions,editor,"DUTY ACCEPT "+str(offer["id"]),None)
                    worker.deliver(pending["id"])
                    outbound.assert_not_called()
                    self.assertIn("Accepted",send("MY DUTY",mid=2)[0])
                    post(fetch(False),"decline",409,member=2,target=str(offer["id"]))
                    own=fetch(False)
                    post(own,"assign",member=2,version=next(p for p in own["people"] if p["id"]==2)["revision"],slot=1,target="1")
                    own=fetch(False)
                    alert=own["alerts"][0]
                    post(own,"memberAlerts",member=2,target="off")
                    worker.deliver(alert["id"])
                    outbound.assert_not_called()
                    self.assertEqual(fetch(False)["alerts"][0]["status"],"Suppressed")
                    worker.deliver(declined["alerts"][0]["id"])
                    outbound.assert_not_called()
                from app.flows import festival_postrace as pr
                cur.execute("UPDATE festival_offers_2027 SET attendance='Checked in' WHERE NOT practice AND volunteer=2 AND status='Pending'")
                post(fetch(False),"thanks",409,recipients=[2])
                with patch.object(replies,"get_cursor",side_effect=lambda:nullcontext(cur)), patch.object(pr,"can_send",return_value=True), patch.object(pr,"verify_template") as verify, patch.object(worker,"get_cursor",side_effect=lambda *args:nullcontext(cur)), patch.object(worker.requests,"post") as outbound:
                    post(fetch(False),"thanks",409,recipients=[2])
                    replies.handle(actions,editor,"VOLUNTEER THANKS ON",None)
                    post(fetch(False),"thanks",recipients=[2])
                    verify.assert_called_once()
                    thank=fetch(False)["alerts"][0]
                    self.assertEqual(thank["kind"],"Thank you")
                    self.assertEqual(worker.eligible(cur,dict(thank,practice=False)),editor)
                    replies.handle(actions,editor,"VOLUNTEER ALERTS OFF",None)
                    worker.deliver(thank["id"])
                    outbound.assert_not_called()
                    self.assertEqual(fetch(False)["alerts"][0]["status"],"Suppressed")
                post(own,"withdraw",member=2,version=next(p["revision"] for p in own["people"] if p["id"]==2))
                self.assertIn("No confirmed",send("MY VOLUNTEER",mid=2)[0])
                livealert=fetch(False)["alerts"][0]
                self.assertEqual((livealert["kind"],livealert["status"],livealert["recipient"]),("Withdrawn","Queued",editor))
                with patch.dict(os.environ,FESTIVAL_2027_COMMITTEE=""):
                    self.assertEqual(client.get("/festival/data").status_code,401)
                self.assertEqual(client.post("/festival/logout",headers={"X-Festival":"1"}).status_code,200)
                self.assertEqual(client.get("/festival/data").status_code,401)
                web.issue(actions,editor)
                code=actions.send_text.call_args.args[1].splitlines()[-2]
                self.assertEqual(client.post("/festival/login",headers={"X-Festival-Code":code}).status_code,200)
                web.issue(actions,editor)
                otp=actions.send_text.call_args.args[1].splitlines()[-2]
                wrong="00001" if otp!="00001" else "00002"
                for _ in range(5):
                    self.assertEqual(client.post("/festival/login",headers={"X-Festival-Code":wrong}).status_code,401)
                self.assertEqual(client.post("/festival/login",headers={"X-Festival-Code":otp}).status_code,429)
                cur.execute("UPDATE festival_history_2027 SET occurred=now()-interval '6 minutes' WHERE kind='Invalid login code'")
                self.assertEqual(client.post("/festival/login",headers={"X-Festival-Code":otp}).status_code,200)
                cur.execute("UPDATE festival_dashboard_access_2027 SET expires=now()")
                self.assertEqual(client.get("/festival/data").status_code,401)
        change("VOLUNTEER CLOSE")
        self.assertFalse(practice_screen(cur, save)[1])
        _, buttons = send("VOLUNTEER WITHDRAW")
        send("VOLUNTEER YES " + buttons[0][0].split(":")[-1].upper())
        self.assertIn("No confirmed", send("MY VOLUNTEER")[0])
        self.assertIn("changed", screen(cur, view)[0])
