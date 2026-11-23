from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def refuse_unclassified_product_revisions(apps, schema_editor):
    ProductRevision = apps.get_model("catalog", "ProductRevision")
    if ProductRevision.objects.using(schema_editor.connection.alias).exists():
        raise RuntimeError(
            "Catalog contains ProductRevision rows without a reviewed CategoryRevision. "
            "Migration stopped without assigning a guessed category."
        )


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_category_revision_parent_guard_fn() RETURNS trigger AS $$
DECLARE
    parent_category_id bigint;
    has_cycle boolean := false;
BEGIN
    IF NEW.parent_revision_id IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT category_id INTO parent_category_id
      FROM catalog_categoryrevision
     WHERE id = NEW.parent_revision_id;

    IF parent_category_id IS NULL OR parent_category_id = NEW.category_id THEN
        RAISE EXCEPTION 'A CategoryRevision must have a different Category as its parent';
    END IF;

    WITH RECURSIVE ancestors(id, category_id, parent_revision_id, path, cycle_found) AS (
        SELECT id, category_id, parent_revision_id,
               ARRAY[category_id]::bigint[],
               (category_id = NEW.category_id)
          FROM catalog_categoryrevision
         WHERE id = NEW.parent_revision_id
        UNION ALL
        SELECT p.id, p.category_id, p.parent_revision_id,
               a.path || p.category_id,
               (p.category_id = NEW.category_id OR p.category_id = ANY(a.path))
          FROM catalog_categoryrevision p
          JOIN ancestors a ON p.id = a.parent_revision_id
         WHERE NOT a.cycle_found
    )
    SELECT COALESCE(bool_or(cycle_found), false)
      INTO has_cycle
      FROM ancestors;

    IF has_cycle THEN
        RAISE EXCEPTION 'Category hierarchy cannot contain a cycle';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_category_revision_parent_guard
BEFORE INSERT OR UPDATE OF category_id, parent_revision_id
ON catalog_categoryrevision
FOR EACH ROW EXECUTE FUNCTION catalog_category_revision_parent_guard_fn();


CREATE OR REPLACE FUNCTION catalog_category_revision_owner_immutable_fn() RETURNS trigger AS $$
BEGIN
    IF NEW.category_id <> OLD.category_id THEN
        RAISE EXCEPTION 'CategoryRevision owner identity is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_category_revision_owner_immutable
BEFORE UPDATE OF category_id ON catalog_categoryrevision
FOR EACH ROW EXECUTE FUNCTION catalog_category_revision_owner_immutable_fn();


CREATE OR REPLACE FUNCTION catalog_category_revision_immutable_fn() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'PUBLISHED' THEN
        RAISE EXCEPTION 'Published Catalog revisions are immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_category_revision_immutable
BEFORE UPDATE OR DELETE ON catalog_categoryrevision
FOR EACH ROW EXECUTE FUNCTION catalog_category_revision_immutable_fn();


CREATE OR REPLACE FUNCTION catalog_category_current_revision_guard_fn() RETURNS trigger AS $$
DECLARE
    owner_category_id bigint;
    revision_status varchar(12);
BEGIN
    IF NEW.current_published_revision_id IS NOT NULL THEN
        SELECT category_id, status
          INTO owner_category_id, revision_status
          FROM catalog_categoryrevision
         WHERE id = NEW.current_published_revision_id;
        IF owner_category_id IS NULL
           OR owner_category_id <> NEW.id
           OR revision_status <> 'PUBLISHED' THEN
            RAISE EXCEPTION 'Category current revision pointer must reference its own published revision';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_category_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_category
FOR EACH ROW EXECUTE FUNCTION catalog_category_current_revision_guard_fn();


CREATE OR REPLACE FUNCTION catalog_validate_category_revision_publication_fn() RETURNS trigger AS $$
DECLARE
    parent_status varchar(12);
BEGIN
    IF NEW.status = 'PUBLISHED' THEN
        IF NEW.parent_revision_id IS NOT NULL THEN
            SELECT status INTO parent_status
              FROM catalog_categoryrevision
             WHERE id = NEW.parent_revision_id;
            IF parent_status IS DISTINCT FROM 'PUBLISHED' THEN
                RAISE EXCEPTION 'A published CategoryRevision requires its exact parent revision to be published';
            END IF;
            IF EXISTS (
                SELECT 1 FROM catalog_productrevision
                 WHERE category_revision_id = NEW.parent_revision_id
                   AND status = 'PUBLISHED'
            ) THEN
                RAISE EXCEPTION 'A CategoryRevision used as a published Product main category cannot gain a child';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER catalog_category_revision_publication_guard
