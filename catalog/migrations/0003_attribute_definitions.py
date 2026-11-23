from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.db.models import F, Q


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_attribute_definition_identity_immutable_fn() RETURNS trigger AS $$
BEGIN
    IF NEW.code <> OLD.code
       OR NEW.scope <> OLD.scope
       OR NEW.data_type <> OLD.data_type THEN
        RAISE EXCEPTION 'AttributeDefinition code, scope and data type are immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_attribute_definition_identity_immutable
BEFORE UPDATE OF code, scope, data_type ON catalog_attributedefinition
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_definition_identity_immutable_fn();


CREATE OR REPLACE FUNCTION catalog_attribute_definition_revision_owner_immutable_fn() RETURNS trigger AS $$
BEGIN
    IF NEW.attribute_definition_id <> OLD.attribute_definition_id THEN
        RAISE EXCEPTION 'AttributeDefinitionRevision owner identity is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_attribute_definition_revision_owner_immutable
BEFORE UPDATE OF attribute_definition_id ON catalog_attributedefinitionrevision
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_definition_revision_owner_immutable_fn();


CREATE OR REPLACE FUNCTION catalog_attribute_definition_revision_immutable_fn() RETURNS trigger AS $$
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

CREATE TRIGGER catalog_attribute_definition_revision_immutable
BEFORE UPDATE OR DELETE ON catalog_attributedefinitionrevision
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_definition_revision_immutable_fn();


CREATE OR REPLACE FUNCTION catalog_attribute_definition_revision_type_guard_fn() RETURNS trigger AS $$
DECLARE
    definition_type varchar(20);
