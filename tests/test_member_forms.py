import json
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://localhost/test")
from app import webhook
from app.flows import member_forms as forms
from app.flows.member_dispatch import handle_member_message
from app.flows.webhook_dispatch import route_message


class MemberForms(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(forms.config, "MEMBER_FORMS_ENABLED", True))
        self.enterContext(patch.object(forms.config, "MEMBER_FLOW_IDS", {"register": "1", "edit": "2"}))

    def test_assets_match_reply_and_only_edit_prefills(self):
        for mode in ("register", "edit"):
            screen = json.loads((Path(forms.__file__).parent / "assets" / f"member_{mode}.json").read_text())["screens"][0]
            self.assertEqual(screen["id"], "PROFILE")
            form = screen["layout"]["children"][0]
            fields = form["children"][:-1]
            self.assertTrue(all(field["required"] for field in fields))
            keys = {"first_name", "last_name", "participation_type", "visibility"}
            self.assertEqual(set(form["children"][-1]["on-click-action"]["payload"]), keys)
            self.assertEqual(set(form.get("init-values", {})), keys if mode == "edit" else set())

    def test_chat_survives_unavailable_form(self):
        actions = Mock()
        with patch.object(forms, "get_cursor", side_effect=RuntimeError), self.assertLogs(forms.logger):
            handle_member_message(actions, "123", "OK", "ok", None, None, None)
            actions.create_member.assert_called_once_with("123", popia_acknowledged=True)
            actions.send_text.assert_called_once()
            member = dict(id=1, popia_acknowledged=True, first_name="Lee", last_name="Day")
            handle_member_message(actions, "123", "EDIT PROFILE", "edit profile", None, "EDIT_PROFILE", member)
            actions.send_profile_buttons.assert_called_once()
            actions.send_user_profile.assert_not_called()

    def test_completion_bypasses_other_dispatchers(self):
        actions = Mock()
        data = {"flow_token": "member.register." + "a"*48, "visibility": "PRIVATE"}
        msg = {"from": "123", "type": "interactive", "interactive": {
            "type": "nfm_reply", "nfm_reply": {"response_json": json.dumps(data)}}}
        _, sender, text, button = webhook.extract_whatsapp_message(
            {"entry": [{"changes": [{"value": {"messages": [msg]}}]}]})
        with patch.object(forms, "save", return_value="register") as save:
            self.assertEqual(route_message(actions, sender, text, button)["status"], "profile_complete")
            save.assert_called_once_with("123", data)
            actions.send_onboarding_next_steps.assert_called_once_with("123", private=True)
            actions.is_admin.assert_not_called()

    def test_invalid_fields_do_not_reach_db(self):
        data = dict(flow_token="member.edit." + "a"*48, visibility="PRIVATE",
                    participation_type="BOTH", first_name="Ann", last_name="Lee")
        with patch.object(forms, "get_cursor") as cursor:
            for key, value in (("visibility", None), ("participation_type", "OTHER"),
                               ("first_name", " "), ("last_name", []), ("flow_token", "member.edit.bad")):
                self.assertIsNone(forms.save("123", {**data, key: value}))
            cursor.assert_not_called()
