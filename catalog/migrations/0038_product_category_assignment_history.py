from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid
from django.db.models import F, Q


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_product_category_assignment_insert_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_current_category_id bigint;
    v_table_owner name;
BEGIN
    IF NEW.assignment_type = 'INITIAL' THEN
        IF pg_trigger_depth() < 2 THEN
            RAISE EXCEPTION 'Initial Product Category history is created only by the Product insert trigger';
        END IF;
        SELECT category_id INTO v_current_category_id
          FROM catalog_product WHERE id = NEW.product_id;
        IF v_current_category_id IS DISTINCT FROM NEW.category_id
           OR NOT EXISTS (
               SELECT 1 FROM catalog_product
                WHERE id = NEW.product_id
                  AND created_by_id IS NOT DISTINCT FROM NEW.assigned_by_id
           ) THEN
            RAISE EXCEPTION 'Initial Product Category history does not match its Product';
        END IF;
        RETURN NEW;
    ELSIF NEW.assignment_type = 'TRANSFER' THEN
        SELECT pg_get_userbyid(relowner) INTO v_table_owner
          FROM pg_class WHERE oid = TG_RELID;
        IF current_user <> v_table_owner THEN
            RAISE EXCEPTION 'Product Category transfer history requires the privileged verifier';
        END IF;
        SELECT category_id INTO v_current_category_id
          FROM catalog_product WHERE id = NEW.product_id FOR UPDATE;
        IF v_current_category_id IS DISTINCT FROM NEW.previous_category_id THEN
            RAISE EXCEPTION 'Product Category transfer history has a stale source Category';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Unsupported Product Category assignment type';
END;
$$;

CREATE TRIGGER catalog_product_category_assignment_insert_guard
BEFORE INSERT ON catalog_productcategoryassignment
FOR EACH ROW EXECUTE FUNCTION catalog_product_category_assignment_insert_guard_fn();

CREATE OR REPLACE FUNCTION catalog_product_category_assignment_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Product Category assignment history is append-only';
END;
$$;
CREATE TRIGGER catalog_product_category_assignment_immutable
BEFORE UPDATE OR DELETE ON catalog_productcategoryassignment
FOR EACH ROW EXECUTE FUNCTION catalog_product_category_assignment_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_product_category_initial_assignment_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO catalog_productcategoryassignment
        (event_id, assignment_type, created_at, assigned_by_id, product_id, category_id, previous_category_id)
    VALUES
        (gen_random_uuid(), 'INITIAL', clock_timestamp(), NEW.created_by_id, NEW.id, NEW.category_id, NULL);
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_product_category_initial_assignment
AFTER INSERT ON catalog_product
FOR EACH ROW EXECUTE FUNCTION catalog_product_category_initial_assignment_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_product_category_initial_assignment ON catalog_product;
DROP FUNCTION IF EXISTS catalog_product_category_initial_assignment_fn();
DROP TRIGGER IF EXISTS catalog_product_category_assignment_immutable ON catalog_productcategoryassignment;
DROP FUNCTION IF EXISTS catalog_product_category_assignment_immutable_fn();
DROP TRIGGER IF EXISTS catalog_product_category_assignment_insert_guard ON catalog_productcategoryassignment;
DROP FUNCTION IF EXISTS catalog_product_category_assignment_insert_guard_fn();
"""


def install_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(FORWARD_SQL)


def remove_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0037_product_category_required_model_state"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProductCategoryAssignment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("assignment_type", models.CharField(choices=[("INITIAL", "انتساب اولیه"), ("TRANSFER", "انتقال دسته‌بندی")], max_length=12)),
                ("event_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("assigned_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="product_category_assignments", to=settings.AUTH_USER_MODEL)),
                ("category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="product_assignments", to="catalog.category")),
                ("previous_category", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="outgoing_product_assignments", to="catalog.category")),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="category_assignments", to="catalog.product")),
            ],
            options={"ordering": ("product_id", "created_at", "pk")},
        ),
        migrations.AddConstraint(
            model_name="productcategoryassignment",
            constraint=models.CheckConstraint(
                condition=(Q(assignment_type="INITIAL", previous_category__isnull=True) | (Q(assignment_type="TRANSFER", previous_category__isnull=False) & ~Q(category=F("previous_category")))),
                name="catalog_product_category_assignment_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="productcategoryassignment",
            constraint=models.UniqueConstraint(fields=("product",), condition=Q(assignment_type="INITIAL"), name="catalog_product_category_initial_uniq"),
        ),
        migrations.AddIndex(
            model_name="productcategoryassignment",
            index=models.Index(fields=["product", "created_at"], name="catalog_prod_cat_assign_time_idx"),
        ),
        migrations.RunPython(install_triggers, remove_triggers),
    ]
