from django.db import migrations, models
import django.db.models.deletion


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_product_brand_revision_guard_fn()
RETURNS trigger AS $$
DECLARE
    brand_revision_status varchar(12);
BEGIN
    IF NEW.brand_revision_id IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT status
      INTO brand_revision_status
      FROM catalog_brandrevision
     WHERE id = NEW.brand_revision_id;

    IF brand_revision_status IS NULL THEN
        RAISE EXCEPTION 'ProductRevision brand revision does not exist';
    END IF;

    IF NEW.status = 'PUBLISHED'
       AND brand_revision_status <> 'PUBLISHED' THEN
        RAISE EXCEPTION 'A published ProductRevision must pin a published BrandRevision';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_product_brand_revision_guard
BEFORE INSERT OR UPDATE
ON catalog_productrevision
FOR EACH ROW
EXECUTE FUNCTION catalog_product_brand_revision_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_product_brand_revision_guard
ON catalog_productrevision;
DROP FUNCTION IF EXISTS catalog_product_brand_revision_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0024_product_relationship"),
    ]

    operations = [
        migrations.AddField(
            model_name="productrevision",
            name="brand_revision",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="product_revisions",
                to="catalog.brandrevision",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
