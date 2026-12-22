VERSION = "2026-12-22-festival-dashboard-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE festival_dashboard_access_2027 (
            digest text PRIMARY KEY,
            actor text NOT NULL,
            login boolean NOT NULL,
            expires timestamptz NOT NULL
        );
        CREATE UNIQUE INDEX festival_pending_login ON festival_dashboard_access_2027(actor) WHERE login;
    """)
