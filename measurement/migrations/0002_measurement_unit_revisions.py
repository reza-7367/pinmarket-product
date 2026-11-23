from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q
from django.utils import timezone


def create_initial_unit_revisions(apps, schema_editor):
    Unit = apps.get_model("measurement", "MeasurementUnit")
    Revision = apps.get_model("measurement", "MeasurementUnitRevision")
    database = schema_editor.connection.alias
    now = timezone.now()
    for unit in Unit.objects.using(database).all().iterator():
        if unit.to_base_factor is None or unit.to_base_factor <= 0:
            raise RuntimeError(
                f"Cannot revision MeasurementUnit {unit.pk}: existing conversion factor is not positive."
            )
        if unit.is_base_unit and unit.to_base_factor != 1:
            raise RuntimeError(
                f"Cannot revision base MeasurementUnit {unit.pk}: its factor is not exactly 1."
            )
        revision = Revision.objects.using(database).create(
            measurement_unit_id=unit.pk,
            revision_number=1,
            name=unit.name,
            symbol=unit.symbol,
            to_base_factor=unit.to_base_factor,
            status="PUBLISHED",
            published_at=now,
        )
        Unit.objects.using(database).filter(pk=unit.pk).update(
            current_published_revision_id=revision.pk,
            last_revision_number=1,
        )


def verify_single_revision_before_reverse(apps, schema_editor):
    Unit = apps.get_model("measurement", "MeasurementUnit")
    Revision = apps.get_model("measurement", "MeasurementUnitRevision")
    database = schema_editor.connection.alias
    for unit in Unit.objects.using(database).all().iterator():
        revisions = Revision.objects.using(database).filter(measurement_unit_id=unit.pk)
        if revisions.count() != 1:
            raise RuntimeError(
                "Cannot reverse Measurement revisioning without losing history: "
                f"MeasurementUnit {unit.pk} has {revisions.count()} revisions."
            )
        revision = revisions.get()
        if unit.current_published_revision_id != revision.pk or revision.status != "PUBLISHED":
            raise RuntimeError(
                "Cannot reverse Measurement revisioning: "
                f"MeasurementUnit {unit.pk} does not point to its sole published revision."
            )


