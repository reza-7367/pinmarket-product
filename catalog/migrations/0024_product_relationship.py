import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


RELATIONSHIP_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_product_relationship_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_owner_id bigint;
    v_source_key text;
    v_target_key text;
    v_reaches_source boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Product relationship revisions are retained permanently';
    END IF;
    IF TG_OP = 'INSERT' AND NEW.status <> 'DRAFT' THEN
        RAISE EXCEPTION 'Product relationship revisions must start as DRAFT';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.status = 'PUBLISHED' THEN
        RAISE EXCEPTION 'Published product relationship revisions are immutable';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.id IS DISTINCT FROM OLD.id
        OR NEW.relationship_id IS DISTINCT FROM OLD.relationship_id
        OR NEW.revision_number IS DISTINCT FROM OLD.revision_number
        OR NEW.created_at IS DISTINCT FROM OLD.created_at
        OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
    ) THEN
        RAISE EXCEPTION 'Relationship revision identity fields are immutable';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.status = 'DRAFT' AND EXISTS (
        SELECT 1 FROM catalog_catalogreviewrequest rq
        WHERE rq.product_relationship_revision_id = OLD.id
    ) AND (
        NEW.relationship_type IS DISTINCT FROM OLD.relationship_type
        OR NEW.source_product_id IS DISTINCT FROM OLD.source_product_id
        OR NEW.source_product_revision_id IS DISTINCT FROM OLD.source_product_revision_id
        OR NEW.source_product_model_id IS DISTINCT FROM OLD.source_product_model_id
        OR NEW.source_product_model_revision_id IS DISTINCT FROM OLD.source_product_model_revision_id
        OR NEW.source_product_variant_id IS DISTINCT FROM OLD.source_product_variant_id
        OR NEW.source_product_variant_revision_id IS DISTINCT FROM OLD.source_product_variant_revision_id
        OR NEW.target_product_id IS DISTINCT FROM OLD.target_product_id
        OR NEW.target_product_revision_id IS DISTINCT FROM OLD.target_product_revision_id
        OR NEW.target_product_model_id IS DISTINCT FROM OLD.target_product_model_id
        OR NEW.target_product_model_revision_id IS DISTINCT FROM OLD.target_product_model_revision_id
        OR NEW.target_product_variant_id IS DISTINCT FROM OLD.target_product_variant_id
        OR NEW.target_product_variant_revision_id IS DISTINCT FROM OLD.target_product_variant_revision_id
        OR NEW.rationale IS DISTINCT FROM OLD.rationale
    ) THEN
        RAISE EXCEPTION 'Relationship revision content is frozen while under review';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.status = 'DRAFT' AND NEW.status = 'PUBLISHED' AND NOT EXISTS (
        SELECT 1 FROM catalog_catalogreviewrequest rq
        JOIN catalog_catalogpublicationgroupmember gm ON gm.review_request_id = rq.id
        JOIN catalog_catalogpublicationgroup grp ON grp.id = gm.group_id
        WHERE rq.product_relationship_revision_id = NEW.id
          AND rq.status = 'APPROVED'
          AND rq.action = 'PUBLISH'
          AND grp.status = 'DRAFT'
          AND current_setting('pinmarket.catalog_publication_group_id', true) = grp.id::text
    ) THEN
        RAISE EXCEPTION 'Relationship revision publication requires an approved PublicationGroup';
    END IF;

    IF NEW.source_product_id IS NOT NULL THEN
        SELECT product_id INTO v_owner_id FROM catalog_productrevision WHERE id = NEW.source_product_revision_id;
        IF v_owner_id IS DISTINCT FROM NEW.source_product_id THEN
            RAISE EXCEPTION 'Source Product revision does not belong to source Product identity';
        END IF;
    ELSIF NEW.source_product_model_id IS NOT NULL THEN
        SELECT product_model_id INTO v_owner_id FROM catalog_productmodelrevision WHERE id = NEW.source_product_model_revision_id;
        IF v_owner_id IS DISTINCT FROM NEW.source_product_model_id THEN
            RAISE EXCEPTION 'Source ProductModel revision does not belong to source identity';
        END IF;
    ELSIF NEW.source_product_variant_id IS NOT NULL THEN
        SELECT product_variant_id INTO v_owner_id FROM catalog_productvariantrevision WHERE id = NEW.source_product_variant_revision_id;
        IF v_owner_id IS DISTINCT FROM NEW.source_product_variant_id THEN
            RAISE EXCEPTION 'Source ProductVariant revision does not belong to source identity';
        END IF;
    END IF;

    IF NEW.target_product_id IS NOT NULL THEN
        SELECT product_id INTO v_owner_id FROM catalog_productrevision WHERE id = NEW.target_product_revision_id;
        IF v_owner_id IS DISTINCT FROM NEW.target_product_id THEN
            RAISE EXCEPTION 'Target Product revision does not belong to target Product identity';
        END IF;
    ELSIF NEW.target_product_model_id IS NOT NULL THEN
        SELECT product_model_id INTO v_owner_id FROM catalog_productmodelrevision WHERE id = NEW.target_product_model_revision_id;
        IF v_owner_id IS DISTINCT FROM NEW.target_product_model_id THEN
            RAISE EXCEPTION 'Target ProductModel revision does not belong to target identity';
        END IF;
    ELSIF NEW.target_product_variant_id IS NOT NULL THEN
        SELECT product_variant_id INTO v_owner_id FROM catalog_productvariantrevision WHERE id = NEW.target_product_variant_revision_id;
        IF v_owner_id IS DISTINCT FROM NEW.target_product_variant_id THEN
            RAISE EXCEPTION 'Target ProductVariant revision does not belong to target identity';
        END IF;
    END IF;

    IF NEW.status = 'PUBLISHED' THEN
        -- Lock endpoint identities in a stable cross-table order before reading
        -- their current pointers. The service uses the same revision-then-identity
        -- protocol; this keeps the database guard safe for every publication path.
        PERFORM 1
          FROM catalog_product
         WHERE id IN (NEW.source_product_id, NEW.target_product_id)
         ORDER BY id
         FOR UPDATE;
        PERFORM 1
          FROM catalog_productmodel
         WHERE id IN (NEW.source_product_model_id, NEW.target_product_model_id)
         ORDER BY id
         FOR UPDATE;
        PERFORM 1
          FROM catalog_productvariant
         WHERE id IN (NEW.source_product_variant_id, NEW.target_product_variant_id)
         ORDER BY id
         FOR UPDATE;

        IF NEW.published_at IS NULL THEN
            RAISE EXCEPTION 'Published relationship revision requires published_at';
        END IF;

        IF NEW.source_product_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_product p JOIN catalog_productrevision r ON r.id = p.current_published_revision_id
            WHERE p.id = NEW.source_product_id AND r.id = NEW.source_product_revision_id AND r.status = 'PUBLISHED'
        ) THEN RAISE EXCEPTION 'Source Product revision must be the current published revision'; END IF;
        IF NEW.source_product_model_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productmodel p JOIN catalog_productmodelrevision r ON r.id = p.current_published_revision_id
            WHERE p.id = NEW.source_product_model_id AND r.id = NEW.source_product_model_revision_id AND r.status = 'PUBLISHED'
        ) THEN RAISE EXCEPTION 'Source ProductModel revision must be current and published'; END IF;
        IF NEW.source_product_variant_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productvariant p JOIN catalog_productvariantrevision r ON r.id = p.current_published_revision_id
            WHERE p.id = NEW.source_product_variant_id AND r.id = NEW.source_product_variant_revision_id AND r.status = 'PUBLISHED'
        ) THEN RAISE EXCEPTION 'Source ProductVariant revision must be current and published'; END IF;

        IF NEW.target_product_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_product p JOIN catalog_productrevision r ON r.id = p.current_published_revision_id
            WHERE p.id = NEW.target_product_id AND r.id = NEW.target_product_revision_id AND r.status = 'PUBLISHED'
        ) THEN RAISE EXCEPTION 'Target Product revision must be the current published revision'; END IF;
        IF NEW.target_product_model_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productmodel p JOIN catalog_productmodelrevision r ON r.id = p.current_published_revision_id
            WHERE p.id = NEW.target_product_model_id AND r.id = NEW.target_product_model_revision_id AND r.status = 'PUBLISHED'
        ) THEN RAISE EXCEPTION 'Target ProductModel revision must be current and published'; END IF;
        IF NEW.target_product_variant_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productvariant p JOIN catalog_productvariantrevision r ON r.id = p.current_published_revision_id
            WHERE p.id = NEW.target_product_variant_id AND r.id = NEW.target_product_variant_revision_id AND r.status = 'PUBLISHED'
        ) THEN RAISE EXCEPTION 'Target ProductVariant revision must be current and published'; END IF;

        v_source_key := CASE
            WHEN NEW.source_product_id IS NOT NULL THEN 'P:' || NEW.source_product_id::text
            WHEN NEW.source_product_model_id IS NOT NULL THEN 'M:' || NEW.source_product_model_id::text
            ELSE 'V:' || NEW.source_product_variant_id::text END;
        v_target_key := CASE
            WHEN NEW.target_product_id IS NOT NULL THEN 'P:' || NEW.target_product_id::text
            WHEN NEW.target_product_model_id IS NOT NULL THEN 'M:' || NEW.target_product_model_id::text
            ELSE 'V:' || NEW.target_product_variant_id::text END;
        IF v_source_key = v_target_key THEN
            RAISE EXCEPTION 'Product relationship cannot point to itself';
        END IF;

        PERFORM pg_advisory_xact_lock(hashtext('catalog-product-relationship:' || NEW.relationship_type));

        IF NEW.relationship_type IN ('COMPATIBLE_WITH', 'SIMILAR_TO', 'RELATED_TO')
           AND (
                CASE split_part(v_source_key, ':', 1)
                    WHEN 'M' THEN 1 WHEN 'P' THEN 2 WHEN 'V' THEN 3
                END
                >
                CASE split_part(v_target_key, ':', 1)
                    WHEN 'M' THEN 1 WHEN 'P' THEN 2 WHEN 'V' THEN 3
                END
                OR (
                    split_part(v_source_key, ':', 1) = split_part(v_target_key, ':', 1)
                    AND split_part(v_source_key, ':', 2)::bigint
                        > split_part(v_target_key, ':', 2)::bigint
                )
           ) THEN
            RAISE EXCEPTION 'Bidirectional relationship endpoints must use canonical order';
        END IF;

        IF EXISTS (
            SELECT 1
            FROM catalog_productrelationship identity
            JOIN catalog_productrelationshiprevision existing
              ON existing.id = identity.current_published_revision_id
            WHERE identity.id <> NEW.relationship_id
              AND existing.status = 'PUBLISHED'
              AND existing.relationship_type = NEW.relationship_type
              AND (
                (NEW.relationship_type IN ('COMPATIBLE_WITH', 'SIMILAR_TO', 'RELATED_TO')
                 AND (
                    (CASE WHEN existing.source_product_id IS NOT NULL THEN 'P:' || existing.source_product_id::text
                          WHEN existing.source_product_model_id IS NOT NULL THEN 'M:' || existing.source_product_model_id::text
                          ELSE 'V:' || existing.source_product_variant_id::text END) = v_source_key
                    AND
                    (CASE WHEN existing.target_product_id IS NOT NULL THEN 'P:' || existing.target_product_id::text
                          WHEN existing.target_product_model_id IS NOT NULL THEN 'M:' || existing.target_product_model_id::text
                          ELSE 'V:' || existing.target_product_variant_id::text END) = v_target_key
                 ))
                OR
                (NEW.relationship_type NOT IN ('COMPATIBLE_WITH', 'SIMILAR_TO', 'RELATED_TO')
                 AND
                    (CASE WHEN existing.source_product_id IS NOT NULL THEN 'P:' || existing.source_product_id::text
                          WHEN existing.source_product_model_id IS NOT NULL THEN 'M:' || existing.source_product_model_id::text
                          ELSE 'V:' || existing.source_product_variant_id::text END) = v_source_key
                 AND
                    (CASE WHEN existing.target_product_id IS NOT NULL THEN 'P:' || existing.target_product_id::text
                          WHEN existing.target_product_model_id IS NOT NULL THEN 'M:' || existing.target_product_model_id::text
                          ELSE 'V:' || existing.target_product_variant_id::text END) = v_target_key)
              )
        ) THEN
            RAISE EXCEPTION 'Duplicate current published product relationship';
        END IF;

        IF NEW.relationship_type = 'REPLACEMENT' THEN
            WITH RECURSIVE edges(source_key, target_key) AS (
                SELECT
                    CASE WHEN r.source_product_id IS NOT NULL THEN 'P:' || r.source_product_id::text
                         WHEN r.source_product_model_id IS NOT NULL THEN 'M:' || r.source_product_model_id::text
                         ELSE 'V:' || r.source_product_variant_id::text END,
                    CASE WHEN r.target_product_id IS NOT NULL THEN 'P:' || r.target_product_id::text
                         WHEN r.target_product_model_id IS NOT NULL THEN 'M:' || r.target_product_model_id::text
                         ELSE 'V:' || r.target_product_variant_id::text END
                FROM catalog_productrelationship i
                JOIN catalog_productrelationshiprevision r ON r.id = i.current_published_revision_id
                WHERE r.status = 'PUBLISHED' AND r.relationship_type = 'REPLACEMENT'
                  AND i.id <> NEW.relationship_id
            ), reachable(node) AS (
                SELECT v_target_key
                UNION
                SELECT e.target_key FROM edges e JOIN reachable x ON e.source_key = x.node
            )
            SELECT EXISTS(SELECT 1 FROM reachable WHERE node = v_source_key) INTO v_reaches_source;
            IF v_reaches_source THEN
                RAISE EXCEPTION 'REPLACEMENT relationship would create a cycle';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_product_relationship_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productrelationshiprevision
