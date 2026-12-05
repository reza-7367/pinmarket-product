from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_sale_unit_identity_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.measurement_unit_id IS DISTINCT FROM OLD.measurement_unit_id THEN
        RAISE EXCEPTION 'SaleUnit MeasurementUnit identity is immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_sale_unit_identity_guard
BEFORE UPDATE OF measurement_unit_id ON catalog_saleunit
FOR EACH ROW EXECUTE FUNCTION catalog_sale_unit_identity_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_sale_unit_identity_guard ON catalog_saleunit;
DROP FUNCTION IF EXISTS catalog_sale_unit_identity_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0046_catalog_owned_saleunit"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