FORWARD_GUARDS = r"""
CREATE OR REPLACE FUNCTION measurement_sale_unit_identity_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.measurement_unit_id IS DISTINCT FROM OLD.measurement_unit_id THEN
        RAISE EXCEPTION 'SaleUnit MeasurementUnit identity is immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER measurement_sale_unit_identity_guard
BEFORE UPDATE OF measurement_unit_id ON measurement_saleunit
FOR EACH ROW EXECUTE FUNCTION measurement_sale_unit_identity_guard_fn();


CREATE OR REPLACE FUNCTION measurement_dimension_code_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.code IS DISTINCT FROM OLD.code THEN
        RAISE EXCEPTION 'MeasurementDimension code is immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER measurement_dimension_code_immutable
BEFORE UPDATE OF code ON measurement_measurementdimension
FOR EACH ROW EXECUTE FUNCTION measurement_dimension_code_immutable_fn();


CREATE OR REPLACE FUNCTION measurement_unit_identity_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    max_revision integer;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.dimension_id IS DISTINCT FROM OLD.dimension_id
           OR NEW.code IS DISTINCT FROM OLD.code
           OR NEW.is_base_unit IS DISTINCT FROM OLD.is_base_unit THEN
            RAISE EXCEPTION 'MeasurementUnit dimension, code and base-unit identity are immutable';
        END IF;
        IF OLD.is_base_unit AND NOT NEW.is_active THEN
            RAISE EXCEPTION 'A dimension base unit cannot be deactivated';
        END IF;
        IF OLD.current_published_revision_id IS NOT NULL
           AND NEW.current_published_revision_id IS NULL THEN
            RAISE EXCEPTION 'MeasurementUnit current revision pointer cannot be cleared';
        END IF;
        IF NEW.last_revision_number < OLD.last_revision_number THEN
            RAISE EXCEPTION 'MeasurementUnit revision sequence counter cannot decrease';
        END IF;
        IF NEW.last_revision_number > OLD.last_revision_number THEN
            SELECT COALESCE(MAX(revision_number), 0) INTO max_revision
              FROM measurement_measurementunitrevision
             WHERE measurement_unit_id = OLD.id;
            IF NEW.last_revision_number <> max_revision THEN
                RAISE EXCEPTION 'MeasurementUnit revision sequence counter must match a newly inserted revision';
            END IF;
        END IF;
    END IF;
    IF btrim(NEW.code) = '' THEN
        RAISE EXCEPTION 'MeasurementUnit code cannot be empty';
    END IF;
    IF NEW.is_active AND NEW.current_published_revision_id IS NULL THEN
        RAISE EXCEPTION 'An active MeasurementUnit requires a current published revision';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER measurement_unit_identity_guard
BEFORE INSERT OR UPDATE ON measurement_measurementunit
FOR EACH ROW EXECUTE FUNCTION measurement_unit_identity_guard_fn();


CREATE OR REPLACE FUNCTION measurement_unit_current_revision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    new_owner_id bigint;
    new_revision_number integer;
    new_status varchar(12);
    old_revision_number integer;
BEGIN
    IF NEW.current_published_revision_id IS NULL THEN
        IF NEW.is_active THEN
            RAISE EXCEPTION 'An active MeasurementUnit requires a current published revision';
        END IF;
        RETURN NEW;
    END IF;

    SELECT measurement_unit_id, revision_number, status
      INTO new_owner_id, new_revision_number, new_status
      FROM measurement_measurementunitrevision
     WHERE id = NEW.current_published_revision_id;

    IF new_owner_id IS DISTINCT FROM NEW.id OR new_status IS DISTINCT FROM 'PUBLISHED' THEN
        RAISE EXCEPTION 'MeasurementUnit current pointer must reference its own published revision';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF OLD.current_published_revision_id IS NOT NULL
           AND NEW.current_published_revision_id IS DISTINCT FROM OLD.current_published_revision_id THEN
            SELECT revision_number INTO old_revision_number
              FROM measurement_measurementunitrevision
             WHERE id = OLD.current_published_revision_id;
            IF new_revision_number <= old_revision_number THEN
                RAISE EXCEPTION 'MeasurementUnit current revision pointer must advance monotonically';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER measurement_unit_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON measurement_measurementunit
FOR EACH ROW EXECUTE FUNCTION measurement_unit_current_revision_guard_fn();


CREATE OR REPLACE FUNCTION measurement_unit_revision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    unit_is_base boolean;
    unit_last_revision integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'PUBLISHED' OR EXISTS (
            SELECT 1 FROM measurement_measurementunit
             WHERE current_published_revision_id = OLD.id
        ) THEN
            RAISE EXCEPTION 'Published or current MeasurementUnitRevision cannot be deleted';
        END IF;
        RETURN OLD;
    END IF;

    SELECT is_base_unit, last_revision_number
      INTO unit_is_base, unit_last_revision
      FROM measurement_measurementunit
     WHERE id = NEW.measurement_unit_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'MeasurementUnitRevision owner does not exist';
    END IF;

    IF btrim(NEW.name) = '' OR btrim(NEW.symbol) = '' THEN
        RAISE EXCEPTION 'MeasurementUnitRevision name and symbol are required';
    END IF;
    IF NEW.to_base_factor <= 0 THEN
        RAISE EXCEPTION 'MeasurementUnitRevision factor must be positive';
    END IF;
    IF unit_is_base AND NEW.to_base_factor <> 1 THEN
        RAISE EXCEPTION 'Base MeasurementUnitRevision factor must equal one';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT' OR NEW.published_at IS NOT NULL OR NEW.published_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'MeasurementUnitRevision must be inserted as an unpublished draft';
        END IF;
        IF NEW.revision_number <= unit_last_revision THEN
            RAISE EXCEPTION 'MeasurementUnitRevision numbers must increase monotonically and cannot be reused';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.measurement_unit_id IS DISTINCT FROM OLD.measurement_unit_id
       OR NEW.revision_number IS DISTINCT FROM OLD.revision_number
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id THEN
        RAISE EXCEPTION 'MeasurementUnitRevision owner, sequence and creation metadata are immutable';
    END IF;
    IF OLD.status = 'PUBLISHED' THEN
        RAISE EXCEPTION 'Published MeasurementUnitRevision rows are immutable';
    END IF;
    IF NEW.status NOT IN ('DRAFT', 'PUBLISHED') THEN
        RAISE EXCEPTION 'Invalid MeasurementUnitRevision status';
    END IF;
    IF NEW.status = 'DRAFT' AND (NEW.published_at IS NOT NULL OR NEW.published_by_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Draft MeasurementUnitRevision cannot have publication metadata';
    END IF;
    IF OLD.status = 'DRAFT' AND NEW.status = 'PUBLISHED' AND NEW.published_at IS NULL THEN
        RAISE EXCEPTION 'Publishing MeasurementUnitRevision requires published_at';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER measurement_unit_revision_guard
BEFORE INSERT OR UPDATE OR DELETE ON measurement_measurementunitrevision
FOR EACH ROW EXECUTE FUNCTION measurement_unit_revision_guard_fn();


CREATE OR REPLACE FUNCTION measurement_unit_revision_sequence_advance_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE measurement_measurementunit
       SET last_revision_number = NEW.revision_number
     WHERE id = NEW.measurement_unit_id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER measurement_unit_revision_sequence_advance
AFTER INSERT ON measurement_measurementunitrevision
FOR EACH ROW EXECUTE FUNCTION measurement_unit_revision_sequence_advance_fn();


CREATE OR REPLACE FUNCTION measurement_unit_revision_publish_pointer_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'DRAFT' AND NEW.status = 'PUBLISHED' THEN
        UPDATE measurement_measurementunit
           SET current_published_revision_id = NEW.id
         WHERE id = NEW.measurement_unit_id;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER measurement_unit_revision_publish_pointer
AFTER UPDATE OF status ON measurement_measurementunitrevision
FOR EACH ROW EXECUTE FUNCTION measurement_unit_revision_publish_pointer_fn();
"""


