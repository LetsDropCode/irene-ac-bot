"""Coordinate one housekeeping pass per local calendar day across workers."""

VERSION = "2026-12-22-message-housekeeping-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE message_housekeeping (
            singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
            last_run DATE NOT NULL
        )
    """)