FOR EACH ROW EXECUTE FUNCTION catalog_product_relationship_guard_fn();

CREATE OR REPLACE FUNCTION catalog_product_relationship_identity_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_relationship_id bigint;
    v_status varchar(12);
    v_old_revision_number integer;
    v_new_revision_number integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Product relationship identities are retained permanently';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id THEN
        RAISE EXCEPTION 'Product relationship identity fields are immutable';
    END IF;
    IF NEW.current_published_revision_id IS DISTINCT FROM OLD.current_published_revision_id THEN
        IF NEW.current_published_revision_id IS NULL THEN
            RAISE EXCEPTION 'Published relationship pointer cannot be cleared';
        END IF;
        SELECT relationship_id, status, revision_number INTO v_relationship_id, v_status, v_new_revision_number
          FROM catalog_productrelationshiprevision
         WHERE id = NEW.current_published_revision_id;
        IF v_relationship_id IS DISTINCT FROM NEW.id OR v_status IS DISTINCT FROM 'PUBLISHED' THEN
            RAISE EXCEPTION 'Current relationship pointer must target its own published revision';
        END IF;
        IF OLD.current_published_revision_id IS NOT NULL THEN
            SELECT revision_number INTO v_old_revision_number
              FROM catalog_productrelationshiprevision
             WHERE id = OLD.current_published_revision_id;
            IF v_new_revision_number <= v_old_revision_number THEN
                RAISE EXCEPTION 'Current relationship revision pointer must move forward';
            END IF;
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM catalog_catalogreviewrequest rq
            JOIN catalog_catalogpublicationgroupmember gm ON gm.review_request_id = rq.id
            JOIN catalog_catalogpublicationgroup grp ON grp.id = gm.group_id
            WHERE rq.product_relationship_revision_id = NEW.current_published_revision_id
              AND rq.action = 'PUBLISH'
              AND rq.status IN ('APPROVED', 'PUBLISHED')
              AND grp.status IN ('DRAFT', 'PUBLISHED')
              AND current_setting('pinmarket.catalog_publication_group_id', true) = grp.id::text
        ) THEN
            RAISE EXCEPTION 'Relationship publication pointer requires approved grouped review';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_product_relationship_identity_guard