REVERSE_GUARDS = r"""
DROP TRIGGER IF EXISTS measurement_unit_revision_publish_pointer ON measurement_measurementunitrevision;
DROP FUNCTION IF EXISTS measurement_unit_revision_publish_pointer_fn();
DROP TRIGGER IF EXISTS measurement_unit_revision_sequence_advance ON measurement_measurementunitrevision;
DROP FUNCTION IF EXISTS measurement_unit_revision_sequence_advance_fn();
DROP TRIGGER IF EXISTS measurement_unit_revision_guard ON measurement_measurementunitrevision;
DROP FUNCTION IF EXISTS measurement_unit_revision_guard_fn();
DROP TRIGGER IF EXISTS measurement_unit_current_revision_guard ON measurement_measurementunit;
DROP FUNCTION IF EXISTS measurement_unit_current_revision_guard_fn();
DROP TRIGGER IF EXISTS measurement_unit_identity_guard ON measurement_measurementunit;
DROP FUNCTION IF EXISTS measurement_unit_identity_guard_fn();
DROP TRIGGER IF EXISTS measurement_dimension_code_immutable ON measurement_measurementdimension;
DROP FUNCTION IF EXISTS measurement_dimension_code_immutable_fn();
DROP TRIGGER IF EXISTS measurement_sale_unit_identity_guard ON measurement_saleunit;
DROP FUNCTION IF EXISTS measurement_sale_unit_identity_guard_fn();
"""


DROP_LEGACY_COLUMNS = r"""
ALTER TABLE measurement_measurementunit
    DROP CONSTRAINT IF EXISTS measurement_unit_factor_positive,
    DROP CONSTRAINT IF EXISTS measurement_base_factor_is_one,
    DROP COLUMN name,
    DROP COLUMN symbol,
    DROP COLUMN to_base_factor;
"""