AFTER INSERT OR UPDATE ON catalog_categoryrevision
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION catalog_validate_category_revision_publication_fn();


CREATE OR REPLACE FUNCTION catalog_validate_product_category_publication_fn() RETURNS trigger AS $$
DECLARE
    category_status varchar(12);
BEGIN
    IF NEW.status = 'PUBLISHED' THEN
        SELECT status INTO category_status
          FROM catalog_categoryrevision
         WHERE id = NEW.category_revision_id;
        IF category_status IS DISTINCT FROM 'PUBLISHED' THEN
            RAISE EXCEPTION 'A published ProductRevision requires its exact CategoryRevision to be published';
        END IF;
        IF EXISTS (
            SELECT 1 FROM catalog_categoryrevision
             WHERE parent_revision_id = NEW.category_revision_id
               AND status = 'PUBLISHED'
        ) THEN
            RAISE EXCEPTION 'A Product main category must be a leaf CategoryRevision';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER catalog_product_category_publication_guard
AFTER INSERT OR UPDATE ON catalog_productrevision
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION catalog_validate_product_category_publication_fn();
"""


REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_product_category_publication_guard ON catalog_productrevision;
DROP FUNCTION IF EXISTS catalog_validate_product_category_publication_fn();
DROP TRIGGER IF EXISTS catalog_category_revision_publication_guard ON catalog_categoryrevision;
DROP FUNCTION IF EXISTS catalog_validate_category_revision_publication_fn();
DROP TRIGGER IF EXISTS catalog_category_current_revision_guard ON catalog_category;
DROP FUNCTION IF EXISTS catalog_category_current_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_category_revision_immutable ON catalog_categoryrevision;
DROP FUNCTION IF EXISTS catalog_category_revision_immutable_fn();
DROP TRIGGER IF EXISTS catalog_category_revision_owner_immutable ON catalog_categoryrevision;
DROP FUNCTION IF EXISTS catalog_category_revision_owner_immutable_fn();
DROP TRIGGER IF EXISTS catalog_category_revision_parent_guard ON catalog_categoryrevision;
DROP FUNCTION IF EXISTS catalog_category_revision_parent_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Category",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="created_catalog_categories", to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "ordering": ("id",),
                "verbose_name": "هویت دسته‌بندی",
                "verbose_name_plural": "هویت دسته‌بندی‌ها",
            },
        ),
        migrations.CreateModel(
            name="CategoryRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(
                    choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")],
                    default="DRAFT", max_length=12,
                )),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("name", models.CharField(max_length=250)),
                ("description", models.TextField(blank=True)),
                ("category", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="revisions", to="catalog.category",
                )),
                ("created_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="+", to=settings.AUTH_USER_MODEL,
                )),
                ("parent_revision", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name="child_revisions", to="catalog.categoryrevision",
                )),
                ("published_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="+", to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "ordering": ("category_id", "revision_number"),
                "verbose_name": "نسخه دسته‌بندی",
                "verbose_name_plural": "نسخه‌های دسته‌بندی",
            },
        ),
        migrations.AddConstraint(
            model_name="categoryrevision",
            constraint=models.UniqueConstraint(
                fields=("category", "revision_number"),
                name="catalog_category_revision_number_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="categoryrevision",
            constraint=models.CheckConstraint(
                condition=models.Q(revision_number__gt=0),
                name="catalog_category_revision_number_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="categoryrevision",
            constraint=models.CheckConstraint(
                condition=models.Q(status="DRAFT", published_at__isnull=True)
                | models.Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_category_revision_publish_timestamp",
            ),
        ),
        migrations.AddField(
            model_name="category",
            name="current_published_revision",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="catalog.categoryrevision",
            ),
        ),
        migrations.AddField(
            model_name="productrevision",
            name="category_revision",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="product_revisions", to="catalog.categoryrevision",
            ),
        ),
        migrations.RunPython(refuse_unclassified_product_revisions, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="productrevision",
            name="category_revision",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="product_revisions", to="catalog.categoryrevision",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