BEFORE UPDATE OR DELETE ON catalog_productrelationship
FOR EACH ROW EXECUTE FUNCTION catalog_product_relationship_identity_guard_fn();

CREATE OR REPLACE FUNCTION catalog_relationship_scope_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Catalog authorization scopes cannot be deleted';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.scope_type IS DISTINCT FROM OLD.scope_type
           OR NEW.category_id IS DISTINCT FROM OLD.category_id
           OR NEW.product_id IS DISTINCT FROM OLD.product_id
           OR NEW.product_model_id IS DISTINCT FROM OLD.product_model_id
           OR NEW.product_variant_id IS DISTINCT FROM OLD.product_variant_id
           OR NEW.attribute_definition_id IS DISTINCT FROM OLD.attribute_definition_id
           OR NEW.attribute_choice_id IS DISTINCT FROM OLD.attribute_choice_id
           OR NEW.brand_id IS DISTINCT FROM OLD.brand_id
           OR NEW.variant_package_id IS DISTINCT FROM OLD.variant_package_id
           OR NEW.product_relationship_id IS DISTINCT FROM OLD.product_relationship_id
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Catalog authorization scope identity is immutable';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.product_relationship_id IS NOT NULL AND (
        NEW.scope_type <> 'ENTITY'
        OR NEW.category_id IS NOT NULL OR NEW.product_id IS NOT NULL
        OR NEW.product_model_id IS NOT NULL OR NEW.product_variant_id IS NOT NULL
        OR NEW.attribute_definition_id IS NOT NULL OR NEW.attribute_choice_id IS NOT NULL
        OR NEW.brand_id IS NOT NULL OR NEW.variant_package_id IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'ProductRelationship scopes must be exact ENTITY scopes';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_relationship_scope_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_catalogscope
