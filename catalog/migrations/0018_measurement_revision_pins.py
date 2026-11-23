from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q


def backfill_exact_measurement_pins(apps, schema_editor):
    VariantRevision = apps.get_model("catalog", "ProductVariantRevision")
    AttributeRevision = apps.get_model("catalog", "AttributeDefinitionRevision")
    SaleUnit = apps.get_model("measurement", "SaleUnit")
    Unit = apps.get_model("measurement", "MeasurementUnit")
    database = schema_editor.connection.alias

    # This is a schema-evolution backfill of newly added provenance/pin columns.
    # Temporarily bypass only the two published-row immutability triggers; all
    # owner/type/integrity triggers and relational constraints remain enabled.
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("ALTER TABLE catalog_productvariantrevision DISABLE TRIGGER catalog_variant_revision_immutable")
        cursor.execute("ALTER TABLE catalog_attributedefinitionrevision DISABLE TRIGGER catalog_attribute_definition_revision_immutable")
    try:
        for revision in VariantRevision.objects.using(database).all().iterator():
            try:
                sale_unit = SaleUnit.objects.using(database).get(pk=revision.sale_unit_id)
                unit = Unit.objects.using(database).get(pk=sale_unit.measurement_unit_id)
            except (SaleUnit.DoesNotExist, Unit.DoesNotExist) as exc:
                raise RuntimeError(
                    f"Cannot pin ProductVariantRevision {revision.pk}: SaleUnit/MeasurementUnit is missing."
                ) from exc
            if not unit.current_published_revision_id:
                raise RuntimeError(
                    f"Cannot pin ProductVariantRevision {revision.pk}: MeasurementUnit has no current published revision."
                )
            revision.sale_unit_revision_id = unit.current_published_revision_id
            revision.sale_unit_revision_source = "BACKFILLED_CURRENT_STATE"
            revision.save(update_fields=("sale_unit_revision", "sale_unit_revision_source"))

        for revision in AttributeRevision.objects.using(database).all().iterator():
            if revision.unit_id is None:
                revision.unit_revision_id = None
                revision.unit_revision_source = None
                revision.save(update_fields=("unit_revision", "unit_revision_source"))
                continue
            unit = Unit.objects.using(database).get(pk=revision.unit_id)
            if not unit.current_published_revision_id:
                raise RuntimeError(
                    f"Cannot pin AttributeDefinitionRevision {revision.pk}: MeasurementUnit has no current published revision."
                )
            revision.unit_revision_id = unit.current_published_revision_id
            revision.unit_revision_source = "BACKFILLED_CURRENT_STATE"
            revision.save(update_fields=("unit_revision", "unit_revision_source"))
    finally:
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("ALTER TABLE catalog_productvariantrevision ENABLE TRIGGER catalog_variant_revision_immutable")
            cursor.execute("ALTER TABLE catalog_attributedefinitionrevision ENABLE TRIGGER catalog_attribute_definition_revision_immutable")


def verify_safe_unpin_reverse(apps, schema_editor):
    VariantRevision = apps.get_model("catalog", "ProductVariantRevision")
    AttributeRevision = apps.get_model("catalog", "AttributeDefinitionRevision")
    SaleUnit = apps.get_model("measurement", "SaleUnit")
    Unit = apps.get_model("measurement", "MeasurementUnit")
    database = schema_editor.connection.alias

    for revision in VariantRevision.objects.using(database).all().iterator():
        sale_unit = SaleUnit.objects.using(database).get(pk=revision.sale_unit_id)
        unit = Unit.objects.using(database).get(pk=sale_unit.measurement_unit_id)
        if revision.sale_unit_revision_id != unit.current_published_revision_id:
            raise RuntimeError(
                "Cannot reverse Catalog Measurement pins: a ProductVariantRevision retains a non-current historical conversion revision."
            )

    for revision in AttributeRevision.objects.using(database).exclude(unit_id__isnull=True).iterator():
        unit = Unit.objects.using(database).get(pk=revision.unit_id)
        if revision.unit_revision_id != unit.current_published_revision_id:
            raise RuntimeError(
                "Cannot reverse Catalog Measurement pins: an AttributeDefinitionRevision retains a non-current historical conversion revision."
            )


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_variant_measurement_revision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    sale_unit_measurement_id bigint;
    sale_unit_active boolean;
    unit_active boolean;
    unit_current_revision_id bigint;
    revision_unit_id bigint;
    revision_status varchar(12);
