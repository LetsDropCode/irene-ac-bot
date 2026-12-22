"""Invalidate outstanding forms when profile or consent changes by any route."""

VERSION = "2026-12-22-member-forms-v1"


def upgrade(cur):
    cur.execute("""
        ALTER TABLE members ADD COLUMN member_form_token TEXT,
            ADD COLUMN member_form_expires TIMESTAMPTZ;
        CREATE FUNCTION invalidate_member_form() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.member_form_token := NULL;
            NEW.member_form_expires := NULL;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER invalidate_member_form BEFORE UPDATE OF
            phone, first_name, last_name, participation_type, profile_state,
            leaderboard_visibility_set, leaderboard_opt_out, popia_acknowledged
        ON members FOR EACH ROW EXECUTE FUNCTION invalidate_member_form();
    """)
