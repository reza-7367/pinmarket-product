from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid
from django.db.models import F, Q


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_category_is_valid_published_leaf_fn(p_category_id bigint)
RETURNS boolean LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_revision_id bigint;
    v_revision_category_id bigint;
    v_revision_status varchar(12);
BEGIN
    IF EXISTS (
        SELECT 1
          FROM catalog_category c
          LEFT JOIN catalog_categoryrevision r ON r.id = c.current_published_revision_id
         WHERE c.current_published_revision_id IS NOT NULL
           AND (r.id IS NULL OR r.category_id IS DISTINCT FROM c.id OR r.status IS DISTINCT FROM 'PUBLISHED')
    ) THEN
        RETURN FALSE;
    END IF;
    IF EXISTS (
        SELECT 1 FROM catalog_category c
         WHERE c.current_published_revision_id IS NULL
           AND EXISTS (SELECT 1 FROM catalog_categoryrevision r WHERE r.category_id=c.id AND r.status='PUBLISHED')
    ) THEN
        RETURN FALSE;
    END IF;
    SELECT c.current_published_revision_id INTO v_revision_id
      FROM catalog_category c WHERE c.id = p_category_id;
    IF v_revision_id IS NULL THEN
        RETURN FALSE;
    END IF;
    SELECT category_id, status INTO v_revision_category_id, v_revision_status
      FROM catalog_categoryrevision WHERE id = v_revision_id;
    IF v_revision_category_id IS DISTINCT FROM p_category_id OR v_revision_status IS DISTINCT FROM 'PUBLISHED' THEN
        RETURN FALSE;
    END IF;
    IF EXISTS (
        SELECT 1
          FROM catalog_category child
          JOIN catalog_categoryrevision child_revision ON child_revision.id = child.current_published_revision_id
          JOIN catalog_categoryrevision parent_revision ON parent_revision.id = child_revision.parent_revision_id
         WHERE child.id <> p_category_id
           AND parent_revision.category_id = p_category_id
    ) THEN
        RETURN FALSE;
    END IF;
    RETURN TRUE;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_product_category_assignment_insert_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_current_category_id bigint;
    v_table_owner name;
    v_product_id bigint;
    v_source_category_id bigint;
    v_target_category_id bigint;
    v_transfer_status varchar(10);
BEGIN
    IF NEW.assignment_type = 'INITIAL' THEN
        IF pg_trigger_depth() < 2 THEN
            RAISE EXCEPTION 'Initial Product Category history is created only by the Product insert trigger';
        END IF;
        SELECT category_id INTO v_current_category_id FROM catalog_product WHERE id = NEW.product_id;
        IF v_current_category_id IS DISTINCT FROM NEW.category_id
           OR NEW.previous_category_id IS NOT NULL OR NEW.transfer_id IS NOT NULL
           OR NOT EXISTS (SELECT 1 FROM catalog_product WHERE id=NEW.product_id AND created_by_id IS NOT DISTINCT FROM NEW.assigned_by_id) THEN
            RAISE EXCEPTION 'Initial Product Category history does not match its Product';
        END IF;
        RETURN NEW;
    ELSIF NEW.assignment_type = 'TRANSFER' THEN
        SELECT pg_get_userbyid(relowner) INTO v_table_owner FROM pg_class WHERE oid = TG_RELID;
        IF current_user <> v_table_owner THEN
            RAISE EXCEPTION 'Product Category transfer history requires the privileged verifier';
        END IF;
        SELECT product_id, source_category_id, target_category_id, status
          INTO v_product_id, v_source_category_id, v_target_category_id, v_transfer_status
          FROM catalog_productcategorytransfer WHERE id = NEW.transfer_id FOR UPDATE;
        IF v_product_id IS DISTINCT FROM NEW.product_id
           OR v_source_category_id IS DISTINCT FROM NEW.previous_category_id
           OR v_target_category_id IS DISTINCT FROM NEW.category_id
           OR v_transfer_status IS DISTINCT FROM 'APPROVED' THEN
            RAISE EXCEPTION 'Transfer assignment history does not match an approved transfer';
        END IF;
        SELECT category_id INTO v_current_category_id FROM catalog_product WHERE id = NEW.product_id FOR UPDATE;
        IF v_current_category_id IS DISTINCT FROM NEW.previous_category_id THEN
            RAISE EXCEPTION 'Product Category transfer history has a stale source Category';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Unsupported Product Category assignment type';
