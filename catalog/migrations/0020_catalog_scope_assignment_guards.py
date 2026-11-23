from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION catalog_scope_immutable_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Catalog scopes are immutable; revoke assignments instead';
END;
$$;
CREATE TRIGGER catalog_scope_immutable_guard
BEFORE UPDATE OR DELETE ON catalog_catalogscope
FOR EACH ROW EXECUTE FUNCTION catalog_scope_immutable_guard_fn();

CREATE OR REPLACE FUNCTION catalog_role_assignment_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Catalog role assignments cannot be deleted; revoke them';
    END IF;
    IF NEW.user_id IS DISTINCT FROM OLD.user_id
       OR NEW.role IS DISTINCT FROM OLD.role
       OR NEW.scope_id IS DISTINCT FROM OLD.scope_id
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Catalog role assignment identity is immutable';
    END IF;
    IF OLD.is_active IS NOT TRUE THEN
        RAISE EXCEPTION 'Revoked Catalog role assignments cannot be changed or reactivated';
    END IF;
    IF NEW.is_active IS TRUE AND (NEW.revoked_at IS NOT NULL OR NEW.revoked_by_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Revocation metadata requires an inactive assignment';
    END IF;
    IF NEW.is_active IS FALSE AND NEW.revoked_at IS NULL THEN
        RAISE EXCEPTION 'Revoking a Catalog role assignment requires revoked_at';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_role_assignment_guard
BEFORE UPDATE OR DELETE ON catalog_catalogroleassignment
FOR EACH ROW EXECUTE FUNCTION catalog_role_assignment_guard_fn();

CREATE OR REPLACE FUNCTION catalog_permission_registry_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Catalog permission registry rows are immutable; change them through a versioned migration';
END;
$$;
CREATE TRIGGER catalog_permission_registry_immutable
BEFORE UPDATE OR DELETE ON catalog_catalogpermission
FOR EACH ROW EXECUTE FUNCTION catalog_permission_registry_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_role_permission_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Catalog role permission bundles are immutable until a controlled permission-management workflow exists';
END;
$$;
CREATE TRIGGER catalog_role_permission_immutable
BEFORE UPDATE OR DELETE ON catalog_catalogrolepermission
FOR EACH ROW EXECUTE FUNCTION catalog_role_permission_immutable_fn();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS catalog_role_permission_immutable ON catalog_catalogrolepermission;
DROP FUNCTION IF EXISTS catalog_role_permission_immutable_fn();
DROP TRIGGER IF EXISTS catalog_permission_registry_immutable ON catalog_catalogpermission;
DROP FUNCTION IF EXISTS catalog_permission_registry_immutable_fn();
DROP TRIGGER IF EXISTS catalog_role_assignment_guard ON catalog_catalogroleassignment;
DROP FUNCTION IF EXISTS catalog_role_assignment_guard_fn();
DROP TRIGGER IF EXISTS catalog_scope_immutable_guard ON catalog_catalogscope;
DROP FUNCTION IF EXISTS catalog_scope_immutable_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0019_catalog_permission_scopes"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="catalogroleassignment",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="catalog_role_assignments",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
