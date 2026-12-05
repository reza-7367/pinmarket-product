from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_product_category_assignment_insert_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_current_category_id bigint;
    v_table_owner name;
    v_product_id bigint;
    v_source_category_id bigint;
    v_target_category_id bigint;
    v_transfer_status varchar(10);
    v_locked_product_id bigint;
    v_locked_source_category_id bigint;
    v_locked_target_category_id bigint;
    v_locked_category_count integer;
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

        -- Discover the immutable transfer endpoints without locking. The shared
        -- protocol is Category endpoints (ascending PK) -> Product -> Transfer.
        SELECT product_id, source_category_id, target_category_id
          INTO v_product_id, v_source_category_id, v_target_category_id
          FROM catalog_productcategorytransfer
         WHERE id = NEW.transfer_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Product Category transfer does not exist';
        END IF;

        PERFORM id
          FROM catalog_category
         WHERE id IN (v_source_category_id, v_target_category_id)
         ORDER BY id
         FOR UPDATE;
        GET DIAGNOSTICS v_locked_category_count = ROW_COUNT;
        IF v_locked_category_count <> 2 THEN
            RAISE EXCEPTION 'Product Category transfer endpoints do not both exist';
        END IF;

        SELECT category_id INTO v_current_category_id
          FROM catalog_product
         WHERE id = v_product_id
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Product Category transfer Product does not exist';
        END IF;

        -- Lock the transfer only after its Product and Category endpoints.
        SELECT product_id, source_category_id, target_category_id, status
          INTO v_locked_product_id, v_locked_source_category_id,
               v_locked_target_category_id, v_transfer_status
          FROM catalog_productcategorytransfer
         WHERE id = NEW.transfer_id
         FOR UPDATE;
        IF NOT FOUND
           OR v_locked_product_id IS DISTINCT FROM v_product_id
           OR v_locked_source_category_id IS DISTINCT FROM v_source_category_id
           OR v_locked_target_category_id IS DISTINCT FROM v_target_category_id THEN
            RAISE EXCEPTION 'Product Category transfer identity changed during lock acquisition';
        END IF;

        IF v_product_id IS DISTINCT FROM NEW.product_id
           OR v_source_category_id IS DISTINCT FROM NEW.previous_category_id
           OR v_target_category_id IS DISTINCT FROM NEW.category_id
           OR v_transfer_status IS DISTINCT FROM 'APPROVED'
           OR v_current_category_id IS DISTINCT FROM v_source_category_id THEN
            RAISE EXCEPTION 'Transfer assignment history does not match an approved transfer or has a stale source Category';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Unsupported Product Category assignment type';
END;
$$;
"""

REVERSE_SQL = r"""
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
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0049_attribute_value_choice_trigger_lock_order"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