END;
$$;

CREATE OR REPLACE FUNCTION catalog_product_category_transfer_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_owner name; v_product_category_id bigint;
BEGIN
    SELECT pg_get_userbyid(relowner) INTO v_owner FROM pg_class WHERE oid = TG_RELID;
    IF current_user <> v_owner THEN
        RAISE EXCEPTION 'Product Category transfer aggregate requires the privileged verifier';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Product Category transfer requests are immutable and cannot be deleted';
    ELSIF TG_OP = 'INSERT' THEN
        -- Global lock order: both Category identities (ascending PK), then Product.
        PERFORM id FROM catalog_category
         WHERE id IN (NEW.source_category_id, NEW.target_category_id)
         ORDER BY id FOR UPDATE;
        SELECT category_id INTO v_product_category_id
          FROM catalog_product WHERE id = NEW.product_id FOR UPDATE;
        IF v_product_category_id IS DISTINCT FROM NEW.source_category_id
           OR NEW.source_category_id = NEW.target_category_id
           OR NOT catalog_category_is_valid_published_leaf_fn(NEW.target_category_id)
           OR (
                EXISTS (SELECT 1 FROM catalog_category WHERE id = NEW.source_category_id
                         AND current_published_revision_id IS NOT NULL)
                AND NOT catalog_category_is_valid_published_leaf_fn(NEW.source_category_id)
           )
           OR NEW.status <> 'SUBMITTED'
           OR NEW.decided_at IS NOT NULL OR NEW.committed_at IS NOT NULL
           OR NOT EXISTS (
                SELECT 1 FROM accounts_user u
                 WHERE u.id = NEW.submitted_by_id AND u.is_active IS TRUE
           )
           OR NOT EXISTS (
                SELECT 1
                  FROM catalog_catalogroleassignment a
                  JOIN catalog_catalogscope s ON s.id = a.scope_id
                  JOIN catalog_catalogrolepermission rp ON rp.role = a.role
                  JOIN catalog_catalogpermission p ON p.id = rp.permission_id
                 WHERE a.user_id = NEW.submitted_by_id
                   AND a.is_active IS TRUE
                   AND p.code = 'catalog.edit_draft'
                   AND (
                       (s.scope_type = 'CATEGORY' AND s.category_id = NEW.source_category_id)
                       OR s.scope_type = 'GLOBAL'
                   )
           ) THEN
            RAISE EXCEPTION 'Invalid or unauthorized Product Category transfer submission';
        END IF;
        RETURN NEW;
    END IF;
    IF (to_jsonb(NEW) - 'status' - 'decided_at' - 'committed_at')
       IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'decided_at' - 'committed_at') THEN
        RAISE EXCEPTION 'Product Category transfer request evidence is immutable';
    END IF;
    IF NOT ((OLD.status = 'SUBMITTED' AND NEW.status IN ('APPROVED','REJECTED','STALE'))
         OR (OLD.status = 'APPROVED' AND NEW.status IN ('COMMITTED','STALE'))) THEN
        RAISE EXCEPTION 'Invalid Product Category transfer state transition';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_product_category_transfer_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productcategorytransfer
FOR EACH ROW EXECUTE FUNCTION catalog_product_category_transfer_guard_fn();

CREATE OR REPLACE FUNCTION catalog_product_category_transfer_decision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_owner name; v_status varchar(10); v_submitter_id bigint;
    v_product_id bigint; v_product_category_id bigint;
    v_source_id bigint; v_target_id bigint; v_expected_category_id bigint;
    v_user_id bigint; v_role varchar(32); v_scope_id bigint;
    v_scope_type varchar(12); v_scope_category_id bigint; v_active boolean;
