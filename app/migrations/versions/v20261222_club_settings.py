"""Append-only club configuration. Existing profiles and events are untouched."""
VERSION = "2026-12-22-club-settings-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE club_settings_history (
            revision BIGSERIAL PRIMARY KEY,
            changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            admin_id INTEGER NOT NULL,
            effective_monday DATE NOT NULL CHECK (extract(isodow FROM effective_monday)=1),
            before_values JSONB NOT NULL,
            settings JSONB NOT NULL
        )
    """)
