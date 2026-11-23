from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_product_relationship_publication_metadata_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT'
           OR NEW.published_at IS NOT NULL
           OR NEW.published_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'Product relationship revisions must start as unpublished DRAFT rows';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.status = 'PUBLISHED' THEN
        RAISE EXCEPTION 'Published product relationship revisions are immutable';
    END IF;

    IF NEW.status = 'DRAFT' THEN
        IF NEW.published_at IS NOT NULL OR NEW.published_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'DRAFT product relationship revisions cannot carry publication metadata';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.status = 'PUBLISHED' THEN
        IF NEW.published_at IS NULL OR NEW.published_by_id IS NULL THEN
            RAISE EXCEPTION 'Published product relationship revisions require published_at and published_by';
        END IF;
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'Invalid product relationship revision status';
END;
$$;

CREATE TRIGGER catalog_product_relationship_publication_metadata_guard
BEFORE INSERT OR UPDATE ON catalog_productrelationshiprevision
FOR EACH ROW EXECUTE FUNCTION catalog_product_relationship_publication_metadata_guard_fn();
"""


REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_product_relationship_publication_metadata_guard
    ON catalog_productrelationshiprevision;
DROP FUNCTION IF EXISTS catalog_product_relationship_publication_metadata_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0027_catalog_publication_context_guards"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