BEGIN
    SELECT data_type INTO definition_type
      FROM catalog_attributedefinition
     WHERE id = NEW.attribute_definition_id;

    IF definition_type <> 'TEXT'
       AND (NEW.text_min_length IS NOT NULL OR NEW.text_max_length IS NOT NULL OR NEW.text_pattern <> '') THEN
        RAISE EXCEPTION 'Text validation fields require TEXT data type';
    END IF;
    IF definition_type <> 'INTEGER'
       AND (NEW.integer_min IS NOT NULL OR NEW.integer_max IS NOT NULL) THEN
        RAISE EXCEPTION 'Integer bounds require INTEGER data type';
    END IF;
    IF definition_type <> 'DECIMAL'
       AND (NEW.decimal_min IS NOT NULL OR NEW.decimal_max IS NOT NULL OR NEW.unit_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Decimal bounds and unit require DECIMAL data type';
    END IF;
    IF definition_type <> 'DATE'
       AND (NEW.date_min IS NOT NULL OR NEW.date_max IS NOT NULL) THEN
        RAISE EXCEPTION 'Date bounds require DATE data type';
    END IF;
    IF definition_type NOT IN ('SINGLE_CHOICE', 'MULTIPLE_CHOICE')
       AND NEW.max_choices IS NOT NULL THEN
        RAISE EXCEPTION 'max_choices requires a choice data type';
    END IF;
    IF definition_type = 'SINGLE_CHOICE' AND NEW.max_choices IS NOT NULL AND NEW.max_choices <> 1 THEN
        RAISE EXCEPTION 'SINGLE_CHOICE allows at most one selected choice';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_attribute_definition_revision_type_guard
BEFORE INSERT OR UPDATE ON catalog_attributedefinitionrevision
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_definition_revision_type_guard_fn();


CREATE OR REPLACE FUNCTION catalog_attribute_definition_current_revision_guard_fn() RETURNS trigger AS $$
DECLARE
    owner_definition_id bigint;
    revision_status varchar(12);
BEGIN
    IF NEW.current_published_revision_id IS NOT NULL THEN
        SELECT attribute_definition_id, status
          INTO owner_definition_id, revision_status
          FROM catalog_attributedefinitionrevision
         WHERE id = NEW.current_published_revision_id;
        IF owner_definition_id IS NULL
           OR owner_definition_id <> NEW.id
           OR revision_status <> 'PUBLISHED' THEN
            RAISE EXCEPTION 'AttributeDefinition current revision must reference its own published revision';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_attribute_definition_current_revision_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_attributedefinition
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_definition_current_revision_guard_fn();
"""


REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_attribute_definition_revision_type_guard ON catalog_attributedefinitionrevision;
DROP FUNCTION IF EXISTS catalog_attribute_definition_revision_type_guard_fn();
DROP TRIGGER IF EXISTS catalog_attribute_definition_current_revision_guard ON catalog_attributedefinition;
DROP FUNCTION IF EXISTS catalog_attribute_definition_current_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_attribute_definition_revision_owner_immutable ON catalog_attributedefinitionrevision;
DROP FUNCTION IF EXISTS catalog_attribute_definition_revision_owner_immutable_fn();
DROP TRIGGER IF EXISTS catalog_attribute_definition_revision_immutable ON catalog_attributedefinitionrevision;
DROP FUNCTION IF EXISTS catalog_attribute_definition_revision_immutable_fn();
DROP TRIGGER IF EXISTS catalog_attribute_definition_identity_immutable ON catalog_attributedefinition;
DROP FUNCTION IF EXISTS catalog_attribute_definition_identity_immutable_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0002_taxonomy"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("measurement", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AttributeDefinition",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.SlugField(max_length=80, unique=True)),
                ("scope", models.CharField(
                    choices=[("PRODUCT", "محصول"), ("MODEL", "مدل"), ("VARIANT", "گونه")],
                    max_length=12,
                )),
                ("data_type", models.CharField(
                    choices=[
                        ("TEXT", "متن"), ("INTEGER", "عدد صحیح"), ("DECIMAL", "عدد اعشاری"),
                        ("BOOLEAN", "درست/نادرست"), ("DATE", "تاریخ"),
                        ("SINGLE_CHOICE", "انتخاب تکی"), ("MULTIPLE_CHOICE", "انتخاب چندگانه"),
                    ],
                    max_length=20,
                )),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="created_catalog_attribute_definitions", to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "ordering": ("code",),
                "verbose_name": "تعریف ویژگی",
                "verbose_name_plural": "تعریف ویژگی‌ها",
            },
        ),
        migrations.CreateModel(
            name="AttributeDefinitionRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(
                    choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")],
                    default="DRAFT", max_length=12,
                )),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("label", models.CharField(max_length=150)),
                ("description", models.TextField(blank=True)),
                ("help_text", models.TextField(blank=True)),
                ("text_min_length", models.PositiveIntegerField(blank=True, null=True)),
                ("text_max_length", models.PositiveIntegerField(blank=True, null=True)),
                ("text_pattern", models.CharField(blank=True, max_length=500)),
                ("integer_min", models.BigIntegerField(blank=True, null=True)),
                ("integer_max", models.BigIntegerField(blank=True, null=True)),
                ("decimal_min", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ("decimal_max", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ("date_min", models.DateField(blank=True, null=True)),
                ("date_max", models.DateField(blank=True, null=True)),
                ("max_choices", models.PositiveIntegerField(blank=True, null=True)),
                ("is_filterable", models.BooleanField(default=False)),
                ("is_searchable", models.BooleanField(default=False)),
                ("display_order", models.PositiveIntegerField(default=0)),
                ("attribute_definition", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="revisions", to="catalog.attributedefinition",
                )),
                ("created_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="+", to=settings.AUTH_USER_MODEL,
                )),
                ("published_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="+", to=settings.AUTH_USER_MODEL,
                )),
                ("unit", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name="catalog_attribute_revisions", to="measurement.measurementunit",
                )),
            ],
            options={
                "ordering": ("attribute_definition_id", "revision_number"),
                "verbose_name": "نسخه تعریف ویژگی",
                "verbose_name_plural": "نسخه‌های تعریف ویژگی",
            },
        ),
        migrations.AddConstraint(
            model_name="attributedefinition",
            constraint=models.CheckConstraint(
                condition=Q(scope__in=["PRODUCT", "MODEL", "VARIANT"]),
                name="catalog_attribute_scope_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinition",
            constraint=models.CheckConstraint(
                condition=Q(data_type__in=[
                    "TEXT", "INTEGER", "DECIMAL", "BOOLEAN", "DATE", "SINGLE_CHOICE", "MULTIPLE_CHOICE"
                ]),
                name="catalog_attribute_data_type_valid",
            ),
        ),
        migrations.AddField(
            model_name="attributedefinition",
            name="current_published_revision",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="catalog.attributedefinitionrevision",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.UniqueConstraint(
                fields=("attribute_definition", "revision_number"),
                name="catalog_attribute_revision_number_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=Q(revision_number__gt=0),
                name="catalog_attribute_revision_number_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(status="PUBLISHED", published_at__isnull=False),
                name="catalog_attribute_revision_publish_timestamp",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=Q(text_max_length__isnull=True)
                | Q(text_min_length__isnull=True)
                | Q(text_max_length__gte=F("text_min_length")),
                name="catalog_attribute_text_length_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=Q(integer_max__isnull=True)
                | Q(integer_min__isnull=True)
                | Q(integer_max__gte=F("integer_min")),
                name="catalog_attribute_integer_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=Q(decimal_max__isnull=True)
                | Q(decimal_min__isnull=True)
                | Q(decimal_max__gte=F("decimal_min")),
                name="catalog_attribute_decimal_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=Q(date_max__isnull=True)
                | Q(date_min__isnull=True)
                | Q(date_max__gte=F("date_min")),
                name="catalog_attribute_date_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="attributedefinitionrevision",
            constraint=models.CheckConstraint(
                condition=Q(max_choices__isnull=True) | Q(max_choices__gt=0),
                name="catalog_attribute_max_choices_positive",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
