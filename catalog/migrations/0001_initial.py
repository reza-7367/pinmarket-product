from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.db.models import F, Q


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_check_variant_model_parent() RETURNS trigger AS $$
DECLARE
    model_product_id bigint;
    prior_revision_count bigint;
BEGIN
    SELECT COUNT(*) INTO prior_revision_count
      FROM catalog_productvariantrevision
     WHERE product_variant_id = NEW.id
       AND sale_unit_id <> NEW.sale_unit_id;
    IF prior_revision_count > 0 THEN
        RAISE EXCEPTION 'ProductVariant SaleUnit cannot change after revisions exist';
    END IF;
    IF NEW.product_model_id IS NOT NULL THEN
        SELECT product_id INTO model_product_id
        FROM catalog_productmodel WHERE id = NEW.product_model_id;
        IF model_product_id IS NULL OR model_product_id <> NEW.product_id THEN
            RAISE EXCEPTION 'ProductVariant.product_model must belong to the same Product';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_variant_model_parent_guard
BEFORE INSERT OR UPDATE OF product_id, product_model_id, sale_unit_id ON catalog_productvariant
FOR EACH ROW EXECUTE FUNCTION catalog_check_variant_model_parent();


CREATE OR REPLACE FUNCTION catalog_prevent_identity_parent_reassignment() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'catalog_productmodel' AND NEW.product_id <> OLD.product_id THEN
        RAISE EXCEPTION 'ProductModel parent Product is immutable';
    ELSIF TG_TABLE_NAME = 'catalog_productvariant'
       AND (NEW.product_id <> OLD.product_id
            OR NEW.product_model_id IS DISTINCT FROM OLD.product_model_id
            OR NEW.sale_unit_id <> OLD.sale_unit_id) THEN
        RAISE EXCEPTION 'ProductVariant parent identities and SaleUnit are immutable';
    ELSIF TG_TABLE_NAME = 'catalog_productrevision' AND NEW.product_id <> OLD.product_id THEN
        RAISE EXCEPTION 'ProductRevision owner identity is immutable';
    ELSIF TG_TABLE_NAME = 'catalog_productmodelrevision'
       AND NEW.product_model_id <> OLD.product_model_id THEN
        RAISE EXCEPTION 'ProductModelRevision owner identity is immutable';
    ELSIF TG_TABLE_NAME = 'catalog_productvariantrevision'
       AND NEW.product_variant_id <> OLD.product_variant_id THEN
        RAISE EXCEPTION 'ProductVariantRevision owner identity is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_model_identity_parent_immutable
BEFORE UPDATE OF product_id ON catalog_productmodel
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_identity_parent_reassignment();
CREATE TRIGGER catalog_variant_identity_parent_immutable
BEFORE UPDATE OF product_id, product_model_id, sale_unit_id ON catalog_productvariant
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_identity_parent_reassignment();
CREATE TRIGGER catalog_product_revision_owner_immutable
BEFORE UPDATE OF product_id ON catalog_productrevision
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_identity_parent_reassignment();
CREATE TRIGGER catalog_model_revision_owner_immutable
BEFORE UPDATE OF product_model_id ON catalog_productmodelrevision
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_identity_parent_reassignment();
CREATE TRIGGER catalog_variant_revision_owner_immutable
BEFORE UPDATE OF product_variant_id ON catalog_productvariantrevision
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_identity_parent_reassignment();


CREATE OR REPLACE FUNCTION catalog_check_model_revision_parent() RETURNS trigger AS $$
DECLARE
    model_product_id bigint;
    revision_product_id bigint;
BEGIN
    SELECT product_id INTO model_product_id
    FROM catalog_productmodel WHERE id = NEW.product_model_id;
    SELECT product_id INTO revision_product_id
    FROM catalog_productrevision WHERE id = NEW.product_revision_id;
    IF model_product_id IS NULL OR revision_product_id IS NULL
       OR model_product_id <> revision_product_id THEN
        RAISE EXCEPTION 'ProductModelRevision must pin a ProductRevision of its own Product';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_model_revision_parent_guard
