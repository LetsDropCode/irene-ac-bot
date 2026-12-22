VERSION = "2026-12-22-festival-duties-v1"


def upgrade(cur):
    cur.execute("""
        CREATE SEQUENCE festival_revision_2027;
        ALTER TABLE festival_volunteers_2027
            ADD COLUMN duties JSONB NOT NULL DEFAULT '{}',
            ADD COLUMN revision BIGINT NOT NULL DEFAULT nextval('festival_revision_2027');
        ALTER SEQUENCE festival_revision_2027 OWNED BY festival_volunteers_2027.revision;
    """)
    cur.execute("""
        CREATE TABLE festival_window_2027 (
            singleton boolean PRIMARY KEY DEFAULT TRUE CHECK (singleton),
            opens timestamptz, closes timestamptz,
            revision bigint NOT NULL DEFAULT 1,
            CHECK ((opens IS NULL AND closes IS NULL) OR
                   (opens IS NOT NULL AND closes IS NOT NULL AND opens < closes
                    AND closes <= TIMESTAMPTZ '2027-03-23 00:00:00+02'))
        );
        INSERT INTO festival_window_2027 DEFAULT VALUES;
    """)
