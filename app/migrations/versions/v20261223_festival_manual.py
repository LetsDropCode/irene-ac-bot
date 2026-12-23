VERSION = "2026-12-23-festival-manual-v1"


def upgrade(cur):
    cur.execute("""CREATE TABLE festival_manual_2027 (
        singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
        pdf bytea NOT NULL CHECK (octet_length(pdf) BETWEEN 5 AND 10000000),
        updated timestamptz NOT NULL DEFAULT now()
    )""")