BEFORE INSERT OR UPDATE OF product_model_id, product_revision_id ON catalog_productmodelrevision
FOR EACH ROW EXECUTE FUNCTION catalog_check_model_revision_parent();


CREATE OR REPLACE FUNCTION catalog_check_variant_revision_parent() RETURNS trigger AS $$
DECLARE
    variant_product_id bigint;
    variant_model_id bigint;
    variant_sale_unit_id bigint;
    revision_product_id bigint;
    pinned_model_id bigint;
    pinned_product_revision_id bigint;
    prior_sale_unit_id bigint;
BEGIN
    SELECT product_id, product_model_id, sale_unit_id
      INTO variant_product_id, variant_model_id, variant_sale_unit_id
      FROM catalog_productvariant WHERE id = NEW.product_variant_id;
    SELECT product_id INTO revision_product_id
      FROM catalog_productrevision WHERE id = NEW.product_revision_id;

    IF variant_product_id IS NULL OR revision_product_id IS NULL
       OR variant_product_id <> revision_product_id
       OR variant_sale_unit_id <> NEW.sale_unit_id THEN
        RAISE EXCEPTION 'ProductVariantRevision must pin a ProductRevision of its own Product';
    END IF;

    IF variant_model_id IS NULL THEN
        IF NEW.product_model_revision_id IS NOT NULL THEN
            RAISE EXCEPTION 'A model-independent Variant cannot pin a ProductModelRevision';
        END IF;
    ELSE
        IF NEW.product_model_revision_id IS NULL THEN
            RAISE EXCEPTION 'A model-based Variant must pin its exact ProductModelRevision';
        END IF;
        SELECT product_model_id, product_revision_id
          INTO pinned_model_id, pinned_product_revision_id
          FROM catalog_productmodelrevision
         WHERE id = NEW.product_model_revision_id;
        IF pinned_model_id IS NULL OR pinned_model_id <> variant_model_id
           OR pinned_product_revision_id <> NEW.product_revision_id THEN
            RAISE EXCEPTION 'ProductVariantRevision model pin is inconsistent with its Variant/Product revision';
        END IF;
    END IF;

    SELECT sale_unit_id INTO prior_sale_unit_id
      FROM catalog_productvariantrevision
     WHERE product_variant_id = NEW.product_variant_id
       AND id <> COALESCE(NEW.id, 0)
     ORDER BY revision_number
     LIMIT 1;
    IF prior_sale_unit_id IS NOT NULL AND prior_sale_unit_id <> NEW.sale_unit_id THEN
        RAISE EXCEPTION 'A ProductVariant SaleUnit is stable; create a new Variant for a different sale basis';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_variant_revision_parent_guard
BEFORE INSERT OR UPDATE OF product_variant_id, product_revision_id, product_model_revision_id, sale_unit_id
ON catalog_productvariantrevision
FOR EACH ROW EXECUTE FUNCTION catalog_check_variant_revision_parent();


CREATE OR REPLACE FUNCTION catalog_prevent_published_revision_mutation() RETURNS trigger AS $$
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

CREATE TRIGGER catalog_product_revision_immutable
BEFORE UPDATE OR DELETE ON catalog_productrevision
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_published_revision_mutation();
CREATE TRIGGER catalog_model_revision_immutable
BEFORE UPDATE OR DELETE ON catalog_productmodelrevision
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_published_revision_mutation();
CREATE TRIGGER catalog_variant_revision_immutable
BEFORE UPDATE OR DELETE ON catalog_productvariantrevision
FOR EACH ROW EXECUTE FUNCTION catalog_prevent_published_revision_mutation();


CREATE OR REPLACE FUNCTION catalog_check_current_revision_pointer() RETURNS trigger AS $$
DECLARE
    pointer_product_id bigint;
    pointer_model_id bigint;
    pointer_variant_id bigint;
    pointer_status varchar(12);