BEGIN
    SELECT pg_get_userbyid(relowner) INTO v_owner FROM pg_class WHERE oid = TG_RELID;
    IF current_user <> v_owner THEN
        RAISE EXCEPTION 'Product Category transfer decisions require the privileged verifier';
    END IF;
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Product Category transfer decisions are append-only';
    END IF;
    -- Discover immutable endpoint IDs, then acquire Category -> Product -> Transfer locks.
    SELECT product_id, source_category_id, target_category_id
      INTO v_product_id, v_source_id, v_target_id
      FROM catalog_productcategorytransfer WHERE id = NEW.transfer_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Product Category transfer request does not exist';
    END IF;
    PERFORM id FROM catalog_category
     WHERE id IN (v_source_id, v_target_id)
     ORDER BY id FOR UPDATE;
    SELECT category_id INTO v_product_category_id
      FROM catalog_product WHERE id = v_product_id FOR UPDATE;
    SELECT status, submitted_by_id
      INTO v_status, v_submitter_id
      FROM catalog_productcategorytransfer WHERE id = NEW.transfer_id FOR UPDATE;
    IF v_status IS DISTINCT FROM 'SUBMITTED'
       OR v_product_category_id IS DISTINCT FROM v_source_id
       OR NEW.reviewer_id = v_submitter_id
       OR NOT catalog_category_is_valid_published_leaf_fn(v_target_id) THEN
        RAISE EXCEPTION 'Transfer decision is stale or reviewer is the submitter';
    END IF;
    v_expected_category_id := CASE NEW.side WHEN 'SOURCE' THEN v_source_id WHEN 'TARGET' THEN v_target_id ELSE NULL END;
    SELECT a.user_id, a.role, a.scope_id, a.is_active, s.scope_type, s.category_id
      INTO v_user_id, v_role, v_scope_id, v_active, v_scope_type, v_scope_category_id
      FROM catalog_catalogroleassignment a
      JOIN catalog_catalogscope s ON s.id = a.scope_id
     WHERE a.id = NEW.authority_assignment_id FOR SHARE OF a;
    IF v_user_id IS DISTINCT FROM NEW.reviewer_id OR v_role IS DISTINCT FROM 'CATALOG_ADMIN'
       OR v_active IS NOT TRUE OR v_scope_id IS DISTINCT FROM NEW.authority_scope_id
       OR v_scope_type IS DISTINCT FROM 'CATEGORY'
       OR v_scope_category_id IS DISTINCT FROM v_expected_category_id
       OR NOT EXISTS (SELECT 1 FROM accounts_user u WHERE u.id = NEW.reviewer_id AND u.is_active IS TRUE)
       OR NOT EXISTS (
            SELECT 1 FROM catalog_catalogrolepermission rp
            JOIN catalog_catalogpermission p ON p.id = rp.permission_id
            WHERE rp.role = 'CATALOG_ADMIN' AND p.code = 'catalog.permission_manage'
       ) THEN
        RAISE EXCEPTION 'Transfer decision lacks exact active side-specific CATALOG_ADMIN authority';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_product_category_transfer_decision_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productcategorytransferdecision
FOR EACH ROW EXECUTE FUNCTION catalog_product_category_transfer_decision_guard_fn();

CREATE OR REPLACE FUNCTION catalog_product_category_transfer_decision_apply_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.decision = 'REJECT' THEN
        UPDATE catalog_productcategorytransfer
           SET status = 'REJECTED', decided_at = clock_timestamp()
         WHERE id = NEW.transfer_id AND status = 'SUBMITTED';
    ELSIF (
        SELECT count(*) = 2 AND count(DISTINCT reviewer_id) = 2
          FROM catalog_productcategorytransferdecision
         WHERE transfer_id = NEW.transfer_id AND decision = 'APPROVE'
    ) THEN
        IF EXISTS (
            SELECT 1
              FROM catalog_productcategorytransferdecision d
              JOIN catalog_productcategorytransfer t ON t.id = d.transfer_id
              JOIN catalog_catalogroleassignment a ON a.id = d.authority_assignment_id
              JOIN catalog_catalogscope s ON s.id = a.scope_id
             WHERE d.transfer_id = NEW.transfer_id
               AND d.decision = 'APPROVE'
               AND (
                   a.is_active IS NOT TRUE
                   OR a.user_id IS DISTINCT FROM d.reviewer_id
                   OR a.role IS DISTINCT FROM 'CATALOG_ADMIN'
                   OR s.scope_type IS DISTINCT FROM 'CATEGORY'
                   OR s.category_id IS DISTINCT FROM
                      CASE d.side WHEN 'SOURCE' THEN t.source_category_id ELSE t.target_category_id END
                   OR NOT EXISTS (
                       SELECT 1 FROM catalog_catalogrolepermission rp
                       JOIN catalog_catalogpermission p ON p.id = rp.permission_id
                       WHERE rp.role = 'CATALOG_ADMIN' AND p.code = 'catalog.permission_manage'
                   )
                   OR NOT EXISTS (
                       SELECT 1 FROM accounts_user u
                       WHERE u.id = d.reviewer_id AND u.is_active IS TRUE
                   )
                   OR d.reviewer_id = t.submitted_by_id
               )
        ) THEN
            RAISE EXCEPTION 'A transfer approval authority was revoked or is no longer valid';
        END IF;
        UPDATE catalog_productcategorytransfer
           SET status = 'APPROVED', decided_at = clock_timestamp()
         WHERE id = NEW.transfer_id AND status = 'SUBMITTED';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_product_category_transfer_decision_apply