RESTORE_LEGACY_COLUMNS = r"""
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM measurement_measurementunit unit
         LEFT JOIN measurement_measurementunitrevision revision
           ON revision.id = unit.current_published_revision_id
        WHERE revision.id IS NULL
    ) THEN
        RAISE EXCEPTION 'Cannot reverse Measurement revisioning: a unit has no current published revision';
    END IF;
    IF EXISTS (
        SELECT measurement_unit_id
          FROM measurement_measurementunitrevision
         GROUP BY measurement_unit_id
        HAVING COUNT(*) <> 1
    ) OR EXISTS (
        SELECT unit.id
          FROM measurement_measurementunit unit
          LEFT JOIN measurement_measurementunitrevision revision
            ON revision.measurement_unit_id = unit.id
         GROUP BY unit.id
        HAVING COUNT(revision.id) <> 1
    ) THEN
        RAISE EXCEPTION 'Cannot reverse Measurement revisioning without losing revision history';
    END IF;
END;
$$;
ALTER TABLE measurement_measurementunit
    ADD COLUMN name varchar(80),
    ADD COLUMN symbol varchar(12),
    ADD COLUMN to_base_factor numeric(24,12);
UPDATE measurement_measurementunit unit
   SET name = revision.name,
       symbol = revision.symbol,
       to_base_factor = revision.to_base_factor
  FROM measurement_measurementunitrevision revision
 WHERE revision.id = unit.current_published_revision_id;
ALTER TABLE measurement_measurementunit
    ALTER COLUMN name SET NOT NULL,
    ALTER COLUMN symbol SET NOT NULL,
    ALTER COLUMN to_base_factor SET NOT NULL,
    ADD CONSTRAINT measurement_unit_factor_positive CHECK (to_base_factor > 0),
    ADD CONSTRAINT measurement_base_factor_is_one CHECK (is_base_unit = FALSE OR to_base_factor = 1);
"""


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("measurement", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="MeasurementUnitRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("name", models.CharField(max_length=80)),
                ("symbol", models.CharField(max_length=12)),
                ("to_base_factor", models.DecimalField(decimal_places=12, max_digits=24)),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("measurement_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revisions", to="measurement.measurementunit")),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "نسخه واحد اندازه‌گیری",
                "verbose_name_plural": "نسخه‌های واحد اندازه‌گیری",
                "ordering": ("measurement_unit_id", "revision_number"),
            },
        ),
        migrations.AddConstraint(
            model_name="measurementunitrevision",
            constraint=models.UniqueConstraint(fields=("measurement_unit", "revision_number"), name="measurement_unit_revision_number_uniq"),
        ),
        migrations.AddConstraint(
            model_name="measurementunitrevision",
            constraint=models.CheckConstraint(condition=Q(revision_number__gt=0), name="measurement_unit_revision_number_positive"),
        ),
        migrations.AddConstraint(
            model_name="measurementunitrevision",
            constraint=models.CheckConstraint(condition=Q(to_base_factor__gt=0), name="measurement_revision_factor_positive"),
        ),
        migrations.AddConstraint(
            model_name="measurementunitrevision",
            constraint=models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True, published_by__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="measurement_revision_publish_timestamp",
            ),
        ),
        migrations.AddField(
            model_name="measurementunit",
            name="last_revision_number",
            field=models.PositiveIntegerField(default=0, editable=False),
        ),
        migrations.AddField(
            model_name="measurementunit",
            name="current_published_revision",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="measurement.measurementunitrevision"),
        ),
        migrations.RunPython(create_initial_unit_revisions, verify_single_revision_before_reverse),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(DROP_LEGACY_COLUMNS, RESTORE_LEGACY_COLUMNS)],
            state_operations=[
                migrations.RemoveConstraint(model_name="measurementunit", name="measurement_unit_factor_positive"),
                migrations.RemoveConstraint(model_name="measurementunit", name="measurement_base_factor_is_one"),
                migrations.RemoveField(model_name="measurementunit", name="name"),
                migrations.RemoveField(model_name="measurementunit", name="symbol"),
                migrations.RemoveField(model_name="measurementunit", name="to_base_factor"),
            ],
        ),
        migrations.AlterField(
            model_name="measurementunit",
            name="is_active",
            field=models.BooleanField(default=False),
        ),
        migrations.RunSQL(FORWARD_GUARDS, REVERSE_GUARDS),
        migrations.AlterModelOptions(
            name="measurementunit",
            options={
                "ordering": ("dimension__code", "code"),
                "verbose_name": "هویت واحد اندازه‌گیری",
                "verbose_name_plural": "هویت واحدهای اندازه‌گیری",
            },
        ),
    ]