BEGIN
    IF TG_TABLE_NAME = 'catalog_product' THEN
        IF NEW.current_published_revision_id IS NOT NULL THEN
            SELECT product_id, status INTO pointer_product_id, pointer_status
              FROM catalog_productrevision WHERE id = NEW.current_published_revision_id;
            IF pointer_product_id IS NULL OR pointer_product_id <> NEW.id OR pointer_status <> 'PUBLISHED' THEN
                RAISE EXCEPTION 'Product current revision pointer must reference its own published revision';
            END IF;
        END IF;
    ELSIF TG_TABLE_NAME = 'catalog_productmodel' THEN
        IF NEW.current_published_revision_id IS NOT NULL THEN
            SELECT product_model_id, status INTO pointer_model_id, pointer_status
              FROM catalog_productmodelrevision WHERE id = NEW.current_published_revision_id;
            IF pointer_model_id IS NULL OR pointer_model_id <> NEW.id OR pointer_status <> 'PUBLISHED' THEN
                RAISE EXCEPTION 'ProductModel current revision pointer must reference its own published revision';
            END IF;
        END IF;
    ELSE
        IF NEW.current_published_revision_id IS NOT NULL THEN
            SELECT product_variant_id, status INTO pointer_variant_id, pointer_status
              FROM catalog_productvariantrevision WHERE id = NEW.current_published_revision_id;
            IF pointer_variant_id IS NULL OR pointer_variant_id <> NEW.id OR pointer_status <> 'PUBLISHED' THEN
                RAISE EXCEPTION 'ProductVariant current revision pointer must reference its own published revision';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_product_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_product
FOR EACH ROW EXECUTE FUNCTION catalog_check_current_revision_pointer();
CREATE TRIGGER catalog_model_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_productmodel
FOR EACH ROW EXECUTE FUNCTION catalog_check_current_revision_pointer();
CREATE TRIGGER catalog_variant_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_productvariant
FOR EACH ROW EXECUTE FUNCTION catalog_check_current_revision_pointer();

CREATE OR REPLACE FUNCTION catalog_validate_published_revision_dependencies() RETURNS trigger AS $$
DECLARE
    parent_status varchar(12);
    model_revision_status varchar(12);
    has_published_variant boolean;
    variant_model_id bigint;
