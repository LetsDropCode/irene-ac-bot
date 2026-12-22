VERSION = "2026-12-22-festival-history-v1"


def upgrade(cur):
    cur.execute("""
        CREATE TABLE festival_test_window_2027 (LIKE festival_window_2027 INCLUDING ALL);
        INSERT INTO festival_test_window_2027 SELECT * FROM festival_window_2027;
        CREATE TABLE festival_history_2027 (
            id bigserial PRIMARY KEY, occurred timestamptz NOT NULL DEFAULT clock_timestamp(),
            practice boolean NOT NULL, kind text NOT NULL, volunteer int,
            channel text NOT NULL DEFAULT coalesce(nullif(current_setting('festival.channel',true),''),'WhatsApp'),
            editor text DEFAULT nullif(current_setting('festival.editor',true),''),
            detail jsonb NOT NULL DEFAULT '{}'
        );
        CREATE INDEX festival_history_scope ON festival_history_2027(practice,id DESC);
        CREATE FUNCTION festival_duty_names_2027(mode boolean, assignments jsonb)
        RETURNS jsonb LANGUAGE sql STABLE AS $$
          SELECT jsonb_object_agg(a.key, coalesce(p.shifts->a.value->>'name',a.value))
          FROM festival_plan_2027 p CROSS JOIN LATERAL jsonb_each_text(assignments) a
          WHERE p.practice=mode
        $$;
        CREATE FUNCTION festival_record_2027() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            test boolean := TG_TABLE_NAME='festival_practice_2027';
            event text;
        BEGIN
            IF OLD.confirmed IS NULL AND NEW.confirmed IS NULL THEN RETURN NULL; END IF;
            IF NEW.confirmed IS NULL THEN event := 'Withdrawal';
            ELSIF OLD.confirmed IS NULL THEN event := 'Registration';
            ELSIF OLD.confirmed IS DISTINCT FROM NEW.confirmed THEN event := 'Preferences';
            ELSIF OLD.duties IS DISTINCT FROM NEW.duties THEN event := 'Assignment';
            ELSE RETURN NULL; END IF;
            INSERT INTO festival_history_2027(practice,kind,volunteer,detail)
            VALUES(test,event,coalesce(NEW.member_id,OLD.member_id),
                jsonb_build_object('before',festival_duty_names_2027(test,OLD.duties),
                'after',festival_duty_names_2027(test,NEW.duties),
                'roles',NEW.confirmed->'roles','previousRoles',OLD.confirmed->'roles',
                'slots',NEW.confirmed->'slots','previousSlots',OLD.confirmed->'slots'));
            RETURN NULL;
        END $$;
        CREATE TRIGGER festival_live_history AFTER INSERT OR UPDATE OR DELETE ON festival_volunteers_2027
            FOR EACH ROW EXECUTE FUNCTION festival_record_2027();
        CREATE TRIGGER festival_test_history AFTER INSERT OR UPDATE OR DELETE ON festival_practice_2027
            FOR EACH ROW EXECUTE FUNCTION festival_record_2027();
        INSERT INTO festival_history_2027(practice,kind,channel) VALUES(false,'Tracking began','System'),(true,'Tracking began','System');
        INSERT INTO festival_history_2027(practice,kind,channel,volunteer,detail)
        SELECT false,'Opening balance','System',member_id,jsonb_build_object('after',festival_duty_names_2027(false,duties),'roles',confirmed->'roles')
        FROM festival_volunteers_2027 WHERE confirmed IS NOT NULL
        UNION ALL
        SELECT true,'Opening balance','System',member_id,jsonb_build_object('after',festival_duty_names_2027(true,duties),'roles',confirmed->'roles')
        FROM festival_practice_2027 WHERE confirmed IS NOT NULL;
        CREATE FUNCTION festival_setup_history_2027() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME='festival_plan_2027' THEN
              INSERT INTO festival_history_2027(practice,kind,detail)
              SELECT NEW.practice,'Shift updated',jsonb_build_object('shift',key,'name',value->>'name','enabled',value->'enabled')
                FROM jsonb_each(NEW.shifts) WHERE value IS DISTINCT FROM OLD.shifts->key;
            ELSE
              INSERT INTO festival_history_2027(practice,kind,detail) VALUES(
                TG_TABLE_NAME='festival_test_window_2027','Schedule updated',
                jsonb_build_object('opens',NEW.opens,'closes',NEW.closes));
            END IF;
            RETURN NULL;
        END $$;
        CREATE TRIGGER festival_plan_history AFTER UPDATE ON festival_plan_2027
          FOR EACH ROW EXECUTE FUNCTION festival_setup_history_2027();
        CREATE TRIGGER festival_window_history AFTER UPDATE ON festival_window_2027
          FOR EACH ROW EXECUTE FUNCTION festival_setup_history_2027();
        CREATE TRIGGER festival_test_window_history AFTER UPDATE ON festival_test_window_2027
          FOR EACH ROW EXECUTE FUNCTION festival_setup_history_2027();
    """)
