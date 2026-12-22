VERSION = "2026-12-22-festival-responses-v1"


def upgrade(cur):
    cur.execute("""
        ALTER TABLE festival_volunteers_2027 ADD COLUMN alert_phone text;
        ALTER TABLE festival_plan_2027 ADD COLUMN notify_volunteers boolean NOT NULL DEFAULT true,
            ADD COLUMN notify_leads boolean NOT NULL DEFAULT true;
        CREATE TABLE festival_contacts_2027 (
            practice boolean, phone text, name text NOT NULL, area text NOT NULL,
            active boolean NOT NULL DEFAULT true, opted boolean NOT NULL DEFAULT false,
            PRIMARY KEY(practice,phone)
        );
        CREATE TABLE festival_offers_2027 (
            id bigserial PRIMARY KEY, practice boolean NOT NULL, volunteer integer NOT NULL,
            slot text NOT NULL, duty text NOT NULL, label text NOT NULL,
            status text NOT NULL DEFAULT 'Pending', changed timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX festival_current_offer ON festival_offers_2027(practice,volunteer,slot)
            WHERE status IN ('Pending','Accepted');
        INSERT INTO festival_offers_2027(practice,volunteer,slot,duty,label)
        SELECT practice,member_id,k.key,k.value,coalesce(p.shifts->k.value->>'name',k.value)
        FROM (SELECT false AS practice,member_id,duties FROM festival_volunteers_2027
              UNION ALL SELECT true,member_id,duties FROM festival_practice_2027) r
        JOIN festival_plan_2027 p USING(practice) CROSS JOIN LATERAL jsonb_each_text(r.duties) k;
        CREATE TABLE festival_alerts_2027 (
            id bigserial PRIMARY KEY, practice boolean NOT NULL, volunteer integer NOT NULL,
            offer bigint REFERENCES festival_offers_2027(id), kind text NOT NULL, message text NOT NULL,
            recipient text NOT NULL, status text NOT NULL, created timestamptz NOT NULL DEFAULT now(),
            seen boolean NOT NULL DEFAULT false, provider_id text
        );
        CREATE INDEX festival_alerts_scope ON festival_alerts_2027(practice,id DESC);
    """)