BEGIN
    SELECT sale_unit.measurement_unit_id, sale_unit.is_active,
           unit.is_active, unit.current_published_revision_id,
           pinned.measurement_unit_id, pinned.status
      INTO sale_unit_measurement_id, sale_unit_active,
           unit_active, unit_current_revision_id,
           revision_unit_id, revision_status
      FROM measurement_saleunit sale_unit
      JOIN measurement_measurementunit unit ON unit.id = sale_unit.measurement_unit_id
      JOIN measurement_measurementunitrevision pinned ON pinned.id = NEW.sale_unit_revision_id
     WHERE sale_unit.id = NEW.sale_unit_id
     FOR UPDATE OF sale_unit, unit;

    IF sale_unit_measurement_id IS NULL OR revision_unit_id IS NULL THEN
        RAISE EXCEPTION 'ProductVariantRevision requires an existing SaleUnit and MeasurementUnitRevision';
    END IF;
    IF revision_unit_id <> sale_unit_measurement_id THEN
        RAISE EXCEPTION 'ProductVariantRevision MeasurementUnitRevision must belong to its SaleUnit MeasurementUnit';
    END IF;
    IF revision_status <> 'PUBLISHED' THEN
        RAISE EXCEPTION 'ProductVariantRevision must pin a published MeasurementUnitRevision';
    END IF;
    IF unit_current_revision_id <> NEW.sale_unit_revision_id THEN
        RAISE EXCEPTION 'New ProductVariantRevision must pin the current published MeasurementUnitRevision';
    END IF;
    IF NOT sale_unit_active OR NOT unit_active THEN
        RAISE EXCEPTION 'New ProductVariantRevision requires an active SaleUnit and MeasurementUnit';
    END IF;
    IF NEW.sale_unit_revision_source NOT IN ('EXPLICIT', 'BACKFILLED_CURRENT_STATE') THEN
        RAISE EXCEPTION 'Invalid ProductVariantRevision measurement pin provenance';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_variant_measurement_revision_guard
BEFORE INSERT OR UPDATE OF sale_unit_id, sale_unit_revision_id, sale_unit_revision_source, status
ON catalog_productvariantrevision
FOR EACH ROW EXECUTE FUNCTION catalog_variant_measurement_revision_guard_fn();


CREATE OR REPLACE FUNCTION catalog_attribute_measurement_revision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    definition_type varchar(20);
    unit_current_revision_id bigint;
    revision_unit_id bigint;
    revision_status varchar(12);
    unit_active boolean;
BEGIN
    SELECT data_type INTO definition_type
      FROM catalog_attributedefinition
     WHERE id = NEW.attribute_definition_id;
    IF definition_type IS NULL THEN
        RAISE EXCEPTION 'AttributeDefinitionRevision owner does not exist';
    END IF;

    IF definition_type <> 'DECIMAL' THEN
        IF NEW.unit_id IS NOT NULL OR NEW.unit_revision_id IS NOT NULL
           OR NEW.unit_revision_source IS NOT NULL THEN
            RAISE EXCEPTION 'Only DECIMAL AttributeDefinitionRevision may pin a MeasurementUnit';
        END IF;
        RETURN NEW;
    END IF;

    IF (NEW.unit_id IS NULL) <> (NEW.unit_revision_id IS NULL) THEN
        RAISE EXCEPTION 'AttributeDefinitionRevision unit identity and exact revision must be paired';
    END IF;
    IF NEW.unit_id IS NULL THEN
        IF NEW.unit_revision_source IS NOT NULL THEN
            RAISE EXCEPTION 'Dimensionless DECIMAL AttributeDefinitionRevision cannot have unit pin provenance';
        END IF;
        RETURN NEW;
    END IF;

    SELECT unit.current_published_revision_id, unit.is_active,
           pinned.measurement_unit_id, pinned.status
      INTO unit_current_revision_id, unit_active, revision_unit_id, revision_status
      FROM measurement_measurementunit unit
      JOIN measurement_measurementunitrevision pinned ON pinned.id = NEW.unit_revision_id
     WHERE unit.id = NEW.unit_id
     FOR UPDATE OF unit;

    IF revision_unit_id IS NULL OR revision_unit_id <> NEW.unit_id THEN
        RAISE EXCEPTION 'AttributeDefinitionRevision exact MeasurementUnitRevision must belong to its unit identity';
    END IF;
    IF revision_status <> 'PUBLISHED' THEN
        RAISE EXCEPTION 'AttributeDefinitionRevision must pin a published MeasurementUnitRevision';
    END IF;
    IF unit_current_revision_id <> NEW.unit_revision_id THEN
        RAISE EXCEPTION 'New AttributeDefinitionRevision must pin the current published MeasurementUnitRevision';
    END IF;
    IF NOT unit_active THEN
        RAISE EXCEPTION 'New AttributeDefinitionRevision requires an active MeasurementUnit';
    END IF;
    IF NEW.unit_revision_source IS NULL
       OR NEW.unit_revision_source NOT IN ('EXPLICIT', 'BACKFILLED_CURRENT_STATE') THEN
        RAISE EXCEPTION 'Invalid AttributeDefinitionRevision measurement pin provenance';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_attribute_measurement_revision_guard
