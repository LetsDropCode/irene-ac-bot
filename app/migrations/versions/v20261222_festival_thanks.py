VERSION = "2026-12-22-festival-thanks-v1"


def upgrade(cur):
    cur.execute("ALTER TABLE festival_volunteers_2027 ADD COLUMN thanks_phone text")
    cur.execute("ALTER TABLE festival_practice_2027 ADD COLUMN thanks_opted boolean NOT NULL DEFAULT true")
