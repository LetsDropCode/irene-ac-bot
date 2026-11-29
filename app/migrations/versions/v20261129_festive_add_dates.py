"""Allow captain-created dates within the approved 2026/2027 programme."""

VERSION = "2026-11-29-festive-add-dates-v1"


def upgrade(cur):
    # Keep the original seed migration immutable and retain run_date uniqueness.
    cur.execute("""
        ALTER TABLE festive_run_slots
            DROP CONSTRAINT IF EXISTS festive_run_slots_run_date_check;
        ALTER TABLE festive_run_slots
            ADD CONSTRAINT festive_run_slots_run_date_check
            CHECK (run_date BETWEEN DATE '2026-12-03' AND DATE '2027-01-03');
    """)
