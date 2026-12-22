from unittest import TestCase
from unittest.mock import Mock, patch
from app.flows import admin_bulk as bulk


class BulkTests(TestCase):
    def setUp(self):
        self.actions = Mock()
        self.member = {"id": 1, "popia_acknowledged": True}
        self.sender = "27001"
        self.enterContext(patch.object(bulk.service.config, "ADMIN_NUMBERS", {self.sender}))
        self.buttons = self.enterContext(patch.object(bulk, "send_admin_workflow_buttons"))
        self.queue = self.enterContext(patch.object(bulk.service, "queue_member_prompt", return_value=(True, "")))
        rows = [{"id": i, "submission_id": i+10, "prompt_status": "DONE" if i == 1 else None}
                for i in range(1, 4)]
        self.pending = self.enterContext(patch.object(bulk.service, "pending_members", return_value=(rows, False)))
        self.enterContext(patch.object(bulk.service, "prompt_eligibility", side_effect=lambda row, day: (row["id"] == 2, "")))
        self.consume = self.enterContext(patch.object(bulk, "consume", side_effect=[True, False]))

    def preview(self):
        result = bulk.handle_bulk(self.actions, self.sender, self.member, None, None, "ADMIN_RECOVER_TONIGHT")
        self.assertEqual(result["count"], 1)
        self.queue.assert_not_called()
        self.member["profile_state"] = self.actions.set_profile_state.call_args.args[1]
        self.key = self.buttons.call_args.args[2][0][0]

    def confirm(self):
        return bulk.handle_bulk(self.actions, self.sender, self.member, None, {"id": self.key}, None)["status"]

    def test_verified_single_use(self):
        self.preview()
        self.assertEqual(self.confirm(), "bulk_complete")
        self.assertEqual(self.confirm(), "bulk_stale")
        self.queue.assert_called_once_with(self.sender, 2, bulk.latest_tt_date())

    def test_scope_changed(self):
        self.preview()
        self.pending.return_value = ([], False)
        self.assertEqual(self.confirm(), "bulk_stale")
        self.queue.assert_not_called()

    def test_expired(self):
        self.preview()
        with patch.object(bulk.time, "time", return_value=9999999999):
            self.assertEqual(self.confirm(), "bulk_stale")
        self.queue.assert_not_called()

    def test_revoked(self):
        self.preview()
        with patch.object(bulk.service.config, "ADMIN_NUMBERS", set()), self.assertRaises(PermissionError):
            self.confirm()
        self.queue.assert_not_called()