BEGIN
    IF TG_TABLE_NAME = 'catalog_productrevision' THEN
        IF NEW.status = 'PUBLISHED' THEN
            SELECT EXISTS (
                SELECT 1
                  FROM catalog_productvariantrevision pvr
                  JOIN catalog_productvariant pv ON pv.id = pvr.product_variant_id
                 WHERE pvr.product_revision_id = NEW.id
                   AND pv.product_id = NEW.product_id
                   AND pvr.status = 'PUBLISHED'
            ) INTO has_published_variant;
            IF NOT has_published_variant THEN
                RAISE EXCEPTION 'A ProductRevision requires at least one published ProductVariantRevision';
            END IF;
        END IF;
    ELSIF TG_TABLE_NAME = 'catalog_productmodelrevision' THEN
        IF NEW.status = 'PUBLISHED' THEN
            SELECT status INTO parent_status
              FROM catalog_productrevision WHERE id = NEW.product_revision_id;
            IF parent_status IS DISTINCT FROM 'PUBLISHED' THEN
                RAISE EXCEPTION 'A published ProductModelRevision requires its exact ProductRevision to be published';
            END IF;
        END IF;
    ELSE
        IF NEW.status = 'PUBLISHED' THEN
            SELECT status INTO parent_status
              FROM catalog_productrevision WHERE id = NEW.product_revision_id;
            IF parent_status IS DISTINCT FROM 'PUBLISHED' THEN
                RAISE EXCEPTION 'A published ProductVariantRevision requires its exact ProductRevision to be published';
            END IF;
            SELECT product_model_id INTO variant_model_id
              FROM catalog_productvariant WHERE id = NEW.product_variant_id;
            IF variant_model_id IS NOT NULL THEN
                SELECT status INTO model_revision_status
                  FROM catalog_productmodelrevision WHERE id = NEW.product_model_revision_id;
                IF model_revision_status IS DISTINCT FROM 'PUBLISHED' THEN
                    RAISE EXCEPTION 'A published ProductVariantRevision requires its exact ProductModelRevision to be published';
                END IF;
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER catalog_product_revision_publication_dependencies
AFTER INSERT OR UPDATE ON catalog_productrevision
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION catalog_validate_published_revision_dependencies();
CREATE CONSTRAINT TRIGGER catalog_model_revision_publication_dependencies
AFTER INSERT OR UPDATE ON catalog_productmodelrevision
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION catalog_validate_published_revision_dependencies();
CREATE CONSTRAINT TRIGGER catalog_variant_revision_publication_dependencies
AFTER INSERT OR UPDATE ON catalog_productvariantrevision
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION catalog_validate_published_revision_dependencies();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_variant_revision_owner_immutable ON catalog_productvariantrevision;
DROP TRIGGER IF EXISTS catalog_model_revision_owner_immutable ON catalog_productmodelrevision;
DROP TRIGGER IF EXISTS catalog_product_revision_owner_immutable ON catalog_productrevision;
DROP TRIGGER IF EXISTS catalog_variant_identity_parent_immutable ON catalog_productvariant;
DROP TRIGGER IF EXISTS catalog_model_identity_parent_immutable ON catalog_productmodel;
DROP FUNCTION IF EXISTS catalog_prevent_identity_parent_reassignment();
DROP TRIGGER IF EXISTS catalog_variant_revision_publication_dependencies ON catalog_productvariantrevision;
DROP TRIGGER IF EXISTS catalog_model_revision_publication_dependencies ON catalog_productmodelrevision;
DROP TRIGGER IF EXISTS catalog_product_revision_publication_dependencies ON catalog_productrevision;
DROP FUNCTION IF EXISTS catalog_validate_published_revision_dependencies();
DROP TRIGGER IF EXISTS catalog_variant_current_revision_guard ON catalog_productvariant;
DROP TRIGGER IF EXISTS catalog_model_current_revision_guard ON catalog_productmodel;
DROP TRIGGER IF EXISTS catalog_product_current_revision_guard ON catalog_product;
DROP FUNCTION IF EXISTS catalog_check_current_revision_pointer();
DROP TRIGGER IF EXISTS catalog_variant_revision_immutable ON catalog_productvariantrevision;
DROP TRIGGER IF EXISTS catalog_model_revision_immutable ON catalog_productmodelrevision;
DROP TRIGGER IF EXISTS catalog_product_revision_immutable ON catalog_productrevision;
DROP FUNCTION IF EXISTS catalog_prevent_published_revision_mutation();
DROP TRIGGER IF EXISTS catalog_variant_revision_parent_guard ON catalog_productvariantrevision;
DROP FUNCTION IF EXISTS catalog_check_variant_revision_parent();
DROP TRIGGER IF EXISTS catalog_model_revision_parent_guard ON catalog_productmodelrevision;
DROP FUNCTION IF EXISTS catalog_check_model_revision_parent();
DROP TRIGGER IF EXISTS catalog_variant_model_parent_guard ON catalog_productvariant;
DROP FUNCTION IF EXISTS catalog_check_variant_model_parent();
"""


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("measurement", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Product",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_products", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("id",), "verbose_name": "هویت محصول", "verbose_name_plural": "هویت محصولات"},
        ),
        migrations.CreateModel(
            name="ProductModel",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_product_models", to=settings.AUTH_USER_MODEL)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="models", to="catalog.product")),
            ],
            options={"ordering": ("product_id", "id"), "verbose_name": "هویت مدل محصول", "verbose_name_plural": "هویت مدل‌های محصول"},
        ),
        migrations.CreateModel(
            name="ProductVariant",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_product_variants", to=settings.AUTH_USER_MODEL)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="variants", to="catalog.product")),
                ("product_model", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="variants", to="catalog.productmodel")),
                ("sale_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="catalog_variants", to="measurement.saleunit")),
            ],
            options={"ordering": ("product_id", "id"), "verbose_name": "هویت گونه محصول", "verbose_name_plural": "هویت گونه‌های محصول"},
        ),
        migrations.CreateModel(
            name="ProductRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("name", models.CharField(max_length=250)),
                ("description", models.TextField(blank=True)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revisions", to="catalog.product")),
            ],
            options={"ordering": ("product_id", "revision_number"), "verbose_name": "نسخه محصول", "verbose_name_plural": "نسخه‌های محصول"},
        ),
        migrations.CreateModel(
            name="ProductModelRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("name", models.CharField(max_length=250)),
                ("model_code", models.CharField(blank=True, max_length=120)),
                ("description", models.TextField(blank=True)),
                ("product_model", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revisions", to="catalog.productmodel")),
                ("product_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="model_revisions", to="catalog.productrevision")),
            ],
            options={"ordering": ("product_model_id", "revision_number"), "verbose_name": "نسخه مدل محصول", "verbose_name_plural": "نسخه‌های مدل محصول"},
        ),
        migrations.CreateModel(
            name="ProductVariantRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("name", models.CharField(blank=True, max_length=250)),
                ("minimum_quantity", models.DecimalField(decimal_places=6, max_digits=18)),
                ("maximum_quantity", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ("sale_increment", models.DecimalField(decimal_places=6, max_digits=18)),
                ("product_model_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="variant_revisions", to="catalog.productmodelrevision")),
                ("product_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="variant_revisions", to="catalog.productrevision")),
                ("product_variant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revisions", to="catalog.productvariant")),
                ("sale_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="catalog_variant_revisions", to="measurement.saleunit")),
            ],
            options={"ordering": ("product_variant_id", "revision_number"), "verbose_name": "نسخه گونه محصول", "verbose_name_plural": "نسخه‌های گونه محصول"},
        ),
        migrations.AddConstraint(
            model_name="productrevision",
            constraint=models.UniqueConstraint(fields=("product", "revision_number"), name="catalog_product_revision_number_uniq"),
        ),
        migrations.AddConstraint(model_name="productrevision", constraint=models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_product_revision_number_positive")),
        migrations.AddConstraint(model_name="productrevision", constraint=models.CheckConstraint(condition=Q(status="DRAFT", published_at__isnull=True) | Q(status="PUBLISHED", published_at__isnull=False), name="catalog_product_revision_publish_timestamp")),
        migrations.AddConstraint(model_name="productmodelrevision", constraint=models.UniqueConstraint(fields=("product_model", "revision_number"), name="catalog_model_revision_number_uniq")),
        migrations.AddConstraint(model_name="productmodelrevision", constraint=models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_model_revision_number_positive")),
        migrations.AddConstraint(model_name="productmodelrevision", constraint=models.CheckConstraint(condition=Q(status="DRAFT", published_at__isnull=True) | Q(status="PUBLISHED", published_at__isnull=False), name="catalog_model_revision_publish_timestamp")),
        migrations.AddConstraint(model_name="productvariantrevision", constraint=models.UniqueConstraint(fields=("product_variant", "revision_number"), name="catalog_variant_revision_number_uniq")),
        migrations.AddConstraint(model_name="productvariantrevision", constraint=models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_variant_revision_number_positive")),
        migrations.AddConstraint(model_name="productvariantrevision", constraint=models.CheckConstraint(condition=Q(status="DRAFT", published_at__isnull=True) | Q(status="PUBLISHED", published_at__isnull=False), name="catalog_variant_revision_publish_timestamp")),
        migrations.AddConstraint(model_name="productvariantrevision", constraint=models.CheckConstraint(condition=Q(minimum_quantity__gt=0), name="catalog_variant_min_quantity_positive")),
        migrations.AddConstraint(model_name="productvariantrevision", constraint=models.CheckConstraint(condition=Q(sale_increment__gt=0), name="catalog_variant_increment_positive")),
        migrations.AddConstraint(model_name="productvariantrevision", constraint=models.CheckConstraint(condition=Q(maximum_quantity__isnull=True) | Q(maximum_quantity__gte=F("minimum_quantity")), name="catalog_variant_max_gte_min")),
        migrations.AddField(
            model_name="product",
            name="current_published_revision",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productrevision"),
        ),
        migrations.AddField(
            model_name="productmodel",
            name="current_published_revision",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productmodelrevision"),
        ),
        migrations.AddField(
            model_name="productvariant",
            name="current_published_revision",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productvariantrevision"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
