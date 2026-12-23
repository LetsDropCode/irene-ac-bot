VERSION = "2026-12-22-festival-attendance-v1"


def upgrade(cur):
    cur.execute("""
        ALTER TABLE festival_offers_2027
            ADD COLUMN attendance text NOT NULL DEFAULT 'Expected'
                CHECK (attendance IN ('Expected','Checked in','No-show')),
            ADD COLUMN recorded timestamptz;
    """)
