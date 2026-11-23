#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
cd "$REPO_ROOT"

PYTHON_BIN="${PYTHON_BIN:-python}"
for command in docker "$PYTHON_BIN"; do
    command -v "$command" >/dev/null 2>&1 || {
        echo "ERROR: required command not found: $command" >&2
        exit 2
    }
done

"$PYTHON_BIN" -c 'import django, psycopg' >/dev/null 2>&1 || {
    echo "ERROR: activate the PinMarket virtualenv first (Django and psycopg are required)." >&2
    exit 2
}

DOCKER=(docker)
if ! "${DOCKER[@]}" info >/dev/null 2>&1; then
    if command -v sudo >/dev/null 2>&1; then
        DOCKER=(sudo docker)
    fi
    "${DOCKER[@]}" info >/dev/null 2>&1 || {
        echo "ERROR: Docker daemon is unavailable or permission was denied. No resources were created." >&2
        exit 2
    }
fi

read -r HOST_PORT ADMIN_PASSWORD MIGRATOR_PASSWORD RUNTIME_PASSWORD SIGNING_KEY DJANGO_KEY < <(
    "$PYTHON_BIN" - <<'PY'
import secrets
import socket
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
print(
    port,
    secrets.token_urlsafe(32),
    secrets.token_urlsafe(32),
    secrets.token_urlsafe(32),
    secrets.token_hex(32),
    secrets.token_urlsafe(48),
)
PY
)

CONTAINER_NAME="pinmarket-pg-proof-$(date +%s)-$$"
CONTAINER_ID=""
WORK_DIR="$(mktemp -d)"
STATE_FILE="$WORK_DIR/fixtures.json"

cleanup() {
    if [[ -n "$CONTAINER_ID" ]]; then
        local proof_label
        proof_label="$("${DOCKER[@]}" inspect --format '{{ index .Config.Labels "com.pinmarket.disposable-proof" }}' "$CONTAINER_ID" 2>/dev/null || true)"
        if [[ "$proof_label" == "true" ]]; then
            "${DOCKER[@]}" rm -f "$CONTAINER_ID" >/dev/null 2>&1 || true
            echo "Cleanup: removed only disposable proof container $CONTAINER_NAME."
        else
            echo "WARNING: cleanup refused because the container proof label did not match." >&2
        fi
    fi
    rm -rf -- "$WORK_DIR"
}
trap cleanup EXIT

echo "P0: starting isolated PostgreSQL 18 + PostGIS 3.6 container (loopback-only, tmpfs, no persistent volume)..."
CONTAINER_ID="$("${DOCKER[@]}" run --detach \
    --name "$CONTAINER_NAME" \
    --label com.pinmarket.disposable-proof=true \
    --tmpfs /var/lib/postgresql:rw,nosuid,size=1g \
    --shm-size=256m \
    -e "POSTGRES_PASSWORD=$ADMIN_PASSWORD" \
    -e "PGDATA=/var/lib/postgresql/data" \
    -p "127.0.0.1:$HOST_PORT:5432" \
    postgis/postgis:18-3.6)"

READY=0
for _ in $(seq 1 60); do
    if "${DOCKER[@]}" exec "$CONTAINER_ID" pg_isready -h 127.0.0.1 -U postgres -d postgres >/dev/null 2>&1; then
        READY=1
        break
    fi
    sleep 1
done
if [[ "$READY" != "1" ]]; then
    echo "ERROR: disposable PostgreSQL did not become ready; container logs follow." >&2
    "${DOCKER[@]}" logs "$CONTAINER_ID" >&2 || true
    exit 3
fi
echo "PASS: PostgreSQL is reachable only at 127.0.0.1:$HOST_PORT."

echo "P1: provisioning isolated principals and an empty database..."
"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d postgres \
    -v migrator_password="$MIGRATOR_PASSWORD" \
    -v runtime_password="$RUNTIME_PASSWORD" <<'SQL'
CREATE ROLE pinmarket_owner
    NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE pinmarket_migrator
    LOGIN PASSWORD :'migrator_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT pinmarket_owner TO pinmarket_migrator
    WITH ADMIN FALSE, INHERIT FALSE, SET TRUE;
