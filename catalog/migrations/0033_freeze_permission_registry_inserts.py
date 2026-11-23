from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_permission_registry_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    -- Only the canonical permission vocabulary can be restored after a test
    -- database flush. New permission codes require an explicit migration.
    IF TG_OP = 'INSERT' AND NEW.code IN (
        'catalog.view', 'catalog.edit_draft', 'catalog.submit_review',
        'catalog.review', 'catalog.approve', 'catalog.publish',
        'catalog.merge_request', 'catalog.merge_execute', 'catalog.recover',
        'catalog.retire', 'catalog.media_manage', 'catalog.permission_manage',
        'catalog.audit_read'
    ) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Catalog permission registry rows are immutable; add changes through a controlled versioned migration';
END;
$$;

DROP TRIGGER IF EXISTS catalog_permission_registry_immutable ON catalog_catalogpermission;
CREATE TRIGGER catalog_permission_registry_immutable
BEFORE INSERT OR UPDATE OR DELETE ON catalog_catalogpermission
FOR EACH ROW EXECUTE FUNCTION catalog_permission_registry_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_role_permission_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    permission_code text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT code INTO permission_code
        FROM catalog_catalogpermission
        WHERE id = NEW.permission_id;

        IF (NEW.role = 'CATALOG_VIEWER' AND permission_code IN ('catalog.view'))
           OR (NEW.role = 'CATALOG_EDITOR' AND permission_code IN (
                'catalog.view', 'catalog.edit_draft', 'catalog.submit_review',
                'catalog.media_manage'
           ))
           OR (NEW.role = 'CATALOG_REVIEWER' AND permission_code IN (
                'catalog.view', 'catalog.review', 'catalog.approve'
           ))
           OR (NEW.role = 'CATALOG_ADMIN' AND permission_code IN (
                'catalog.view', 'catalog.edit_draft', 'catalog.submit_review',
                'catalog.review', 'catalog.approve', 'catalog.publish',
                'catalog.merge_request', 'catalog.merge_execute', 'catalog.recover',
                'catalog.retire', 'catalog.media_manage', 'catalog.permission_manage',
                'catalog.audit_read'
           )) THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION 'Catalog role permission bundles are immutable; add changes through a controlled versioned migration';
END;
$$;

DROP TRIGGER IF EXISTS catalog_role_permission_immutable ON catalog_catalogrolepermission;
CREATE TRIGGER catalog_role_permission_immutable
BEFORE INSERT OR UPDATE OR DELETE ON catalog_catalogrolepermission
FOR EACH ROW EXECUTE FUNCTION catalog_role_permission_immutable_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_role_permission_immutable ON catalog_catalogrolepermission;
CREATE OR REPLACE FUNCTION catalog_role_permission_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Catalog role permission bundles are immutable until a controlled permission-management workflow exists';
END;
$$;
CREATE TRIGGER catalog_role_permission_immutable
BEFORE UPDATE OR DELETE ON catalog_catalogrolepermission
FOR EACH ROW EXECUTE FUNCTION catalog_role_permission_immutable_fn();

DROP TRIGGER IF EXISTS catalog_permission_registry_immutable ON catalog_catalogpermission;
CREATE OR REPLACE FUNCTION catalog_permission_registry_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Catalog permission registry rows are immutable; change them through a versioned migration';
END;
$$;
CREATE TRIGGER catalog_permission_registry_immutable
BEFORE UPDATE OR DELETE ON catalog_catalogpermission
FOR EACH ROW EXECUTE FUNCTION catalog_permission_registry_immutable_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0032_attribute_choice_cardinality_guard"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
