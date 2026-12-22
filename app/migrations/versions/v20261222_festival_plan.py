VERSION = "2026-12-22-festival-plan-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE festival_plan_2027 (
            practice boolean PRIMARY KEY,
            revision integer NOT NULL DEFAULT 1,
            shifts jsonb NOT NULL DEFAULT '{}'
        );
        INSERT INTO festival_plan_2027(practice) VALUES (true),(false);
        CREATE TABLE festival_plan_preview_2027 (
            practice boolean REFERENCES festival_plan_2027(practice),
            editor text NOT NULL, token text NOT NULL, expires timestamptz NOT NULL,
            revision integer NOT NULL, shift_id text NOT NULL, settings jsonb NOT NULL,
            PRIMARY KEY (practice,editor)
        );
    """)