CREATE ROLE pinmarket_runtime
    LOGIN PASSWORD :'runtime_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE pinmarket_verifier
    NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE pinmarket_proof OWNER pinmarket_owner;
GRANT CONNECT ON DATABASE pinmarket_proof
    TO pinmarket_migrator, pinmarket_runtime;
SQL

echo "P1.5: enabling PostGIS as the administrative principal (extension creation needs a superuser, so it is never done by the migrator/owner; DM-081)..."
"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof \
    -c "CREATE EXTENSION IF NOT EXISTS postgis;"
PV="$("${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof -tAc "SELECT postgis_lib_version()")"
SV="$("${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof -tAc "SHOW server_version")"
echo "P1.5: PostgreSQL $SV / PostGIS $PV (target series 3.6.x, DM-091)"
case "$PV" in 3.6.*) ;; *) echo "FAIL: PostGIS $PV is not in the 3.6.x target series" >&2; exit 1 ;; esac

echo "P2: applying real Django migrations through migrator -> owner role..."
DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
DB_USER=pinmarket_migrator DB_PASSWORD="$MIGRATOR_PASSWORD" \
DJANGO_SECRET_KEY="$DJANGO_KEY" DJANGO_DEBUG=0 DJANGO_ALLOWED_HOSTS=localhost \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/migrate.py

echo "Creating synthetic fixtures in the disposable database..."
DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
DB_USER=pinmarket_migrator DB_PASSWORD="$MIGRATOR_PASSWORD" \
DJANGO_SECRET_KEY="$DJANGO_KEY" DJANGO_DEBUG=0 DJANGO_ALLOWED_HOSTS=localhost \
PROOF_STATE_FILE="$STATE_FILE" \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/prepare_fixtures.py

echo "P3: installing disposable verifier routine and least-privilege grants..."
"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof \
    -v verifier_key_hex="$SIGNING_KEY" \
    < devtools/postgres_privilege_proof/provision_verifier.sql

echo "P3.5: executing read-only actual-schema inventory under each disposable principal..."
"${DOCKER[@]}" exec -i -e "PGPASSWORD=$RUNTIME_PASSWORD" "$CONTAINER_ID" \
    psql -X -h 127.0.0.1 -v ON_ERROR_STOP=1 -U pinmarket_runtime -d pinmarket_proof \
    < devtools/postgres_privilege_proof/inspect_actual_schema.sql

"${DOCKER[@]}" exec -i -e "PGPASSWORD=$MIGRATOR_PASSWORD" "$CONTAINER_ID" \
    psql -X -h 127.0.0.1 -v ON_ERROR_STOP=1 -U pinmarket_migrator -d pinmarket_proof \
    < devtools/postgres_privilege_proof/inspect_actual_schema.sql

{
    printf 'SET ROLE pinmarket_owner;\n'
    cat devtools/postgres_privilege_proof/inspect_actual_schema.sql
} | "${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" \
    psql -X -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof

{
    printf 'SET ROLE pinmarket_verifier;\n'
    cat devtools/postgres_privilege_proof/inspect_actual_schema.sql
} | "${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" \
    psql -X -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof

echo "P4: verifying Django ORM denials under the Runtime identity..."
DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
DB_USER=pinmarket_runtime DB_PASSWORD="$RUNTIME_PASSWORD" \
DJANGO_SECRET_KEY="$DJANGO_KEY" DJANGO_DEBUG=0 DJANGO_ALLOWED_HOSTS=localhost \
PROOF_ACTOR_ID="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1]))["actor_id"])' "$STATE_FILE")" \
PROOF_TARGET_USER_ID="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1]))["target_user_id"])' "$STATE_FILE")" \
PROOF_SCOPE_ID="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1]))["scope_id"])' "$STATE_FILE")" \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/verify_orm.py

echo "P5/P6: running raw SQL, signed-command, replay, and atomicity checks..."
DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
PROOF_RUNTIME_PASSWORD="$RUNTIME_PASSWORD" \
PROOF_MIGRATOR_PASSWORD="$MIGRATOR_PASSWORD" \
PROOF_SIGNING_KEY_HEX="$SIGNING_KEY" \
PROOF_STATE_FILE="$STATE_FILE" \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/verify.py

