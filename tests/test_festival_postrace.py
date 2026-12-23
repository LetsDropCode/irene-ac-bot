from unittest import TestCase
from unittest.mock import patch

from app.flows import festival_postrace as post
from app.festival_exports import build


class PostRace(TestCase):
    def test_multiple_duties_and_released_position(self):
        data = dict(practice=True, people=[dict(id=1,name="Test Volunteer")], alerts=[], shifts=[],
                    offers=[dict(volunteer=1, status=status, slot=slot, label="Water", duty="@1", attendance=mark)
                            for status,slot,mark in [("Accepted","Before","Checked in"),
                                                    ("Changed","During","Checked in"),
                                                    ("Changed","After","No-show"),
                                                    ("Declined","During","Expected"),
                                                    ("Pending","After","Expected")]])
        data["postrace"] = result = post.summary(data, set())
        self.assertEqual((result["present"],result["checkins"],result["absent"],result["unknown"]),(1,2,1,1))
        entry, = result["recognition"]
        self.assertEqual(entry["distinction"],"Multi-period service")
        self.assertEqual(entry["thanks"],"No opt-in")
        self.assertTrue(build(data,"certificates","","pdf",1).startswith(b"%PDF"))
        with self.assertRaises(ValueError):
            build(data,"certificates","","pdf",2)
        result["open"]=False
        with self.assertRaises(ValueError):
            build(data,"certificates","","pdf")

    @patch.object(post.requests, "get")
    def test_exact_template_required(self, get):
        template = dict(status="PENDING",name=post.TEMPLATE,language="en_US",
                        components=[dict(type="BODY",text=post.BODY)])
        get.return_value.json.return_value=template
        with self.assertRaises(ValueError):
            post.verify_template()
        template["status"]="APPROVED"
        post.verify_template()
        template["components"][0]["text"]="Changed"
        with self.assertRaises(ValueError):
            post.verify_template()

    def test_thank_you_delivery_uses_static_template(self):
        from app.services import festival_delivery as worker
        with patch.object(worker,"get_cursor") as db, patch.object(
                worker,"eligible",return_value="27123456789"), patch.object(worker.requests,"post") as send:
            cur=db.return_value.__enter__.return_value
            cur.fetchone.return_value=dict(kind="Thank you",recipient="volunteer",message=post.BODY)
            send.return_value.json.return_value={"messages":[{"id":"test"}]}
            worker.deliver(12)
            self.assertEqual(send.call_args.kwargs["json"]["template"],
                             {"name":post.TEMPLATE,"language":{"code":"en_US"}})
