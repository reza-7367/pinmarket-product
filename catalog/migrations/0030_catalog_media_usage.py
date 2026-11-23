from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_media_usage_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    owner_status varchar(12);
    asset_status varchar(16);
    rights_status varchar(12);
    usage_scope varchar(8);
    derivative_asset_id uuid;
    owner_count integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.product_revision_id IS NOT NULL THEN
            SELECT status INTO owner_status FROM catalog_productrevision WHERE id = OLD.product_revision_id FOR UPDATE;
        ELSIF OLD.product_model_revision_id IS NOT NULL THEN
            SELECT status INTO owner_status FROM catalog_productmodelrevision WHERE id = OLD.product_model_revision_id FOR UPDATE;
        ELSIF OLD.product_variant_revision_id IS NOT NULL THEN
            SELECT status INTO owner_status FROM catalog_productvariantrevision WHERE id = OLD.product_variant_revision_id FOR UPDATE;
        ELSE
            SELECT status INTO owner_status FROM catalog_variantpackagerevision WHERE id = OLD.variant_package_revision_id FOR UPDATE;
        END IF;
        IF owner_status IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION 'Published Catalog media usage is immutable';
        END IF;
        IF OLD.product_revision_id IS NOT NULL THEN
            IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE product_revision_id = OLD.product_revision_id) THEN
                RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
            END IF;
        ELSIF OLD.product_model_revision_id IS NOT NULL THEN
            IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE product_model_revision_id = OLD.product_model_revision_id) THEN
                RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
            END IF;
        ELSIF OLD.product_variant_revision_id IS NOT NULL THEN
            IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE product_variant_revision_id = OLD.product_variant_revision_id) THEN
                RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
            END IF;
        ELSE
            IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE variant_package_revision_id = OLD.variant_package_revision_id) THEN
                RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
            END IF;
        END IF;
        RETURN OLD;
    END IF;

    owner_count :=
        (CASE WHEN NEW.product_revision_id IS NULL THEN 0 ELSE 1 END) +
        (CASE WHEN NEW.product_model_revision_id IS NULL THEN 0 ELSE 1 END) +
        (CASE WHEN NEW.product_variant_revision_id IS NULL THEN 0 ELSE 1 END) +
        (CASE WHEN NEW.variant_package_revision_id IS NULL THEN 0 ELSE 1 END);
    IF owner_count <> 1 THEN
        RAISE EXCEPTION 'Exactly one Catalog revision owner is required';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.media_asset_id IS DISTINCT FROM OLD.media_asset_id
           OR NEW.media_derivative_id IS DISTINCT FROM OLD.media_derivative_id
           OR NEW.product_revision_id IS DISTINCT FROM OLD.product_revision_id
           OR NEW.product_model_revision_id IS DISTINCT FROM OLD.product_model_revision_id
           OR NEW.product_variant_revision_id IS DISTINCT FROM OLD.product_variant_revision_id
           OR NEW.variant_package_revision_id IS DISTINCT FROM OLD.variant_package_revision_id
           OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Catalog media usage owner and asset references are immutable';
        END IF;
    END IF;

    IF NEW.product_revision_id IS NOT NULL THEN
        SELECT status INTO owner_status FROM catalog_productrevision WHERE id = NEW.product_revision_id FOR UPDATE;
    ELSIF NEW.product_model_revision_id IS NOT NULL THEN
        SELECT status INTO owner_status FROM catalog_productmodelrevision WHERE id = NEW.product_model_revision_id FOR UPDATE;
    ELSIF NEW.product_variant_revision_id IS NOT NULL THEN
        SELECT status INTO owner_status FROM catalog_productvariantrevision WHERE id = NEW.product_variant_revision_id FOR UPDATE;
    ELSE
        SELECT status INTO owner_status FROM catalog_variantpackagerevision WHERE id = NEW.variant_package_revision_id FOR UPDATE;
    END IF;

    IF owner_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'Catalog media usage can only be changed on a draft owner revision';
    END IF;
    IF NEW.product_revision_id IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE product_revision_id = NEW.product_revision_id) THEN
            RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
        END IF;
    ELSIF NEW.product_model_revision_id IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE product_model_revision_id = NEW.product_model_revision_id) THEN
            RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
        END IF;
    ELSIF NEW.product_variant_revision_id IS NOT NULL THEN
        IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE product_variant_revision_id = NEW.product_variant_revision_id) THEN
            RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
        END IF;
    ELSE
        IF EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE variant_package_revision_id = NEW.variant_package_revision_id) THEN
            RAISE EXCEPTION 'Catalog media usage is frozen after review submission';
        END IF;
    END IF;

    SELECT a.status, a.rights_status, a.permitted_usage_scope
      INTO asset_status, rights_status, usage_scope
      FROM media_assets_mediaasset a
     WHERE a.id = NEW.media_asset_id
     FOR SHARE;
    IF asset_status IS DISTINCT FROM 'READY'
       OR rights_status IS DISTINCT FROM 'APPROVED'
       OR usage_scope NOT IN ('CATALOG', 'BOTH') THEN
        RAISE EXCEPTION 'Media asset is not ready and rights-cleared for Catalog usage';
    END IF;

    SELECT asset_id INTO derivative_asset_id
      FROM media_assets_mediaderivative
     WHERE id = NEW.media_derivative_id;
    IF derivative_asset_id IS DISTINCT FROM NEW.media_asset_id THEN
        RAISE EXCEPTION 'Media derivative does not belong to the selected asset';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_media_usage_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_catalogmediausage