FOR EACH ROW EXECUTE FUNCTION catalog_relationship_scope_guard_fn();

CREATE OR REPLACE FUNCTION catalog_relationship_review_target_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.product_relationship_revision_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productrelationshiprevision
            WHERE id = NEW.product_relationship_revision_id AND status = 'DRAFT'
        ) THEN
            RAISE EXCEPTION 'Catalog relationship review target must be a draft revision';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.product_relationship_revision_id IS DISTINCT FROM OLD.product_relationship_revision_id THEN
        RAISE EXCEPTION 'Catalog relationship review target is immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_relationship_review_target_guard
BEFORE INSERT OR UPDATE ON catalog_catalogreviewrequest
FOR EACH ROW EXECUTE FUNCTION catalog_relationship_review_target_guard_fn();

CREATE OR REPLACE FUNCTION catalog_relationship_review_decision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_creator_id bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN RETURN NEW; END IF;
    SELECT rel.created_by_id INTO v_creator_id
      FROM catalog_catalogreviewrequest rq
      JOIN catalog_productrelationshiprevision rev ON rev.id = rq.product_relationship_revision_id
      JOIN catalog_productrelationship rel ON rel.id = rev.relationship_id
     WHERE rq.id = NEW.request_id;
    IF v_creator_id IS NOT NULL AND NEW.reviewer_id = v_creator_id THEN
        RAISE EXCEPTION 'Relationship creator cannot review or approve own change';
    END IF;
    SELECT rev.created_by_id INTO v_creator_id
      FROM catalog_catalogreviewrequest rq
      JOIN catalog_productrelationshiprevision rev ON rev.id = rq.product_relationship_revision_id
     WHERE rq.id = NEW.request_id;
    IF v_creator_id IS NOT NULL AND NEW.reviewer_id = v_creator_id THEN
        RAISE EXCEPTION 'Relationship revision creator cannot review or approve own change';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_relationship_review_decision_guard