BEFORE INSERT OR UPDATE OF attribute_definition_id, unit_id, unit_revision_id, unit_revision_source, status
ON catalog_attributedefinitionrevision
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_measurement_revision_guard_fn();
"""


REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_attribute_measurement_revision_guard ON catalog_attributedefinitionrevision;
DROP FUNCTION IF EXISTS catalog_attribute_measurement_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_variant_measurement_revision_guard ON catalog_productvariantrevision;
DROP FUNCTION IF EXISTS catalog_variant_measurement_revision_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0017_gtin_approval_state_guard"),
        ("measurement", "0002_measurement_unit_revisions"),
    ]

    operations = [
        migrations.AddField(
            model_name="productvariantrevision",
            name="sale_unit_revision",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="catalog_variant_revisions",
                to="measurement.measurementunitrevision",
            ),
        ),
        migrations.AddField(
            model_name="productvariantrevision",
            name="sale_unit_revision_source",
            field=models.CharField(
                choices=[("EXPLICIT", "ارجاع دقیق"), ("BACKFILLED_CURRENT_STATE", "بازسازی‌شده از وضعیت جاری هنگام مهاجرت")],
                max_length=32,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="attributedefinitionrevision",
            name="unit_revision",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="catalog_attribute_definition_revisions",
                to="measurement.measurementunitrevision",
            ),
        ),
        migrations.AddField(
            model_name="attributedefinitionrevision",
            name="unit_revision_source",
            field=models.CharField(
                blank=True,
                choices=[("EXPLICIT", "ارجاع دقیق"), ("BACKFILLED_CURRENT_STATE", "بازسازی‌شده از وضعیت جاری هنگام مهاجرت")],
                max_length=32,
                null=True,
            ),
        ),
        migrations.RunPython(backfill_exact_measurement_pins, verify_safe_unpin_reverse),
        migrations.AlterField(
            model_name="productvariantrevision",
            name="sale_unit_revision",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="catalog_variant_revisions",
                to="measurement.measurementunitrevision",
            ),
        ),
        migrations.AlterField(
            model_name="productvariantrevision",
            name="sale_unit_revision_source",
            field=models.CharField(
                choices=[("EXPLICIT", "ارجاع دقیق"), ("BACKFILLED_CURRENT_STATE", "بازسازی‌شده از وضعیت جاری هنگام مهاجرت")],
                default="EXPLICIT",
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="productvariantrevision",
            constraint=models.CheckConstraint(
                condition=Q(sale_unit_revision_source__in=["EXPLICIT", "BACKFILLED_CURRENT_STATE"]),
                name="catalog_variant_measurement_pin_source_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=(
                    Q(unit__isnull=True, unit_revision__isnull=True, unit_revision_source__isnull=True)
                    | Q(
                        unit__isnull=False,
                        unit_revision__isnull=False,
                        unit_revision_source__isnull=False,
                        unit_revision_source__in=["EXPLICIT", "BACKFILLED_CURRENT_STATE"],
                    )
                ),
                name="catalog_attribute_measurement_pin_pair_valid",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
