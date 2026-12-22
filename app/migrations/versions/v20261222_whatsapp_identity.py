"""Record observed business-scoped IDs independently of phone-based access."""

VERSION = "2026-12-22-whatsapp-identity-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE whatsapp_member_identities (
            member_id INTEGER PRIMARY KEY REFERENCES members(id) ON DELETE CASCADE,
            business_user_id TEXT UNIQUE NOT NULL,
            observed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