echo "P7: exercising row-lock privilege alternatives in the disposable database..."
"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" \
    psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof <<'SQL'
GRANT UPDATE (is_active) ON public.catalog_catalogroleassignment TO pinmarket_runtime;
SET ROLE pinmarket_owner;
CREATE OR REPLACE FUNCTION public.pinmarket_lock_catalog_role_assignment(p_id bigint)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $function$
BEGIN
    PERFORM 1
      FROM public.catalog_catalogroleassignment
     WHERE id = p_id
     FOR UPDATE;
END;
$function$;
REVOKE ALL ON FUNCTION public.pinmarket_lock_catalog_role_assignment(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.pinmarket_lock_catalog_role_assignment(bigint)
    TO pinmarket_runtime;
RESET ROLE;
SQL

DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
PROOF_RUNTIME_PASSWORD="$RUNTIME_PASSWORD" \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/verify_lock_boundary.py

"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof <<'SQL'
REVOKE UPDATE (is_active) ON public.catalog_catalogroleassignment FROM pinmarket_runtime;
DROP FUNCTION public.pinmarket_lock_catalog_role_assignment(bigint);
SQL

echo "P8: verifying the real migration trigger baseline before the isolated SECURITY DEFINER experiment..."
"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" \
    psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof <<'SQL'
DO $check$
DECLARE
    v_security_definer boolean;
    v_owner text;
    v_trigger_count integer;
BEGIN
    SELECT p.prosecdef, pg_get_userbyid(p.proowner)
      INTO v_security_definer, v_owner
      FROM pg_proc p
      JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public'
       AND p.proname = 'catalog_product_category_initial_assignment_fn'
       AND p.pronargs = 0;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'real migration initial-assignment trigger function is missing';
    END IF;
    IF v_security_definer IS DISTINCT FROM FALSE THEN
        RAISE EXCEPTION 'expected real migration trigger to be SECURITY INVOKER; got prosecdef=%', v_security_definer;
    END IF;
    SELECT count(*)
      INTO v_trigger_count
      FROM pg_trigger t
      JOIN pg_class c ON c.oid = t.tgrelid
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_proc p ON p.oid = t.tgfoid
     WHERE n.nspname = 'public'
       AND c.relname = 'catalog_product'
       AND t.tgname = 'catalog_product_category_initial_assignment'
       AND NOT t.tgisinternal
       AND p.proname = 'catalog_product_category_initial_assignment_fn';
    IF v_trigger_count <> 1 THEN
        RAISE EXCEPTION 'expected exactly one real migration Product initial-assignment trigger; got %', v_trigger_count;
    END IF;
    RAISE NOTICE 'REAL MIGRATION BASELINE: trigger is SECURITY INVOKER; owner=%', v_owner;
END
$check$;
SQL

echo "P8: proving Product INSERT and its SECURITY DEFINER history trigger with explicit disposable-only Product/sequence grants..."
"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" \
    psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof <<'SQL'
-- This narrow grant exists only in this newly-created disposable database.
-- It isolates the trigger dependency; it is NOT a proposed production Runtime grant.
GRANT INSERT ON public.catalog_product TO pinmarket_runtime;
GRANT USAGE, SELECT ON SEQUENCE public.catalog_product_id_seq TO pinmarket_runtime;
SQL

echo "P8.0: proving the real 0038 SECURITY INVOKER trigger fails closed at the history INSERT..."
DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
PROOF_RUNTIME_PASSWORD="$RUNTIME_PASSWORD" \
PROOF_STATE_FILE="$STATE_FILE" \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/verify_real_product_trigger_invoker.py

"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" \
    psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof <<'SQL'
CREATE ROLE pinmarket_initial_history_writer
    NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO pinmarket_initial_history_writer;
GRANT CREATE ON SCHEMA public TO pinmarket_initial_history_writer;
GRANT SELECT ON public.catalog_product TO pinmarket_initial_history_writer;
GRANT INSERT ON public.catalog_productcategoryassignment TO pinmarket_initial_history_writer;
GRANT USAGE, SELECT ON SEQUENCE public.catalog_productcategoryassignment_id_seq
    TO pinmarket_initial_history_writer;
SET ROLE pinmarket_owner;
CREATE OR REPLACE FUNCTION public.catalog_product_category_initial_assignment_fn()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $function$
BEGIN
    INSERT INTO public.catalog_productcategoryassignment
        (event_id, assignment_type, created_at, assigned_by_id, product_id, category_id, previous_category_id)
    VALUES
        (gen_random_uuid(), 'INITIAL', clock_timestamp(), NEW.created_by_id, NEW.id, NEW.category_id, NULL);
    RETURN NEW;
END;
$function$;
RESET ROLE;
ALTER FUNCTION public.catalog_product_category_initial_assignment_fn()
    OWNER TO pinmarket_initial_history_writer;
REVOKE CREATE ON SCHEMA public FROM pinmarket_initial_history_writer;
REVOKE ALL ON FUNCTION public.catalog_product_category_initial_assignment_fn() FROM PUBLIC;
DO $check$
DECLARE
    v_security_definer boolean;
    v_owner text;
    v_config text[];
BEGIN
    SELECT p.prosecdef, pg_get_userbyid(p.proowner), p.proconfig
      INTO v_security_definer, v_owner, v_config
      FROM pg_proc p
      JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public'
       AND p.proname = 'catalog_product_category_initial_assignment_fn'
       AND p.pronargs = 0;
    IF v_security_definer IS DISTINCT FROM TRUE
       OR v_owner <> 'pinmarket_initial_history_writer'
       OR NOT ('search_path=pg_catalog, public, pg_temp' = ANY(COALESCE(v_config, ARRAY[]::text[])))
       OR NOT has_table_privilege('pinmarket_initial_history_writer', 'public.catalog_product', 'SELECT')
       OR NOT has_table_privilege('pinmarket_initial_history_writer', 'public.catalog_productcategoryassignment', 'INSERT')
       OR has_table_privilege('pinmarket_initial_history_writer', 'public.catalog_product', 'INSERT')
       OR has_table_privilege('pinmarket_initial_history_writer', 'public.catalog_productcategoryassignment', 'UPDATE')
       OR NOT has_sequence_privilege('pinmarket_initial_history_writer', 'public.catalog_productcategoryassignment_id_seq', 'USAGE') THEN
        RAISE EXCEPTION 'disposable least-privilege trigger owner verification failed: prosecdef=%, owner=%, config=%',
            v_security_definer, v_owner, v_config;
    END IF;
    RAISE NOTICE 'DISPOSABLE EXPERIMENT: SECURITY DEFINER function has a dedicated NOLOGIN owner with only Product SELECT and initial-history INSERT rights';
END
$check$;
SQL

DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
PROOF_RUNTIME_PASSWORD="$RUNTIME_PASSWORD" \
PROOF_STATE_FILE="$STATE_FILE" \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/verify_product_trigger_boundary.py

"${DOCKER[@]}" exec -i -e "PGPASSWORD=$ADMIN_PASSWORD" "$CONTAINER_ID" \
    psql -h 127.0.0.1 -v ON_ERROR_STOP=1 -U postgres -d pinmarket_proof <<'SQL'
SET ROLE pinmarket_owner;
DROP TRIGGER IF EXISTS catalog_product_category_initial_assignment ON public.catalog_product;
RESET ROLE;
DROP FUNCTION IF EXISTS public.catalog_product_category_initial_assignment_fn();
REVOKE INSERT ON public.catalog_product FROM pinmarket_runtime;
REVOKE USAGE, SELECT ON SEQUENCE public.catalog_product_id_seq FROM pinmarket_runtime;
SQL

echo "P8.1: proving Runtime cannot create Products directly after the isolated trigger experiment..."
DB_HOST=127.0.0.1 DB_PORT="$HOST_PORT" DB_NAME=pinmarket_proof \
PROOF_RUNTIME_PASSWORD="$RUNTIME_PASSWORD" \
PROOF_STATE_FILE="$STATE_FILE" \
    "$PYTHON_BIN" devtools/postgres_privilege_proof/verify_product_insert_denied.py

echo "RESULT: disposable PostgreSQL privilege proof passed."
