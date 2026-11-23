from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_brand_revision_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'PUBLISHED' THEN
            RAISE EXCEPTION 'Published BrandRevision rows are immutable and cannot be deleted';
        END IF;
        RETURN OLD;
    END IF;

    IF OLD.brand_id IS DISTINCT FROM NEW.brand_id THEN
        RAISE EXCEPTION 'BrandRevision identity owner is immutable';
    END IF;
    IF OLD.status = 'PUBLISHED' THEN
        RAISE EXCEPTION 'Published BrandRevision rows are immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_brand_revision_guard
BEFORE UPDATE OR DELETE ON catalog_brandrevision
FOR EACH ROW EXECUTE FUNCTION catalog_brand_revision_guard_fn();


CREATE OR REPLACE FUNCTION catalog_brand_current_revision_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.current_published_revision_id IS NULL THEN
        RETURN NEW;
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM catalog_brandrevision revision
         WHERE revision.id = NEW.current_published_revision_id
           AND revision.brand_id = NEW.id
           AND revision.status = 'PUBLISHED'
    ) THEN
        RAISE EXCEPTION 'Brand current revision must be its own published revision';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_brand_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_brand
FOR EACH ROW EXECUTE FUNCTION catalog_brand_current_revision_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_brand_current_revision_guard ON catalog_brand;
DROP FUNCTION IF EXISTS catalog_brand_current_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_brand_revision_guard ON catalog_brandrevision;
DROP FUNCTION IF EXISTS catalog_brand_revision_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0010_brand_foundation")]
    operations = [migrations.RunSQL(FORWARD_SQL, REVERSE_SQL)]
