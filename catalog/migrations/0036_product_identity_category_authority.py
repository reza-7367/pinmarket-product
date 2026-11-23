from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q

FORWARD_SQL = r"""
ALTER TABLE catalog_product
    ADD CONSTRAINT catalog_product_category_required
    CHECK (category_id IS NOT NULL) NOT VALID;

CREATE OR REPLACE FUNCTION catalog_product_category_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.category_id IS DISTINCT FROM OLD.category_id THEN
        RAISE EXCEPTION 'Product category changes require the separately governed transfer workflow';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_product_category_immutable
BEFORE UPDATE OF category_id ON catalog_product
FOR EACH ROW EXECUTE FUNCTION catalog_product_category_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_product_revision_category_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_product_category_id bigint;
    v_revision_category_id bigint;
BEGIN
    SELECT category_id INTO v_product_category_id FROM catalog_product WHERE id = NEW.product_id;
    SELECT category_id INTO v_revision_category_id FROM catalog_categoryrevision WHERE id = NEW.category_revision_id;
    IF v_product_category_id IS NULL OR v_revision_category_id IS NULL
       OR v_product_category_id <> v_revision_category_id THEN
        RAISE EXCEPTION 'ProductRevision CategoryRevision must belong to the Product identity category';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_product_revision_category_guard
BEFORE INSERT OR UPDATE OF product_id, category_revision_id
ON catalog_productrevision
FOR EACH ROW EXECUTE FUNCTION catalog_product_revision_category_guard_fn();
"""
REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_product_revision_category_guard ON catalog_productrevision;
DROP FUNCTION IF EXISTS catalog_product_revision_category_guard_fn();
DROP TRIGGER IF EXISTS catalog_product_category_immutable ON catalog_product;
DROP FUNCTION IF EXISTS catalog_product_category_immutable_fn();
ALTER TABLE catalog_product DROP CONSTRAINT IF EXISTS catalog_product_category_required;
"""

def install_guards(apps, schema_editor):
    Product = apps.get_model("catalog", "Product")
    constraint = models.CheckConstraint(condition=~Q(category__isnull=True), name="catalog_product_category_required")
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(FORWARD_SQL)
    else:
        schema_editor.add_constraint(Product, constraint)

def remove_guards(apps, schema_editor):
    Product = apps.get_model("catalog", "Product")
    constraint = models.CheckConstraint(condition=~Q(category__isnull=True), name="catalog_product_category_required")
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(REVERSE_SQL)
    else:
        schema_editor.remove_constraint(Product, constraint)

class Migration(migrations.Migration):
    dependencies = [("catalog", "0035_category_parent_edge_serialization")]
    operations = [
        migrations.AddField(
            model_name="product",
            name="category",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="products",
                to="catalog.category",
                null=True,
            ),
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(install_guards, remove_guards)],
            state_operations=[
                migrations.AddConstraint(
                    model_name="product",
                    constraint=models.CheckConstraint(
                        condition=~Q(category__isnull=True),
                        name="catalog_product_category_required",
                    ),
                ),
            ],
        ),
    ]
