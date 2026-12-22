"""Exercise the real migration on a transactional test schema."""
import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from app.flows import member_forms as forms
from app.migrations.versions import v20261222_member_forms as migration


@unittest.skipUnless(os.getenv("INTEGRATION_DATABASE_URL"), "requires an integration database")
class MemberFormsIntegration(unittest.TestCase):
    def test_profile_lifecycle(self):
        import psycopg2
        from psycopg2.extras import RealDictCursor
        conn = psycopg2.connect(os.environ["INTEGRATION_DATABASE_URL"], cursor_factory=RealDictCursor)
        self.addCleanup(conn.close)
        cur = conn.cursor()
        cur.execute("""
            CREATE SCHEMA member_forms_test; SET LOCAL search_path TO member_forms_test; CREATE TABLE members (id int, phone text, first_name text, last_name text,
                participation_type text, profile_state text, popia_acknowledged boolean,
                leaderboard_visibility_set boolean, leaderboard_opt_out boolean);
            INSERT INTO members (id,phone,first_name,popia_acknowledged) VALUES (1,'123','Unknown',true);
        """)
        migration.upgrade(cur)

        @contextmanager
        def cursor():
            yield cur

        self.enterContext(patch.object(forms, "get_cursor", cursor))
        self.enterContext(patch.object(forms.config, "MEMBER_FORMS_ENABLED", True))
        self.enterContext(patch.object(forms.config, "MEMBER_FLOW_IDS", {"register": "1", "edit": "2"}))
        send = self.enterContext(patch("app.whatsapp._send"))
        data = dict(first_name="Mary Jane", last_name="de Beer", participation_type="BOTH", visibility="PRIVATE")

        def launch(mode):
            forms.offer("123", mode)
            params = send.call_args.args[0]["interactive"]["action"]["parameters"]
            self.assertEqual(params["flow_action_payload"].get("data", {}), data if mode == "edit" else {})
            return dict(data, flow_token=params["flow_token"])

        reply = launch("register")
        self.assertIsNone(forms.save("456", reply))
        self.assertEqual(forms.save("123", reply), "register")
        self.assertIsNone(forms.save("123", reply))
        old = launch("edit")
        reply = launch("edit")
        self.assertIsNone(forms.save("123", old))
        cur.execute("UPDATE members SET member_form_expires = now() - interval '1 minute'")
        self.assertIsNone(forms.save("123", reply))
        reply = launch("edit")
        cur.execute("UPDATE members SET profile_state='EDIT_NAME'; UPDATE members SET profile_state=NULL")
        self.assertIsNone(forms.save("123", reply))
        reply = launch("edit")
        self.assertEqual(forms.save("123", dict(reply, visibility="PUBLIC")), "edit")
        data["visibility"] = "PUBLIC"
        reply = launch("edit")
        cur.execute("UPDATE members SET popia_acknowledged=false")
        self.assertIsNone(forms.save("123", reply))
