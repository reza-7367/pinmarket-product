from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_variant_package_identity_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.product_variant_id IS DISTINCT FROM OLD.product_variant_id THEN
        RAISE EXCEPTION 'VariantPackage owner ProductVariant is immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_variant_package_identity_guard
BEFORE UPDATE OF product_variant_id ON catalog_variantpackage
FOR EACH ROW EXECUTE FUNCTION catalog_variant_package_identity_guard_fn();


CREATE OR REPLACE FUNCTION catalog_variant_package_revision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    package_variant_id bigint;
    pinned_variant_id bigint;
    pinned_variant_status varchar(12);
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'PUBLISHED' THEN
            RAISE EXCEPTION 'Published VariantPackageRevision rows are immutable and cannot be deleted';
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF OLD.variant_package_id IS DISTINCT FROM NEW.variant_package_id THEN
            RAISE EXCEPTION 'VariantPackageRevision owner identity is immutable';
        END IF;
        IF OLD.product_variant_revision_id IS DISTINCT FROM NEW.product_variant_revision_id THEN
            RAISE EXCEPTION 'VariantPackageRevision exact ProductVariantRevision pin is immutable';
        END IF;
        IF OLD.status = 'PUBLISHED' THEN
            RAISE EXCEPTION 'Published VariantPackageRevision rows are immutable';
        END IF;
    END IF;

    SELECT product_variant_id INTO package_variant_id
      FROM catalog_variantpackage WHERE id = NEW.variant_package_id;
    SELECT product_variant_id, status INTO pinned_variant_id, pinned_variant_status
      FROM catalog_productvariantrevision WHERE id = NEW.product_variant_revision_id;

    IF package_variant_id IS NULL OR pinned_variant_id IS NULL
       OR package_variant_id <> pinned_variant_id THEN
        RAISE EXCEPTION 'VariantPackageRevision must pin a ProductVariantRevision of its own VariantPackage ProductVariant';
    END IF;
    IF pinned_variant_status IS DISTINCT FROM 'PUBLISHED' THEN
        RAISE EXCEPTION 'VariantPackageRevision requires its exact ProductVariantRevision to be published';
    END IF;

    IF NEW.status = 'PUBLISHED' AND NOT EXISTS (
        SELECT 1 FROM catalog_packagetype
         WHERE id = NEW.package_type_id AND is_active = TRUE
    ) THEN
        RAISE EXCEPTION 'A published VariantPackageRevision requires an active PackageType';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_variant_package_revision_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_variantpackagerevision
FOR EACH ROW EXECUTE FUNCTION catalog_variant_package_revision_guard_fn();


CREATE OR REPLACE FUNCTION catalog_variant_package_current_revision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.current_published_revision_id IS NULL THEN RETURN NEW; END IF;
    IF NOT EXISTS (
        SELECT 1 FROM catalog_variantpackagerevision revision
         WHERE revision.id = NEW.current_published_revision_id
           AND revision.variant_package_id = NEW.id
           AND revision.status = 'PUBLISHED'
    ) THEN
        RAISE EXCEPTION 'VariantPackage current revision must reference its own published revision';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_variant_package_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_variantpackage
FOR EACH ROW EXECUTE FUNCTION catalog_variant_package_current_revision_guard_fn();


CREATE OR REPLACE FUNCTION catalog_package_type_code_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.code IS DISTINCT FROM OLD.code THEN
        RAISE EXCEPTION 'PackageType code is immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_package_type_code_immutable
BEFORE UPDATE OF code ON catalog_packagetype
FOR EACH ROW EXECUTE FUNCTION catalog_package_type_code_immutable_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_package_type_code_immutable ON catalog_packagetype;
DROP FUNCTION IF EXISTS catalog_package_type_code_immutable_fn();
DROP TRIGGER IF EXISTS catalog_variant_package_current_revision_guard ON catalog_variantpackage;
DROP FUNCTION IF EXISTS catalog_variant_package_current_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_variant_package_revision_guard ON catalog_variantpackagerevision;
DROP FUNCTION IF EXISTS catalog_variant_package_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_variant_package_identity_guard ON catalog_variantpackage;
DROP FUNCTION IF EXISTS catalog_variant_package_identity_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0012_variant_packages")]
    operations = [migrations.RunSQL(FORWARD_SQL, REVERSE_SQL)]