FOR EACH ROW EXECUTE FUNCTION catalog_media_usage_integrity_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_media_usage_integrity_guard ON catalog_catalogmediausage;
DROP FUNCTION IF EXISTS catalog_media_usage_integrity_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0029_catalog_identity_lifecycle"),
        ("media_assets", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CatalogMediaUsage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("usage_role", models.CharField(choices=[("PRIMARY_IMAGE", "Primary image"), ("GALLERY_IMAGE", "Gallery image"), ("PACKAGE_IMAGE", "Package image"), ("DIAGRAM", "Diagram"), ("DOCUMENT", "Document")], max_length=20)),
                ("position", models.PositiveIntegerField(default=1)),
                ("is_primary", models.BooleanField(default=False)),
                ("alt_text", models.CharField(blank=True, max_length=500)),
                ("caption", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_catalog_media_usages", to=settings.AUTH_USER_MODEL)),
                ("media_asset", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="catalog_usages", to="media_assets.mediaasset")),
                ("media_derivative", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="catalog_usages", to="media_assets.mediaderivative")),
                ("product_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="media_usages", to="catalog.productrevision")),
                ("product_model_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="media_usages", to="catalog.productmodelrevision")),
                ("product_variant_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="media_usages", to="catalog.productvariantrevision")),
                ("variant_package_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="media_usages", to="catalog.variantpackagerevision")),
            ],
            options={"ordering": ("position", "id")},
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(product_revision__isnull=False, product_model_revision__isnull=True, product_variant_revision__isnull=True, variant_package_revision__isnull=True)
                    | models.Q(product_revision__isnull=True, product_model_revision__isnull=False, product_variant_revision__isnull=True, variant_package_revision__isnull=True)
                    | models.Q(product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=False, variant_package_revision__isnull=True)
                    | models.Q(product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, variant_package_revision__isnull=False)
                ),
                name="catalog_media_usage_exactly_one_owner",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.CheckConstraint(condition=models.Q(position__gt=0), name="catalog_media_usage_position_positive"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.CheckConstraint(condition=models.Q(usage_role__in=["PRIMARY_IMAGE", "GALLERY_IMAGE", "PACKAGE_IMAGE", "DIAGRAM", "DOCUMENT"]), name="catalog_media_usage_role_valid"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_revision", "media_asset", "usage_role"), condition=models.Q(product_revision__isnull=False), name="catalog_media_product_asset_role_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_model_revision", "media_asset", "usage_role"), condition=models.Q(product_model_revision__isnull=False), name="catalog_media_model_asset_role_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_variant_revision", "media_asset", "usage_role"), condition=models.Q(product_variant_revision__isnull=False), name="catalog_media_variant_asset_role_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("variant_package_revision", "media_asset", "usage_role"), condition=models.Q(variant_package_revision__isnull=False), name="catalog_media_package_asset_role_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_revision", "usage_role", "position"), condition=models.Q(product_revision__isnull=False), name="catalog_media_product_position_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_model_revision", "usage_role", "position"), condition=models.Q(product_model_revision__isnull=False), name="catalog_media_model_position_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_variant_revision", "usage_role", "position"), condition=models.Q(product_variant_revision__isnull=False), name="catalog_media_variant_position_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("variant_package_revision", "usage_role", "position"), condition=models.Q(variant_package_revision__isnull=False), name="catalog_media_package_position_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_revision", "usage_role"), condition=models.Q(product_revision__isnull=False, is_primary=True), name="catalog_media_product_primary_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_model_revision", "usage_role"), condition=models.Q(product_model_revision__isnull=False, is_primary=True), name="catalog_media_model_primary_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("product_variant_revision", "usage_role"), condition=models.Q(product_variant_revision__isnull=False, is_primary=True), name="catalog_media_variant_primary_uniq"),
        ),
        migrations.AddConstraint(
            model_name="catalogmediausage",
            constraint=models.UniqueConstraint(fields=("variant_package_revision", "usage_role"), condition=models.Q(variant_package_revision__isnull=False, is_primary=True), name="catalog_media_package_primary_uniq"),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