AFTER INSERT ON catalog_productcategorytransferdecision
FOR EACH ROW EXECUTE FUNCTION catalog_product_category_transfer_decision_apply_fn();
"""

REVERSE_SQL = r"""
DROP FUNCTION IF EXISTS catalog_category_is_valid_published_leaf_fn(bigint);
DROP TRIGGER IF EXISTS catalog_product_category_transfer_decision_apply ON catalog_productcategorytransferdecision;
DROP FUNCTION IF EXISTS catalog_product_category_transfer_decision_apply_fn();
DROP TRIGGER IF EXISTS catalog_product_category_transfer_decision_guard ON catalog_productcategorytransferdecision;
DROP FUNCTION IF EXISTS catalog_product_category_transfer_decision_guard_fn();
DROP TRIGGER IF EXISTS catalog_product_category_transfer_guard ON catalog_productcategorytransfer;
DROP FUNCTION IF EXISTS catalog_product_category_transfer_guard_fn();

CREATE OR REPLACE FUNCTION catalog_product_category_assignment_insert_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_current_category_id bigint;
    v_table_owner name;
BEGIN
    IF NEW.assignment_type = 'INITIAL' THEN
        IF pg_trigger_depth() < 2 THEN
            RAISE EXCEPTION 'Initial Product Category history is created only by the Product insert trigger';
        END IF;
        SELECT category_id INTO v_current_category_id FROM catalog_product WHERE id = NEW.product_id;
        IF v_current_category_id IS DISTINCT FROM NEW.category_id
           OR NOT EXISTS (SELECT 1 FROM catalog_product WHERE id=NEW.product_id AND created_by_id IS NOT DISTINCT FROM NEW.assigned_by_id) THEN
            RAISE EXCEPTION 'Initial Product Category history does not match its Product';
        END IF;
        RETURN NEW;
    ELSIF NEW.assignment_type = 'TRANSFER' THEN
        SELECT pg_get_userbyid(relowner) INTO v_table_owner FROM pg_class WHERE oid = TG_RELID;
        IF current_user <> v_table_owner THEN
            RAISE EXCEPTION 'Product Category transfer history requires the privileged verifier';
        END IF;
        SELECT category_id INTO v_current_category_id FROM catalog_product WHERE id = NEW.product_id FOR UPDATE;
        IF v_current_category_id IS DISTINCT FROM NEW.previous_category_id THEN
            RAISE EXCEPTION 'Product Category transfer history has a stale source Category';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Unsupported Product Category assignment type';
