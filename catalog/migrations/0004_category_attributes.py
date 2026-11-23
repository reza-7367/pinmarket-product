from django.db import migrations, models
import django.db.models.deletion


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_category_attribute_guard_fn() RETURNS trigger AS $$
DECLARE
    category_status varchar(12);
    definition_revision_id bigint;
    inherited_required boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT status INTO category_status
          FROM catalog_categoryrevision WHERE id = OLD.category_revision_id;
        IF category_status = 'PUBLISHED' THEN
            RAISE EXCEPTION 'Published CategoryRevision attribute configuration is immutable';
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' AND (
        NEW.category_revision_id <> OLD.category_revision_id
        OR NEW.attribute_definition_id <> OLD.attribute_definition_id
    ) THEN
        RAISE EXCEPTION 'CategoryAttribute ownership is immutable';
    END IF;

    SELECT status INTO category_status
      FROM catalog_categoryrevision WHERE id = NEW.category_revision_id;
    IF category_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'CategoryAttribute can only be changed on a draft CategoryRevision';
    END IF;

    SELECT current_published_revision_id INTO definition_revision_id
      FROM catalog_attributedefinition WHERE id = NEW.attribute_definition_id;
    IF definition_revision_id IS NULL THEN
        RAISE EXCEPTION 'AttributeDefinition must have a published revision before category assignment';
    END IF;

    WITH RECURSIVE ancestors(id, parent_revision_id, depth) AS (
        SELECT id, parent_revision_id, 1
          FROM catalog_categoryrevision
         WHERE id = (SELECT parent_revision_id FROM catalog_categoryrevision WHERE id = NEW.category_revision_id)
        UNION ALL
        SELECT parent.id, parent.parent_revision_id, ancestors.depth + 1
          FROM catalog_categoryrevision parent
          JOIN ancestors ON parent.id = ancestors.parent_revision_id
    )
    SELECT config.is_required
      INTO inherited_required
      FROM ancestors
      JOIN catalog_categoryattribute config
        ON config.category_revision_id = ancestors.id
       AND config.attribute_definition_id = NEW.attribute_definition_id
     ORDER BY ancestors.depth
     LIMIT 1;

    IF COALESCE(inherited_required, false)
       AND (NOT NEW.is_enabled OR NOT NEW.is_required) THEN
        RAISE EXCEPTION 'A child CategoryRevision cannot weaken or disable a required inherited attribute';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER catalog_category_attribute_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_categoryattribute
FOR EACH ROW EXECUTE FUNCTION catalog_category_attribute_guard_fn();
"""


REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_category_attribute_guard ON catalog_categoryattribute;
DROP FUNCTION IF EXISTS catalog_category_attribute_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0003_attribute_definitions"),
    ]

    operations = [
        migrations.CreateModel(
            name="CategoryAttribute",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_enabled", models.BooleanField(default=True)),
                ("is_required", models.BooleanField(default=False)),
                ("is_filterable", models.BooleanField(default=False)),
                ("is_searchable", models.BooleanField(default=False)),
                ("display_order", models.PositiveIntegerField(default=0)),
                ("attribute_definition", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="category_configurations",
                    to="catalog.attributedefinition",
                )),
                ("category_revision", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="attribute_configurations",
                    to="catalog.categoryrevision",
                )),
            ],
            options={
                "ordering": ("display_order", "attribute_definition_id"),
                "verbose_name": "ویژگی دسته‌بندی",
                "verbose_name_plural": "ویژگی‌های دسته‌بندی",
            },
        ),
        migrations.AddConstraint(
            model_name="categoryattribute",
            constraint=models.UniqueConstraint(
                fields=("category_revision", "attribute_definition"),
                name="catalog_category_attribute_uniq",
            ),
        ),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
