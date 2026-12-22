VERSION = "2026-12-22-festival-practice-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE festival_practice_2027 (
            member_id serial PRIMARY KEY,
            first_name text NOT NULL DEFAULT 'Test volunteer',
            last_name text NOT NULL DEFAULT '',
            phone text NOT NULL DEFAULT 'Practice only',
            confirmed jsonb,
            duties jsonb NOT NULL DEFAULT '{}',
            revision bigint NOT NULL DEFAULT 1,
            draft jsonb, token text UNIQUE, expires timestamptz
        );
        INSERT INTO festival_practice_2027(first_name, confirmed) VALUES
        ('Test Alex', '{"slots":["Before the race","During the race"],"roles":["Parking","Route marshal"]}'),
        ('Test Sam', '{"slots":["During the race"],"roles":["Water point"]}'),
        ('Test Jo', '{"slots":["After the race"],"roles":["Setup and cleanup"]}');
    """)
