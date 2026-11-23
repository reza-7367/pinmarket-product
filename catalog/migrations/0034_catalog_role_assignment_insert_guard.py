from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_role_assignment_insert_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_setting('pinmarket.catalog_assignment_write', true) IS DISTINCT FROM 'on' THEN
        RAISE EXCEPTION 'Catalog role assignments may only be inserted through the governed service boundary';
    END IF;
    IF NEW.is_active IS NOT TRUE
       OR NEW.revoked_at IS NOT NULL
       OR NEW.revoked_by_id IS NOT NULL THEN
        RAISE EXCEPTION 'Catalog role assignments must be created active without revocation metadata';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_role_assignment_insert_guard
BEFORE INSERT ON catalog_catalogroleassignment
FOR EACH ROW EXECUTE FUNCTION catalog_role_assignment_insert_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_role_assignment_insert_guard ON catalog_catalogroleassignment;
DROP FUNCTION IF EXISTS catalog_role_assignment_insert_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0033_freeze_permission_registry_inserts"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
