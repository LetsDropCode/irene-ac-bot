import os
import unittest
from unittest.mock import Mock, patch, MagicMock

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
from app.flows import festival_responses as responses
from app.services import festival_delivery


class FestivalResponses(unittest.TestCase):
    def test_non_committee_lead_does_not_gain_web_access(self):
        from app.festival_dashboard import issue
        with patch.dict(os.environ, FESTIVAL_2027_COMMITTEE="27123456789"):
            cur = Mock()
            cur.fetchall.return_value = [dict(phone="27999999999", active=True)]
            self.assertTrue(responses.valid_lead(cur,False,"27999999999"))
            self.assertEqual(issue(Mock(),"27999999999")["status"],"festival_web_denied")

    def test_paused_and_practice_never_enqueue(self):
        for practice,enabled in [(False,False),(True,True)]:
            cur=Mock()
            cur.fetchone.return_value={"id":12,"notify_volunteers":enabled}
            with patch("app.services.job_queue_service.enqueue_job") as enqueue:
                responses.notice(cur,practice,1,1,"Assignment","Water point 2")
                enqueue.assert_not_called()
                self.assertEqual(cur.execute.call_args.args[1][-1],"Simulated" if practice else "Paused")

    def test_unavailable_template_and_uncertain_delivery(self):
        for response,status in [(Mock(ok=False,status_code=400),"Template unavailable"),
                                (Mock(ok=True),"Uncertain")]:
            response.json.return_value={"error":{"code":132001}}
            cur=MagicMock()
            cur.fetchone.return_value={"recipient":"volunteer","message":"Water point 2"}
            with patch.object(festival_delivery,"get_cursor") as db, patch.object(
                    festival_delivery,"eligible",return_value="27123456789"), patch.object(
                    festival_delivery.requests,"post",return_value=response) as send:
                db.return_value.__enter__.return_value=cur
                festival_delivery.deliver(1)
                send.assert_called_once()
                self.assertEqual(cur.execute.call_args.args[1][0],status)
