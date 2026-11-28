-- F1 Stage 6 / B2 + B11: read-only server preflight.  Run it against the REAL Staging server (as any role that can SHOW settings) BEFORE the
-- checklist step 4; archive the output.  It changes nothing.  Exit code 3 (via ON_ERROR_STOP) on any failed requirement.
--   psql -X -v ON_ERROR_STOP=1 -d <db> -f server_preflight.sql           [-v min_version_num=160000] [-v require_postgis=0]
\set QUIET on
\if :{?min_version_num}
\else
\set min_version_num 160000
\endif
BEGIN;
SET TRANSACTION READ ONLY;
\pset pager off
\if :{?require_postgis}
\else
\set require_postgis 1
\endif
\echo '== server'
SELECT version() AS version, current_setting('server_version_num')::int AS server_version_num, current_setting('server_version') AS server_version,
       pg_postmaster_start_time() AS started_at, clock_timestamp() AS db_clock_utc_now;
\echo '== settings that decide whether Installer v4 can run'
SELECT name, setting, source FROM pg_settings
 WHERE name IN ('shared_preload_libraries', 'pgsodium.enable_event_trigger', 'default_transaction_isolation', 'TimeZone') ORDER BY name;
\echo '== extensions (installed / available)'
SELECT e.name, e.default_version, e.installed_version FROM pg_available_extensions e WHERE e.name IN ('pgsodium', 'postgis') ORDER BY 1;
\echo '== ASSERTIONS'
SELECT set_config('pm.min_version_num', :'min_version_num', true), set_config('pm.require_postgis', :'require_postgis', true) \gset
DO $pf$
DECLARE v text[] := '{}'; ver int := current_setting('server_version_num')::int;
        minv int := current_setting('pm.min_version_num')::int;
BEGIN
  IF ver < minv THEN v := array_append(v, format('PostgreSQL %s is older than required %s', current_setting('server_version'), minv)); END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pgsodium') THEN v := array_append(v, 'extension pgsodium is not available on this server'); END IF;
  IF current_setting('pm.require_postgis') = '1' AND NOT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'postgis') THEN v := array_append(v, 'extension postgis is not available on this server'); END IF;
  IF current_setting('shared_preload_libraries', true) !~ '(^|[ ,"])pgsodium([ ,"]|$)' THEN v := array_append(v, 'pgsodium is not in shared_preload_libraries (a server restart is needed to load it)'); END IF;
  IF coalesce(current_setting('pgsodium.enable_event_trigger', true), '<unset>') <> 'off' THEN
    v := array_append(v, format('pgsodium.enable_event_trigger must be off (found %s)', coalesce(current_setting('pgsodium.enable_event_trigger', true), '<unset>')));
  END IF;
  IF cardinality(v) > 0 THEN RAISE EXCEPTION E'SERVER PREFLIGHT FAILED (% problem(s)):\n  - %', cardinality(v), array_to_string(v, E'\n  - '); END IF;
  RAISE NOTICE 'SERVER PREFLIGHT PASSED (PostgreSQL %)', current_setting('server_version');
END
$pf$;
ROLLBACK;
