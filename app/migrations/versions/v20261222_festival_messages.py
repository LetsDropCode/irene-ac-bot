VERSION = "2026-12-22-festival-messages-v1"


def upgrade(cur):
    cur.execute("""
        ALTER TABLE festival_plan_2027 ADD COLUMN reminders text[] NOT NULL DEFAULT '{}';
        ALTER TABLE festival_alerts_2027 ADD COLUMN audience text, ADD COLUMN dispatch text;
        CREATE UNIQUE INDEX festival_dispatch_once ON festival_alerts_2027(practice,dispatch,volunteer)
            WHERE dispatch IS NOT NULL;
    """)
