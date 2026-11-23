from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION measurement_unit_identity_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    max_revision integer;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.dimension_id IS DISTINCT FROM OLD.dimension_id
           OR NEW.code IS DISTINCT FROM OLD.code
           OR NEW.is_base_unit IS DISTINCT FROM OLD.is_base_unit THEN
            RAISE EXCEPTION 'MeasurementUnit dimension, code and base-unit identity are immutable';
        END IF;
        IF OLD.is_base_unit AND OLD.is_active AND NOT NEW.is_active THEN
            RAISE EXCEPTION 'A dimension base unit cannot be deactivated';
        END IF;
        IF OLD.current_published_revision_id IS NOT NULL
           AND NEW.current_published_revision_id IS NULL THEN
            RAISE EXCEPTION 'MeasurementUnit current revision pointer cannot be cleared';
        END IF;
        IF NEW.last_revision_number < OLD.last_revision_number THEN
            RAISE EXCEPTION 'MeasurementUnit revision sequence counter cannot decrease';
        END IF;
        IF NEW.last_revision_number > OLD.last_revision_number THEN
            SELECT COALESCE(MAX(revision_number), 0) INTO max_revision
              FROM measurement_measurementunitrevision
             WHERE measurement_unit_id = OLD.id;
            IF NEW.last_revision_number <> max_revision THEN
                RAISE EXCEPTION 'MeasurementUnit revision sequence counter must match a newly inserted revision';
            END IF;
        END IF;
    END IF;
    IF btrim(NEW.code) = '' THEN
        RAISE EXCEPTION 'MeasurementUnit code cannot be empty';
    END IF;
    IF NEW.is_active AND NEW.current_published_revision_id IS NULL THEN
        RAISE EXCEPTION 'An active MeasurementUnit requires a current published revision';
    END IF;
    RETURN NEW;
END;
$$;
"""


REVERSE_SQL = r"""
CREATE OR REPLACE FUNCTION measurement_unit_identity_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    max_revision integer;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.dimension_id IS DISTINCT FROM OLD.dimension_id
           OR NEW.code IS DISTINCT FROM OLD.code
           OR NEW.is_base_unit IS DISTINCT FROM OLD.is_base_unit THEN
            RAISE EXCEPTION 'MeasurementUnit dimension, code and base-unit identity are immutable';
        END IF;
        IF OLD.is_base_unit AND NOT NEW.is_active THEN
            RAISE EXCEPTION 'A dimension base unit cannot be deactivated';
        END IF;
        IF OLD.current_published_revision_id IS NOT NULL
           AND NEW.current_published_revision_id IS NULL THEN
            RAISE EXCEPTION 'MeasurementUnit current revision pointer cannot be cleared';
        END IF;
        IF NEW.last_revision_number < OLD.last_revision_number THEN
            RAISE EXCEPTION 'MeasurementUnit revision sequence counter cannot decrease';
        END IF;
        IF NEW.last_revision_number > OLD.last_revision_number THEN
            SELECT COALESCE(MAX(revision_number), 0) INTO max_revision
              FROM measurement_measurementunitrevision
             WHERE measurement_unit_id = OLD.id;
            IF NEW.last_revision_number <> max_revision THEN
                RAISE EXCEPTION 'MeasurementUnit revision sequence counter must match a newly inserted revision';
            END IF;
        END IF;
    END IF;
    IF btrim(NEW.code) = '' THEN
        RAISE EXCEPTION 'MeasurementUnit code cannot be empty';
    END IF;
    IF NEW.is_active AND NEW.current_published_revision_id IS NULL THEN
        RAISE EXCEPTION 'An active MeasurementUnit requires a current published revision';
    END IF;
    RETURN NEW;
END;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("measurement", "0002_measurement_unit_revisions"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
