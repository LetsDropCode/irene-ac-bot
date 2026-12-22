VERSION = "2026-12-22-festival-volunteers-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE festival_volunteers_2027 (
            member_id INTEGER PRIMARY KEY REFERENCES members(id) ON DELETE CASCADE,
            confirmed JSONB,
            confirmed_at TIMESTAMPTZ,
            draft JSONB,
            token TEXT,
            expires TIMESTAMPTZ
        )
    """)
