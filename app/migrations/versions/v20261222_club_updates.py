"""Keep dated exceptions and club content separate from member records."""
VERSION = "2026-12-22-club-updates-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE club_updates (
            revision BIGSERIAL PRIMARY KEY,
            changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            admin_id INTEGER NOT NULL,
            topic TEXT NOT NULL,
            starts DATE NOT NULL,
            value JSONB NOT NULL,
            previous JSONB NOT NULL
        );
        CREATE INDEX club_updates_lookup ON club_updates(topic, starts, revision DESC);
    """)