BEFORE INSERT ON catalog_catalogreviewdecision
FOR EACH ROW EXECUTE FUNCTION catalog_relationship_review_decision_guard_fn();
"""

RELATIONSHIP_REVERSE_SQL = """
DROP TRIGGER IF EXISTS catalog_relationship_scope_guard ON catalog_catalogscope;
DROP FUNCTION IF EXISTS catalog_relationship_scope_guard_fn();
DROP TRIGGER IF EXISTS catalog_relationship_review_decision_guard ON catalog_catalogreviewdecision;
DROP FUNCTION IF EXISTS catalog_relationship_review_decision_guard_fn();
DROP TRIGGER IF EXISTS catalog_relationship_review_target_guard ON catalog_catalogreviewrequest;
DROP FUNCTION IF EXISTS catalog_relationship_review_target_guard_fn();
DROP TRIGGER IF EXISTS catalog_product_relationship_identity_guard ON catalog_productrelationship;
DROP FUNCTION IF EXISTS catalog_product_relationship_identity_guard_fn();
DROP TRIGGER IF EXISTS catalog_product_relationship_guard ON catalog_productrelationshiprevision;
DROP FUNCTION IF EXISTS catalog_product_relationship_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0023_catalog_publication_group"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProductRelationship",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_catalog_product_relationships", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("id",), "verbose_name": "هویت رابطه محصول", "verbose_name_plural": "هویت روابط محصولات"},
        ),
        migrations.CreateModel(
            name="ProductRelationshipRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("relationship_type", models.CharField(choices=[("REPLACEMENT", "جایگزین"), ("COMPATIBLE_WITH", "سازگار با"), ("SIMILAR_TO", "مشابه"), ("ACCESSORY_FOR", "لوازم جانبی برای"), ("RELATED_TO", "مرتبط با")], max_length=24)),
                ("rationale", models.CharField(blank=True, max_length=500)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("relationship", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revisions", to="catalog.productrelationship")),
                ("source_product", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.product")),
                ("source_product_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productrevision")),
                ("source_product_model", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productmodel")),
                ("source_product_model_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productmodelrevision")),
                ("source_product_variant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productvariant")),
                ("source_product_variant_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productvariantrevision")),
                ("target_product", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.product")),
                ("target_product_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productrevision")),
                ("target_product_model", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productmodel")),
                ("target_product_model_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productmodelrevision")),
                ("target_product_variant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productvariant")),
                ("target_product_variant_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productvariantrevision")),
            ],
            options={"ordering": ("relationship_id", "revision_number"), "verbose_name": "نسخه رابطه محصول", "verbose_name_plural": "نسخه‌های رابطه محصولات"},
        ),
        migrations.AddField(
            model_name="productrelationship",
            name="current_published_revision",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productrelationshiprevision"),
        ),
        migrations.AddConstraint(model_name="productrelationshiprevision", constraint=models.UniqueConstraint(fields=("relationship", "revision_number"), name="catalog_relationship_revision_number_uniq")),
        migrations.AddConstraint(model_name="productrelationshiprevision", constraint=models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_relationship_revision_number_positive")),
        migrations.AddConstraint(model_name="productrelationshiprevision", constraint=models.CheckConstraint(condition=Q(status="DRAFT", published_at__isnull=True) | Q(status="PUBLISHED", published_at__isnull=False), name="catalog_relationship_revision_publish_ts")),
        migrations.AddConstraint(model_name="productrelationshiprevision", constraint=models.CheckConstraint(condition=Q(relationship_type__in=["REPLACEMENT", "COMPATIBLE_WITH", "SIMILAR_TO", "ACCESSORY_FOR", "RELATED_TO"]), name="catalog_relationship_type_valid")),
        migrations.AddConstraint(model_name="productrelationshiprevision", constraint=models.CheckConstraint(condition=(
            Q(source_product__isnull=False, source_product_revision__isnull=False, source_product_model__isnull=True, source_product_model_revision__isnull=True, source_product_variant__isnull=True, source_product_variant_revision__isnull=True)
            | Q(source_product__isnull=True, source_product_revision__isnull=True, source_product_model__isnull=False, source_product_model_revision__isnull=False, source_product_variant__isnull=True, source_product_variant_revision__isnull=True)
            | Q(source_product__isnull=True, source_product_revision__isnull=True, source_product_model__isnull=True, source_product_model_revision__isnull=True, source_product_variant__isnull=False, source_product_variant_revision__isnull=False)
        ), name="catalog_relationship_source_shape")),
        migrations.AddConstraint(model_name="productrelationshiprevision", constraint=models.CheckConstraint(condition=(
            Q(target_product__isnull=False, target_product_revision__isnull=False, target_product_model__isnull=True, target_product_model_revision__isnull=True, target_product_variant__isnull=True, target_product_variant_revision__isnull=True)
            | Q(target_product__isnull=True, target_product_revision__isnull=True, target_product_model__isnull=False, target_product_model_revision__isnull=False, target_product_variant__isnull=True, target_product_variant_revision__isnull=True)
            | Q(target_product__isnull=True, target_product_revision__isnull=True, target_product_model__isnull=True, target_product_model_revision__isnull=True, target_product_variant__isnull=False, target_product_variant_revision__isnull=False)
        ), name="catalog_relationship_target_shape")),
        migrations.AddIndex(model_name="productrelationshiprevision", index=models.Index(fields=["relationship_type", "status"], name="catalog_rel_type_status_idx")),
        migrations.AddField(model_name="catalogscope", name="product_relationship", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productrelationship")),
        migrations.RemoveConstraint(model_name="catalogscope", name="catalog_scope_shape_valid"),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.CheckConstraint(condition=(
            Q(scope_type="GLOBAL", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="CATEGORY", category__isnull=False, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=False, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=False, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=False, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=False, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=False, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=False, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=False, variant_package__isnull=True, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=False, product_relationship__isnull=True)
            | Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True, product_relationship__isnull=False)
        ), name="catalog_scope_shape_valid")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(fields=("scope_type", "product_relationship"), condition=Q(product_relationship__isnull=False), name="catalog_relationship_scope_uniq")),
        migrations.AddField(model_name="catalogreviewrequest", name="product_relationship_revision", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="review_requests", to="catalog.productrelationshiprevision")),
        migrations.RemoveConstraint(model_name="catalogreviewrequest", name="catalog_review_exactly_one_revision"),
        migrations.AddConstraint(model_name="catalogreviewrequest", constraint=models.CheckConstraint(condition=(
            Q(category_revision__isnull=False, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=False, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=False, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=False, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=False, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=False, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=False, variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=False, product_relationship_revision__isnull=True)
            | Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=False)
        ), name="catalog_review_exactly_one_revision")),
        migrations.AddConstraint(model_name="catalogreviewrequest", constraint=models.UniqueConstraint(fields=("product_relationship_revision",), condition=Q(product_relationship_revision__isnull=False), name="catalog_review_relationship_uniq")),
        migrations.RunSQL(sql=RELATIONSHIP_GUARD_SQL, reverse_sql=RELATIONSHIP_REVERSE_SQL),
    ]
