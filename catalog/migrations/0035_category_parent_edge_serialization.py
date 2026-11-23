from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_category_parent_edge_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_parent_category_id bigint;
    v_old_parent_category_id bigint;
    v_lock_ids bigint[];
    v_would_cycle boolean;
BEGIN
    v_lock_ids := ARRAY[NEW.category_id];

    IF TG_OP = 'UPDATE' THEN
        v_lock_ids := array_append(v_lock_ids, OLD.category_id);
        IF OLD.parent_revision_id IS NOT NULL THEN
            SELECT category_id
              INTO v_old_parent_category_id
              FROM catalog_categoryrevision
             WHERE id = OLD.parent_revision_id;
            IF v_old_parent_category_id IS NOT NULL THEN
                v_lock_ids := array_append(v_lock_ids, v_old_parent_category_id);
            END IF;
        END IF;
    END IF;

    IF NEW.parent_revision_id IS NOT NULL THEN
        SELECT category_id
          INTO v_parent_category_id
          FROM catalog_categoryrevision
         WHERE id = NEW.parent_revision_id;
        IF v_parent_category_id IS NULL THEN
            RAISE EXCEPTION 'Category parent revision does not exist';
        END IF;
        v_lock_ids := array_append(v_lock_ids, v_parent_category_id);
    END IF;

    -- Stable identity lock order serializes competing parent-edge writes,
    -- category publication, and future transfer leaf checks.
    SELECT array_agg(DISTINCT identity_id ORDER BY identity_id)
      INTO v_lock_ids
      FROM unnest(v_lock_ids) AS ids(identity_id);

    PERFORM id
      FROM catalog_category
     WHERE id = ANY(v_lock_ids)
     ORDER BY id
     FOR UPDATE;

    IF NEW.parent_revision_id IS NOT NULL THEN
        WITH RECURSIVE ancestors(revision_id, category_id, parent_revision_id) AS (
            SELECT id, category_id, parent_revision_id
              FROM catalog_categoryrevision
             WHERE id = NEW.parent_revision_id
            UNION
            SELECT parent.id, parent.category_id, parent.parent_revision_id
              FROM catalog_categoryrevision parent
              JOIN ancestors child ON parent.id = child.parent_revision_id
        )
        SELECT EXISTS (
            SELECT 1 FROM ancestors WHERE category_id = NEW.category_id
        )
        INTO v_would_cycle;

        IF v_would_cycle THEN
            RAISE EXCEPTION 'Category hierarchy cannot contain a cycle';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_category_parent_edge_guard
BEFORE INSERT OR UPDATE OF category_id, parent_revision_id
ON catalog_categoryrevision
FOR EACH ROW EXECUTE FUNCTION catalog_category_parent_edge_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_category_parent_edge_guard ON catalog_categoryrevision;
DROP FUNCTION IF EXISTS catalog_category_parent_edge_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0034_catalog_role_assignment_insert_guard"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