END;
$$;
"""

def install_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor: cursor.execute(FORWARD_SQL)

def remove_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor: cursor.execute(REVERSE_SQL)

class Migration(migrations.Migration):
    dependencies = [("catalog", "0038_product_category_assignment_history"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="ProductCategoryTransfer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("operation_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("reason", models.TextField()),
                ("status", models.CharField(choices=[("SUBMITTED","ارسال‌شده"),("APPROVED","تأییدشده"),("REJECTED","ردشده"),("STALE","منقضی به‌علت تغییر مبدأ"),("COMMITTED","اعمال‌شده")], default="SUBMITTED", max_length=10)),
                ("submitted_at", models.DateTimeField(auto_now_add=True)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("committed_at", models.DateTimeField(blank=True, null=True)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="category_transfers", to="catalog.product")),
                ("source_category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="outgoing_category_transfers", to="catalog.category")),
                ("target_category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="incoming_category_transfers", to="catalog.category")),
                ("submitted_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="submitted_product_category_transfers", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-submitted_at", "-pk")},
        ),
        migrations.CreateModel(
            name="ProductCategoryTransferDecision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("side", models.CharField(choices=[("SOURCE","مبدأ"),("TARGET","مقصد")], max_length=6)),
                ("decision", models.CharField(choices=[("APPROVE","تأیید"),("REJECT","رد")], max_length=7)),
                ("comment", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("authority_assignment", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="product_category_transfer_decisions", to="catalog.catalogroleassignment")),
                ("authority_scope", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="product_category_transfer_decisions", to="catalog.catalogscope")),
                ("reviewer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="product_category_transfer_decisions", to=settings.AUTH_USER_MODEL)),
                ("transfer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="decisions", to="catalog.productcategorytransfer")),
            ],
            options={"ordering": ("transfer_id", "side", "pk")},
        ),
        migrations.AddField(model_name="productcategoryassignment", name="transfer", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="category_assignments", to="catalog.productcategorytransfer")),
        migrations.RemoveConstraint(model_name="productcategoryassignment", name="catalog_product_category_assignment_shape"),
        migrations.AddConstraint(model_name="productcategoryassignment", constraint=models.CheckConstraint(condition=(Q(assignment_type="INITIAL", previous_category__isnull=True, transfer__isnull=True) | (Q(assignment_type="TRANSFER", previous_category__isnull=False, transfer__isnull=False) & ~Q(category=F("previous_category")))), name="catalog_product_category_assignment_shape")),
        migrations.AddConstraint(model_name="productcategoryassignment", constraint=models.UniqueConstraint(fields=("transfer",), condition=Q(transfer__isnull=False), name="catalog_product_cat_assignment_xfer_uniq")),
        migrations.AddConstraint(model_name="productcategorytransfer", constraint=models.CheckConstraint(condition=~Q(source_category=F("target_category")), name="catalog_product_category_transfer_distinct")),
        migrations.AddConstraint(model_name="productcategorytransfer", constraint=models.CheckConstraint(condition=(Q(status="SUBMITTED", decided_at__isnull=True, committed_at__isnull=True) | Q(status__in=["APPROVED","REJECTED","STALE"], decided_at__isnull=False, committed_at__isnull=True) | Q(status="COMMITTED", decided_at__isnull=False, committed_at__isnull=False)), name="catalog_product_category_transfer_timestamps")),
        migrations.AddConstraint(model_name="productcategorytransfer", constraint=models.UniqueConstraint(fields=("product",), condition=Q(status__in=["SUBMITTED","APPROVED"]), name="catalog_product_category_transfer_open_uniq")),
        migrations.AddConstraint(model_name="productcategorytransferdecision", constraint=models.CheckConstraint(condition=Q(side__in=["SOURCE","TARGET"], decision__in=["APPROVE","REJECT"]), name="catalog_product_cat_xfer_decision_valid")),
        migrations.AddConstraint(model_name="productcategorytransferdecision", constraint=models.UniqueConstraint(fields=("transfer","side"), name="catalog_product_cat_xfer_side_uniq")),
        migrations.AddConstraint(model_name="productcategorytransferdecision", constraint=models.UniqueConstraint(fields=("transfer","reviewer"), name="catalog_product_cat_xfer_reviewer_uniq")),
        migrations.AddIndex(model_name="productcategorytransfer", index=models.Index(fields=["product","status"], name="cat_prod_cat_xfer_status_idx")),
        migrations.AddIndex(model_name="productcategorytransfer", index=models.Index(fields=["source_category","status"], name="catalog_cat_xfer_source_idx")),
        migrations.AddIndex(model_name="productcategorytransfer", index=models.Index(fields=["target_category","status"], name="catalog_cat_xfer_target_idx")),
        migrations.RunPython(install_triggers, remove_triggers),
    ]
