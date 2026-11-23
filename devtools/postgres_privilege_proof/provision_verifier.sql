-- Disposable proof only. Run as the temporary PostgreSQL administrator.
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;

CREATE SCHEMA proof_private AUTHORIZATION pinmarket_verifier;
REVOKE ALL ON SCHEMA proof_private FROM PUBLIC;

CREATE TABLE proof_private.signing_keys (
    key_id text PRIMARY KEY,
    key_material bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE proof_private.signing_keys OWNER TO pinmarket_verifier;

CREATE TABLE proof_private.consumed_commands (
    command_id uuid PRIMARY KEY,
    key_id text NOT NULL,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE proof_private.consumed_commands OWNER TO pinmarket_verifier;

INSERT INTO proof_private.signing_keys(key_id, key_material)
VALUES ('proof-v1', decode(:'verifier_key_hex', 'hex'));

GRANT USAGE ON SCHEMA public TO pinmarket_verifier;
GRANT SELECT ON public.accounts_user, public.catalog_catalogscope,
    public.catalog_catalogroleassignment TO pinmarket_verifier;
GRANT INSERT, UPDATE ON public.catalog_catalogroleassignment TO pinmarket_verifier;
GRANT SELECT, INSERT ON public.catalog_catalogauditevent,
    public.catalog_catalogoutboxevent TO pinmarket_verifier;
GRANT USAGE, SELECT ON SEQUENCE public.catalog_catalogroleassignment_id_seq,
    public.catalog_catalogauditevent_id_seq,
    public.catalog_catalogoutboxevent_id_seq TO pinmarket_verifier;

GRANT USAGE ON SCHEMA public TO pinmarket_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO pinmarket_runtime;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
    ON public.catalog_catalogroleassignment,
       public.catalog_catalogauditevent,
       public.catalog_catalogoutboxevent
    FROM pinmarket_runtime;
GRANT SELECT ON public.catalog_catalogroleassignment,
    public.catalog_catalogauditevent,
    public.catalog_catalogoutboxevent TO pinmarket_runtime;

CREATE OR REPLACE FUNCTION public.pinmarket_apply_signed_catalog_write(
    p_key_id text,
    p_payload text,
    p_signature bytea
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, proof_private
AS $function$
DECLARE
    v_key bytea;
    v_doc jsonb;
    v_operation text;
    v_command_id uuid;
    v_expires_at timestamptz;
    v_actor_id bigint;
    v_target_user_id bigint;
    v_scope_id bigint;
    v_assignment_id bigint;
    v_audit_id bigint;
    v_outbox_id bigint;
    v_event_id uuid;
    v_correlation_id uuid;
    v_role text;
    v_reason text;
    v_action text;
    v_event_type text;
    v_entity_type text;
    v_entity_id bigint;
    v_revision_type text;
    v_revision_id bigint;
    v_before_state jsonb;
    v_after_state jsonb;
    v_data jsonb;
    v_active boolean;
    v_scope_type text;
    v_rows integer;
BEGIN
    IF session_user <> 'pinmarket_runtime' THEN
        RAISE EXCEPTION 'signed catalog writer is available only to the Runtime login'
            USING ERRCODE = '42501';
    END IF;
    IF p_key_id IS DISTINCT FROM 'proof-v1'
       OR p_payload IS NULL
       OR octet_length(p_payload) > 16384
       OR p_signature IS NULL THEN
        RAISE EXCEPTION 'invalid signed envelope'
            USING ERRCODE = '42501';
    END IF;

    SELECT key_material INTO v_key
    FROM proof_private.signing_keys
    WHERE key_id = p_key_id;
    IF v_key IS NULL OR public.hmac(convert_to(p_payload, 'UTF8'), v_key, 'sha256')
       IS DISTINCT FROM p_signature THEN
        RAISE EXCEPTION 'invalid signed envelope'
            USING ERRCODE = '42501';
    END IF;

    BEGIN
        v_doc := p_payload::jsonb;
        v_operation := v_doc->>'operation';
        v_command_id := (v_doc->>'command_id')::uuid;
        v_expires_at := (v_doc->>'expires_at')::timestamptz;
        v_actor_id := (v_doc->>'actor_id')::bigint;
        v_event_id := (v_doc->>'event_id')::uuid;
        v_correlation_id := (v_doc->>'correlation_id')::uuid;
        v_reason := COALESCE(v_doc->>'reason', '');
    EXCEPTION WHEN OTHERS THEN
        RAISE EXCEPTION 'malformed signed envelope'
            USING ERRCODE = '22023';
    END;

    IF jsonb_typeof(v_doc) IS DISTINCT FROM 'object'
       OR v_doc->>'schema_version' IS DISTINCT FROM '1'
       OR v_command_id IS NULL
       OR v_event_id IS NULL
       OR v_correlation_id IS NULL
       OR v_actor_id IS NULL
       OR length(v_reason) > 500
       OR v_expires_at IS NULL
       OR v_expires_at <= clock_timestamp()
       OR v_expires_at > clock_timestamp() + interval '5 minutes' THEN
        RAISE EXCEPTION 'invalid or expired signed envelope'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO proof_private.consumed_commands(command_id, key_id, expires_at)
    VALUES (v_command_id, p_key_id, v_expires_at)
    ON CONFLICT (command_id) DO NOTHING;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 1 THEN
        RAISE EXCEPTION 'signed command replay detected'
            USING ERRCODE = '23505';
    END IF;

    SELECT is_active INTO v_active
    FROM public.accounts_user
    WHERE id = v_actor_id;
    IF v_active IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'actor is missing or inactive'
            USING ERRCODE = '42501';
    END IF;

    IF v_operation = 'DOMAIN_EVENT' THEN
        v_action := v_doc->>'action';
        v_event_type := v_doc->>'event_type';
        v_entity_type := v_doc->>'entity_type';
        v_entity_id := (v_doc->>'entity_id')::bigint;
        v_revision_type := COALESCE(v_doc->>'revision_type', '');
        v_revision_id := NULLIF(v_doc->>'revision_id', '')::bigint;
        v_before_state := v_doc->'before_state';
        v_after_state := v_doc->'after_state';
        v_data := COALESCE(v_doc->'data', '{}'::jsonb);

        IF v_action IS NULL OR length(v_action) < 1 OR length(v_action) > 64
           OR v_event_type IS NULL OR v_event_type NOT LIKE 'catalog.%'
           OR length(v_event_type) > 96
           OR v_entity_type IS NULL OR v_entity_type NOT LIKE 'catalog.%'
           OR length(v_entity_type) > 48
           OR v_entity_id IS NULL OR v_entity_id <= 0
           OR jsonb_typeof(v_data) IS DISTINCT FROM 'object' THEN
            RAISE EXCEPTION 'invalid domain event envelope'
                USING ERRCODE = '22023';
        END IF;

    ELSIF v_operation IN ('GRANT_ROLE', 'REVOKE_ROLE') THEN
        v_target_user_id := (v_doc->>'target_user_id')::bigint;
        v_scope_id := (v_doc->>'scope_id')::bigint;
        v_role := v_doc->>'role';
        IF v_target_user_id IS NULL OR v_scope_id IS NULL
           OR v_role NOT IN ('CATALOG_ADMIN', 'CATALOG_EDITOR',
                             'CATALOG_REVIEWER', 'CATALOG_VIEWER')
           OR length(v_reason) < 1 THEN
            RAISE EXCEPTION 'invalid governance command'
                USING ERRCODE = '22023';
        END IF;

        SELECT is_active INTO v_active
        FROM public.accounts_user
        WHERE id = v_target_user_id;
        IF v_active IS DISTINCT FROM TRUE THEN
            RAISE EXCEPTION 'target user is missing or inactive'
                USING ERRCODE = '42501';
        END IF;

        SELECT scope_type INTO v_scope_type
        FROM public.catalog_catalogscope
        WHERE id = v_scope_id;
        IF v_scope_type IS NULL THEN
            RAISE EXCEPTION 'scope does not exist'
                USING ERRCODE = '22023';
        END IF;

        v_entity_type := 'catalog.catalogscope';
        v_entity_id := v_scope_id;
        v_revision_type := '';
        v_revision_id := NULL;

        IF v_operation = 'GRANT_ROLE' THEN
            v_action := 'CATALOG_ROLE_GRANTED';
            v_event_type := 'catalog.governance.role_granted.v1';
            v_before_state := NULL;
            v_after_state := jsonb_build_object(
                'user_id', v_target_user_id, 'role', v_role,
                'scope_id', v_scope_id, 'is_active', true
            );
            PERFORM set_config('pinmarket.catalog_assignment_write', 'on', true);
            INSERT INTO public.catalog_catalogroleassignment(
                user_id, role, scope_id, is_active, created_at, created_by_id,
                revoked_at, revoked_by_id
            ) VALUES (
                v_target_user_id, v_role, v_scope_id, TRUE, clock_timestamp(),
                v_actor_id, NULL, NULL
            ) RETURNING id INTO v_assignment_id;
        ELSE
            v_action := 'CATALOG_ROLE_REVOKED';
            v_event_type := 'catalog.governance.role_revoked.v1';
            v_assignment_id := (v_doc->>'assignment_id')::bigint;
            SELECT user_id, role, scope_id, is_active
            INTO v_target_user_id, v_role, v_scope_id, v_active
            FROM public.catalog_catalogroleassignment
            WHERE id = v_assignment_id
            FOR UPDATE;
            IF NOT FOUND OR v_active IS DISTINCT FROM TRUE
               OR v_target_user_id IS DISTINCT FROM (v_doc->>'target_user_id')::bigint
               OR v_role IS DISTINCT FROM v_doc->>'role'
               OR v_scope_id IS DISTINCT FROM (v_doc->>'scope_id')::bigint THEN
                RAISE EXCEPTION 'assignment does not match signed revocation command'
                    USING ERRCODE = '42501';
            END IF;
            IF v_role = 'CATALOG_ADMIN' AND v_scope_type = 'GLOBAL'
               AND (SELECT count(*) FROM public.catalog_catalogroleassignment
                    WHERE role = 'CATALOG_ADMIN' AND scope_id = v_scope_id
                      AND is_active = TRUE) <= 1 THEN
                RAISE EXCEPTION 'cannot revoke the last global Catalog administrator'
                    USING ERRCODE = '23514';
            END IF;
            v_before_state := jsonb_build_object(
                'assignment_id', v_assignment_id, 'user_id', v_target_user_id,
                'role', v_role, 'scope_id', v_scope_id, 'is_active', true
            );
            v_after_state := jsonb_build_object(
                'assignment_id', v_assignment_id, 'user_id', v_target_user_id,
                'role', v_role, 'scope_id', v_scope_id, 'is_active', false
            );
            PERFORM set_config('pinmarket.catalog_assignment_write', 'on', true);
            UPDATE public.catalog_catalogroleassignment
            SET is_active = FALSE, revoked_at = clock_timestamp(),
                revoked_by_id = v_actor_id
            WHERE id = v_assignment_id;
        END IF;
        v_data := jsonb_build_object(
            'assignment_id', v_assignment_id, 'user_id', v_target_user_id,
            'role', v_role, 'scope_id', v_scope_id
        );
    ELSE
        RAISE EXCEPTION 'unsupported signed catalog operation'
            USING ERRCODE = '42501';
    END IF;

    INSERT INTO public.catalog_catalogauditevent(
        event_id, actor_id, action, entity_type, entity_id, revision_type,
        revision_id, before_state, after_state, reason, correlation_id, occurred_at
    ) VALUES (
        v_event_id, v_actor_id, v_action, v_entity_type, v_entity_id,
        COALESCE(v_revision_type, ''), v_revision_id, v_before_state,
        v_after_state, v_reason, v_correlation_id, clock_timestamp()
    ) RETURNING id INTO v_audit_id;

    INSERT INTO public.catalog_catalogoutboxevent(
        event_id, event_type, aggregate_type, aggregate_id, schema_version,
        payload, status, attempt_count, next_attempt_at, delivered_at,
        last_error, created_at
    ) VALUES (
        v_event_id, v_event_type, v_entity_type, v_entity_id, 1,
        jsonb_build_object(
            'event_id', v_event_id::text,
            'event_type', v_event_type,
            'schema_version', 1,
            'audit_event_id', v_audit_id,
            'action', v_action,
            'entity_type', v_entity_type,
            'entity_id', v_entity_id,
            'revision_type', COALESCE(v_revision_type, ''),
            'revision_id', v_revision_id,
            'correlation_id', v_correlation_id::text,
            'data', COALESCE(v_data, '{}'::jsonb)
        ),
        'PENDING', 0, clock_timestamp(), NULL, '', clock_timestamp()
    ) RETURNING id INTO v_outbox_id;

    RETURN jsonb_build_object(
        'operation', v_operation,
        'assignment_id', v_assignment_id,
        'audit_id', v_audit_id,
        'outbox_id', v_outbox_id,
        'event_id', v_event_id
    );
END;
$function$;

GRANT CREATE ON SCHEMA public TO pinmarket_verifier;
ALTER FUNCTION public.pinmarket_apply_signed_catalog_write(text, text, bytea)
    OWNER TO pinmarket_verifier;
REVOKE CREATE ON SCHEMA public FROM pinmarket_verifier;

REVOKE ALL ON FUNCTION public.pinmarket_apply_signed_catalog_write(text, text, bytea)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.pinmarket_apply_signed_catalog_write(text, text, bytea)
    TO pinmarket_runtime;
