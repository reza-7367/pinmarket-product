"""Provisioning tests for the F1 catalog_security Installer.

Run (destructive; needs a disposable PostgreSQL >= 16 superuser connection via libpq env vars):
    PINMARKET_INSTALLER_TEST_DESTRUCTIVE=1 python -m unittest ops.catalog_security_installer.tests.test_installer -v
Without that variable only the static tests run; DB tests are SKIPPED (never silently passed).
"""
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from ops.catalog_security_installer import build_manifest, installer
from ops.catalog_security_installer.migration_bodies import body_sha256
from ops.catalog_security_installer.tests import harness as h

PKG = Path(installer.__file__).resolve().parent
REPO = PKG.parents[1]
FN = "public.catalog_product_category_initial_assignment_fn()"
needs_db = unittest.skipUnless(h.enabled(), "PINMARKET_INSTALLER_TEST_DESTRUCTIVE=1 not set: DB tests skipped")
real_only = unittest.skipUnless(
    __import__("os").environ.get("PINMARKET_INSTALLER_FIXTURE", "synthetic") == "real",
    "requires the Django-migrated real schema fixture (CI job: real-migrated-database)")
synthetic_only = unittest.skipUnless(
    __import__("os").environ.get("PINMARKET_INSTALLER_FIXTURE", "synthetic") == "synthetic",
    "functional Product insert test uses the synthetic schema")


class StaticTests(unittest.TestCase):
    def test_manifest_is_up_to_date(self):
        committed = (PKG / "manifest.json").read_text(encoding="utf-8")
        self.assertEqual(committed, build_manifest.dump(build_manifest.build()),
                         "manifest.json is stale: run `python -m ops.catalog_security_installer.build_manifest`")

    def test_package_checksums_and_manifest_sha(self):
        manifest, sha, _ = installer.load_package()
        self.assertEqual(len(sha), 64)
        self.assertEqual(manifest["installer_version"], 5)

    def test_manifest_function_hashes_match_migration_source(self):
        manifest = json.loads((PKG / "manifest.json").read_text())
        checked = 0
        for f in manifest["functions"]:
            if f["schema"] == "public":
                self.assertEqual(f["body_sha256"], body_sha256(f["name"]), f["name"])
                checked += 1
        self.assertEqual(checked, 7)

    def test_verify_sql_is_read_only(self):
        text = (PKG / "sql" / "900_verify.sql").read_text()
        text = re.sub(r"--[^\n]*", "", text)
        text = re.sub(r"'(?:[^']|'')*'", "''", text)
        for word in ("insert", "update", "delete", "truncate", "create", "alter", "drop", "grant", "revoke", "execute", "copy"):
            self.assertIsNone(re.search(rf"\b{word}\b", text, re.I), f"900_verify.sql must not contain `{word}`")

    def test_cli_has_no_repair_command(self):
        text = (PKG / "installer.py").read_text()
        self.assertEqual(sorted(re.findall(r'add_parser\("(\w+)"', text)), ["install", "verify"])
        self.assertNotIn("--fix", text)
        self.assertNotIn("repair", re.sub(r'""".*?"""', "", text, flags=re.S).lower().replace("never repairs", ""))

    def test_verify_runs_in_a_read_only_transaction(self):
        text = (PKG / "installer.py").read_text()
        self.assertIn("SET TRANSACTION READ ONLY", text)
        self.assertRegex(text, r'_run_psql\(base, manifest, sha, \["900_verify.sql"\], True')

    def test_no_continue_on_error_in_workflow(self):
        wf = REPO / ".github" / "workflows" / "f1-provisioning-installer.yml"
        if wf.exists():
            self.assertNotIn("continue-on-error", wf.read_text())

    def test_installer_never_enables_product_create(self):
        for sql in (PKG / "sql").glob("*.sql"):
            text = sql.read_text().lower()
            self.assertNotIn("catalog_signed_product_create_enabled", text)
            self.assertNotIn("revoke insert", text, "direct Runtime INSERT must not be removed in this stage")
        self.assertNotIn("pinmarket_runtime", " ".join(
            line for line in (PKG / "sql" / "020_objects.sql").read_text().splitlines() if "GRANT" in line.upper()))


def _snap(db):
    return h.q(h.SNAPSHOT_SQL, db)


class DbCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not h.enabled():
            raise unittest.SkipTest("destructive DB tests disabled")

    def setUp(self):
        # roles are cluster-global: rebuild roles + template for every test so drift never leaks
        h.prepare_template()
        self.db = h.fresh_db()
        self.addCleanup(h.drop_db, self.db)
        self.dsn = h.as_dsn(self.db)

    def install(self, **kw):
        return installer.install("objects", dsn=self.dsn, psql=h.PSQL, **kw)

    def verify(self):
        return installer.verify(dsn=self.dsn, psql=h.PSQL)

    def expect(self, code, text, fn, *a, **kw):
        with self.assertRaises(installer.InstallerError) as cm:
            fn(*a, **kw)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        self.assertIn(text, str(cm.exception))
        return cm.exception

    def sql(self, statement):
        return h.sh(statement, self.db)

    def q(self, statement):
        return h.q(statement, self.db)


@needs_db
class FreshInstallTests(DbCase):
    def test_fresh_install_applies_exact_state_and_verifies(self):
        self.install()
        self.verify()
        row = self.q(f"SELECT prosecdef, pg_get_userbyid(proowner), proconfig::text, proacl::text FROM pg_proc WHERE oid = '{FN}'::regprocedure")
        self.assertEqual(row, 't|pinmarket_initial_history_writer|{"search_path=pg_catalog, public, pg_temp"}|{pinmarket_initial_history_writer=X/pinmarket_initial_history_writer}')
        self.assertEqual(self.q("SELECT count(*), min(installer_version) FROM catalog_security.installer_state"), "1|5")
        self.assertEqual(self.q("SELECT pg_get_userbyid(nspowner), nspacl::text FROM pg_namespace WHERE nspname='catalog_security'"),
                         "pinmarket_key_registry|{pinmarket_key_registry=U/pinmarket_key_registry,pinmarket_verifier=U/pinmarket_key_registry,pinmarket_key_admin=U/pinmarket_key_registry,pinmarket_command_ledger=U/pinmarket_key_registry,pinmarket_runtime=U/pinmarket_key_registry}")
        writer = self.q("""SELECT string_agg(has_table_privilege('pinmarket_initial_history_writer', t, p)::text, ',')
            FROM (VALUES ('public.catalog_product','SELECT'),('public.catalog_product','INSERT'),
                  ('public.catalog_productcategoryassignment','INSERT'),('public.catalog_productcategoryassignment','UPDATE')) v(t,p)""")
        self.assertEqual(writer, "true,false,true,false")

    def test_roles_and_membership_exact(self):
        rows = self.q("SELECT rolname||':'||rolcanlogin::int||rolsuper::int||rolcreatedb::int||rolcreaterole::int||rolreplication::int||rolbypassrls::int FROM pg_roles WHERE rolname LIKE 'pinmarket\\_%' ORDER BY 1")
        self.assertEqual(rows.splitlines(), [
            "pinmarket_command_ledger:000000", "pinmarket_initial_history_writer:000000", "pinmarket_key_admin:000000", "pinmarket_key_registry:000000", "pinmarket_migrator:100000",
            "pinmarket_owner:000000", "pinmarket_runtime:100000", "pinmarket_verifier:000000"])
        members = self.q("SELECT roleid::regrole||'<-'||member::regrole||':'||admin_option::int||inherit_option::int||set_option::int FROM pg_auth_members WHERE roleid::regrole::text LIKE 'pinmarket%' OR member::regrole::text LIKE 'pinmarket%'")
        self.assertEqual(members, "pinmarket_owner<-pinmarket_migrator:001")

    def test_runtime_receives_only_the_single_entry_point_from_install(self):
        census = """SELECT coalesce(string_agg(x, ';' ORDER BY x), '') FROM (
            SELECT 'r:'||c.oid::regclass||a.privilege_type x FROM pg_class c, aclexplode(c.relacl) a WHERE a.grantee='pinmarket_runtime'::regrole
            UNION ALL SELECT 'n:'||nspname||a.privilege_type FROM pg_namespace n, aclexplode(n.nspacl) a WHERE a.grantee='pinmarket_runtime'::regrole
            UNION ALL SELECT 'p:'||p.oid::regprocedure||a.privilege_type FROM pg_proc p, aclexplode(p.proacl) a WHERE a.grantee='pinmarket_runtime'::regrole
            UNION ALL SELECT 'c:'||attrelid::regclass||attname FROM pg_attribute WHERE attacl IS NOT NULL AND attacl::text LIKE '%pinmarket_runtime%') s"""
        self.sql("GRANT SELECT ON catalog_product TO pinmarket_runtime; GRANT INSERT ON catalog_product TO pinmarket_runtime")  # legacy grants (ops domain)
        before = self.q(census)
        self.install()
        # v4: the Runtime gains exactly schema USAGE + EXECUTE on the single entry point -- nothing else, no table, no column
        self.assertEqual(sorted(self.q(census).split(";")),
                         sorted(before.split(";") + ["n:catalog_securityUSAGE", "p:catalog_security.consume_signed_command(bytea,bytea)EXECUTE"]))
        self.assertFalse(self.q("SELECT has_function_privilege('pinmarket_runtime', '%s', 'EXECUTE')" % FN) == "t")
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime','catalog_security','USAGE')"), "t")

    def test_install_does_not_remove_runtime_insert_or_enable_anything(self):
        self.sql("GRANT INSERT ON catalog_product TO pinmarket_runtime")
        self.install()
        self.assertEqual(self.q("SELECT has_table_privilege('pinmarket_runtime','public.catalog_product','INSERT')"), "t")
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=pronamespace WHERE n.nspname='catalog_security'"), "22")

    def test_installer_state_is_append_only(self):
        self.install()
        for stmt in ("UPDATE catalog_security.installer_state SET installer_version = 9",
                     "DELETE FROM catalog_security.installer_state", "TRUNCATE catalog_security.installer_state"):
            proc = h.sh(stmt, self.db, check=False)
            self.assertNotEqual(proc.returncode, 0, stmt)
            self.assertIn("append-only", proc.stderr)

    @synthetic_only
    def test_legacy_runtime_product_insert_works_only_after_install(self):
        self.sql("""INSERT INTO accounts_user DEFAULT VALUES; INSERT INTO catalog_category DEFAULT VALUES;
                    GRANT SELECT ON accounts_user, catalog_category TO pinmarket_runtime;
                    GRANT INSERT ON catalog_product TO pinmarket_runtime""")
        ins = ("SET ROLE pinmarket_runtime; INSERT INTO catalog_product (created_at, created_by_id, category_id, lifecycle_status) "
               "VALUES (now(), 1, 1, 'ACTIVE')")
        before = h.sh(ins, self.db, check=False)           # 0038 INVOKER trigger: Runtime lacks history INSERT
        self.assertNotEqual(before.returncode, 0)
        self.assertIn("permission denied", before.stderr)
        self.install()
        after = h.sh(ins, self.db, check=False)
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertEqual(self.q("SELECT count(*), min(assignment_type) FROM catalog_productcategoryassignment"), "1|INITIAL")
        direct = h.sh("SET ROLE pinmarket_runtime; INSERT INTO catalog_productcategoryassignment (assignment_type,event_id,created_at,product_id,category_id) VALUES ('INITIAL', gen_random_uuid(), now(), 1, 1)", self.db, check=False)
        self.assertNotEqual(direct.returncode, 0)             # direct history INSERT stays denied
        call = h.sh(f"SET ROLE pinmarket_runtime; SELECT {FN}", self.db, check=False)
        self.assertNotEqual(call.returncode, 0)               # no EXECUTE for Runtime / PUBLIC


@needs_db
@real_only
class RealSchemaLegacyProductTests(DbCase):
    """Legacy ORM Product creation against the REAL Django-migrated tables (real FKs, NOT NULLs, triggers),
    connecting as the real pinmarket_runtime login. The synthetic fixture is deliberately NOT used here.

    Privilege assumption of the fixture (design P8 / current production boundary): Runtime has ordinary DML on the
    application tables but NO write access to the Product-category history table; the history row is written only by
    the 0038 trigger function. Before the Installer that trigger runs as the INVOKER (Runtime) and fails; after it,
    it runs as pinmarket_initial_history_writer."""

    PROBE = str(Path(__file__).resolve().parent / "real_product_probe.py")

    def probe(self, mode, user="postgres", password=None, **extra):
        import subprocess
        import sys
        env = dict(os.environ)
        env.update({"DB_NAME": self.db, "DB_USER": user, "DB_PASSWORD": password if password is not None else os.environ.get("PGPASSWORD", ""),
                    "DB_HOST": os.environ.get("PGHOST", "localhost"), "DB_PORT": os.environ.get("PGPORT", "5432"),
                    "CATALOG_SIGNED_PRODUCT_CREATE_ENABLED": "0"})
        env.update({k: str(v) for k, v in extra.items()})
        proc = subprocess.run([sys.executable, self.PROBE, mode], capture_output=True, text=True, env=env, cwd=str(REPO))
        self.assertEqual(proc.returncode, 0, f"probe {mode} crashed: {proc.stderr[-1500:]}")
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_legacy_product_creation_before_and_after_installation(self):
        h.sh("ALTER ROLE pinmarket_runtime PASSWORD 'pm-runtime-test-only'")
        self.addCleanup(h.sh, "ALTER ROLE pinmarket_runtime PASSWORD NULL")
        seeded = self.probe("seed")
        self.assertTrue(seeded["ok"], seeded)
        user_id, category_id = seeded["user_id"], seeded["category_id"]
        # Runtime: ordinary DML on application tables, read-only on the history table.
        self.sql("""GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO pinmarket_runtime;
                    REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.catalog_productcategoryassignment FROM pinmarket_runtime;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO pinmarket_runtime""")
        rt = dict(user="pinmarket_runtime", password="pm-runtime-test-only", PROBE_USER_ID=user_id, PROBE_CATEGORY_ID=category_id)

        before = self.probe("create", **rt)
        self.assertEqual(before["session_user"], "pinmarket_runtime")
        self.assertFalse(before["ok"], before)
        self.assertEqual(before["sqlstate"], "42501", before)
        self.assertIn("catalog_productcategoryassignment", before["message"])
        self.assertEqual(self.q("SELECT count(*) FROM catalog_product"), "0")               # rolled back atomically
        self.assertEqual(self.q("SELECT count(*) FROM catalog_productcategoryassignment"), "0")

        self.install()
        self.verify()
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.installer_state"), "1")

        after = self.probe("create", **rt)
        self.assertEqual(after["session_user"], "pinmarket_runtime")
        self.assertTrue(after["ok"], after)
        product_id = after["product_id"]
        self.assertEqual(self.q("SELECT count(*) FROM catalog_product"), "1")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_productcategoryassignment"), "1")      # exactly once
        self.assertEqual(
            self.q(f"SELECT assignment_type||'|'||(assigned_by_id = {user_id})::text||'|'||(category_id = {category_id})::text "
                   f"FROM catalog_productcategoryassignment WHERE product_id = {product_id}"), "INITIAL|true|true")
        second = self.probe("create", **rt)
        self.assertTrue(second["ok"], second)
        self.assertEqual(self.q("SELECT count(*) FROM catalog_productcategoryassignment"), "2")      # one per Product

        direct = self.probe("direct-history-insert", PROBE_PRODUCT_ID=product_id, **rt)
        self.assertFalse(direct["ok"], direct)
        self.assertEqual(direct["sqlstate"], "42501", direct)
        call = self.probe("call-protected-function", **rt)
        self.assertFalse(call["ok"], call)
        self.assertEqual(call["sqlstate"], "42501", call)
        self.assertEqual(self.q("SELECT count(*) FROM catalog_productcategoryassignment"), "2")
        self.verify()      # nothing drifted while exercising the path


@needs_db
class ReinstallTests(DbCase):
    def test_reinstall_is_a_noop(self):
        self.install()
        before = _snap(self.db)
        for _ in range(2):
            self.install()
            self.verify()
        self.assertEqual(_snap(self.db), before)
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.installer_state"), "1")

    def test_same_version_different_checksum_is_refused(self):
        self.install()
        before = _snap(self.db)
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(PKG / "sql", Path(tmp) / "sql")
            shutil.copy(PKG / "manifest_v4.json", Path(tmp) / "manifest_v4.json")
            m = json.loads((PKG / "manifest.json").read_text())
            m["description"] = "tampered"
            (Path(tmp) / "manifest.json").write_text(json.dumps(m))
            self.expect(installer.EXIT_PRECONDITION, "different manifest checksum", self.install, manifest_path=Path(tmp) / "manifest.json")
        self.assertEqual(_snap(self.db), before)

    def test_older_package_than_installed_is_refused(self):
        self.install()
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(PKG / "sql", Path(tmp) / "sql")
            shutil.copy(PKG / "manifest_v2.json", Path(tmp) / "manifest_v2.json")
            m = json.loads((PKG / "manifest.json").read_text())
            m["installer_version"] = 0
            (Path(tmp) / "manifest.json").write_text(json.dumps(m))
            self.expect(installer.EXIT_PRECONDITION, "newer than this package", self.install, manifest_path=Path(tmp) / "manifest.json")

    def test_verify_before_install_fails_closed(self):
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)


@needs_db
class DriftDetectionTests(DbCase):
    """Every mutation is applied as superuser AFTER a clean install; verify must report it,
    must not change anything, and re-running install must also fail (no self-healing)."""

    def setUp(self):
        super().setUp()
        self.install()
        self.verify()

    def assertDrift(self, mutation, *needles, install_code=installer.EXIT_DRIFT):
        self.sql(mutation)
        before = _snap(self.db)
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        for needle in needles:
            self.assertIn(needle, str(err))
        self.assertEqual(_snap(self.db), before, "verify must never change the database")
        self.expect(install_code, "FAILED", self.install)   # install re-run: verify-only / precondition, no repair
        self.assertEqual(_snap(self.db), before, "install re-run must not self-heal")

    def test_owner_drift(self):
        self.assertDrift(f"ALTER FUNCTION {FN} OWNER TO pinmarket_owner", "owner expected pinmarket_initial_history_writer got pinmarket_owner")

    def test_owner_drift_on_legacy_function(self):
        self.assertDrift("ALTER FUNCTION public.catalog_identity_lifecycle_guard_fn() OWNER TO pinmarket_verifier", "owner expected pinmarket_owner")

    def test_acl_drift_public_execute(self):
        self.assertDrift(f"GRANT EXECUTE ON FUNCTION {FN} TO PUBLIC", "ACL expected", "must be denied")

    def test_acl_drift_runtime_execute(self):
        self.assertDrift(f"GRANT EXECUTE ON FUNCTION {FN} TO pinmarket_runtime", "ACL expected", "role pinmarket_runtime: effective function privilege EXECUTE")

    def test_security_definer_drift(self):
        self.assertDrift(f"ALTER FUNCTION {FN} SECURITY INVOKER", "SECURITY DEFINER expected true got f")

    def test_search_path_drift(self):
        self.assertDrift(f"ALTER FUNCTION {FN} SET search_path = public", "proconfig (search_path)")

    def test_search_path_removed(self):
        self.assertDrift(f"ALTER FUNCTION {FN} RESET search_path", "proconfig (search_path)")

    def test_function_body_drift_with_all_attributes_intact(self):
        self.assertDrift(f"""CREATE OR REPLACE FUNCTION {FN} RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
                             SET search_path = pg_catalog, public, pg_temp AS $b$ BEGIN RETURN NEW; END; $b$""", "body hash expected")

    def test_legacy_function_body_drift(self):
        self.assertDrift("""CREATE OR REPLACE FUNCTION public.catalog_product_category_immutable_fn() RETURNS trigger LANGUAGE plpgsql
                            AS $b$ BEGIN RETURN NEW; END; $b$""", "catalog_product_category_immutable_fn: body hash expected")

    def test_trigger_disabled(self):
        self.assertDrift("ALTER TABLE catalog_product DISABLE TRIGGER catalog_product_category_initial_assignment", "definition drift", '"enabled": "D"')

    def test_trigger_dropped(self):
        self.assertDrift("DROP TRIGGER catalog_product_lifecycle_guard ON catalog_product", "trigger catalog_product_lifecycle_guard on public.catalog_product: missing")

    def test_unexpected_trigger_added(self):
        self.assertDrift("CREATE TRIGGER rogue AFTER INSERT ON catalog_product FOR EACH ROW EXECUTE FUNCTION public.catalog_product_category_immutable_fn()", "trigger rogue on public.catalog_product: unexpected trigger")

    def test_trigger_on_history_replaced(self):
        self.assertDrift("DROP TRIGGER catalog_product_category_assignment_immutable ON catalog_productcategoryassignment", "catalog_product_category_assignment_immutable on public.catalog_productcategoryassignment: missing")

    def test_trigger_function_swapped(self):
        self.assertDrift("""DROP TRIGGER catalog_product_category_initial_assignment ON catalog_product;
                            CREATE TRIGGER catalog_product_category_initial_assignment AFTER INSERT ON catalog_product
                            FOR EACH ROW EXECUTE FUNCTION public.catalog_product_category_immutable_fn()""", "definition drift")

    def test_installer_state_trigger_disabled(self):
        self.assertDrift("ALTER TABLE catalog_security.installer_state DISABLE TRIGGER installer_state_no_truncate", "installer_state_no_truncate")

    def test_unexpected_membership_owner(self):
        self.assertDrift("GRANT pinmarket_owner TO pinmarket_runtime", "membership pinmarket_owner -> pinmarket_runtime")

    def test_unexpected_membership_predefined_role(self):
        self.assertDrift("GRANT pg_read_all_data TO pinmarket_runtime", "pg_read_all_data -> pinmarket_runtime")

    def test_unexpected_membership_verifier(self):
        self.assertDrift("GRANT pinmarket_verifier TO pinmarket_migrator", "membership pinmarket_verifier -> pinmarket_migrator")

    def test_m1_option_drift(self):
        self.assertDrift("GRANT pinmarket_owner TO pinmarket_migrator WITH INHERIT TRUE", "not in the closed membership set")

    def test_m1_removed(self):
        self.assertDrift("REVOKE pinmarket_owner FROM pinmarket_migrator", "required but missing")

    def test_role_attribute_drift(self):
        self.assertDrift("ALTER ROLE pinmarket_runtime CREATEDB", "privileged attribute set")

    def test_role_became_superuser(self):
        self.assertDrift("ALTER ROLE pinmarket_initial_history_writer SUPERUSER", "privileged attribute set")

    def test_unexpected_pinmarket_role(self):
        self.assertDrift("CREATE ROLE pinmarket_rogue", "unexpected pinmarket_* role")

    def test_writer_gains_product_insert(self):
        self.assertDrift("GRANT INSERT ON catalog_product TO pinmarket_initial_history_writer", "role pinmarket_initial_history_writer: privileges expected")

    def test_writer_gains_history_update(self):
        self.assertDrift("GRANT UPDATE ON catalog_productcategoryassignment TO pinmarket_initial_history_writer", "privileges expected")

    def test_writer_gains_column_privilege(self):
        self.assertDrift("GRANT SELECT (id) ON catalog_productcategoryassignment TO pinmarket_initial_history_writer", "privileges expected")

    def test_writer_loses_select(self):
        self.assertDrift("REVOKE SELECT ON catalog_product FROM pinmarket_initial_history_writer", "privileges expected")

    def test_runtime_loses_its_schema_usage(self):
        self.assertDrift("REVOKE USAGE ON SCHEMA catalog_security FROM pinmarket_runtime", "schema catalog_security: ACL expected", "required schema catalog_security:USAGE is missing")

    def test_runtime_gains_a_second_entry_point_or_internal_function(self):
        self.assertDrift("GRANT EXECUTE ON FUNCTION catalog_security.verify_and_parse(bytea,bytea,boolean) TO pinmarket_runtime", "verify_and_parse", "must be denied")

    def test_runtime_gains_create_in_public(self):
        self.assertDrift("GRANT CREATE ON SCHEMA public TO pinmarket_runtime", "role pinmarket_runtime has CREATE", "has CREATE")

    def test_runtime_reads_installer_state(self):
        self.assertDrift("GRANT SELECT ON catalog_security.installer_state TO pinmarket_runtime", "table catalog_security.installer_state: ACL drift")

    def test_runtime_owns_object(self):
        self.assertDrift("CREATE TABLE public.rogue_owned (id int); ALTER TABLE public.rogue_owned OWNER TO pinmarket_runtime", "role pinmarket_runtime: owned objects")

    def test_verifier_creates_in_schema(self):
        self.assertDrift("GRANT CREATE ON SCHEMA catalog_security TO pinmarket_verifier", "schema catalog_security: ACL expected")

    def test_extra_object_in_catalog_security(self):
        self.assertDrift("CREATE TABLE catalog_security.rogue (id int)", "relations expected")

    def test_extra_function_in_catalog_security(self):
        self.assertDrift("CREATE FUNCTION catalog_security.rogue() RETURNS int LANGUAGE sql AS 'SELECT 1'", "functions expected")

    def test_domain_table_owner_drift(self):
        self.assertDrift("ALTER TABLE catalog_product OWNER TO pinmarket_migrator", "table public.catalog_product: owner expected pinmarket_owner")

    def test_overloaded_managed_function(self):
        self.assertDrift("CREATE FUNCTION public.catalog_product_category_initial_assignment_fn(integer) RETURNS int LANGUAGE sql AS 'SELECT 1'", "expected exactly 1 definition")

    def test_role_level_setting_drift(self):
        self.assertDrift("ALTER ROLE pinmarket_runtime SET statement_timeout = '5s'", "role-level configuration")

    def test_role_level_setting_drift_on_every_managed_role(self):
        for role in ("pinmarket_owner", "pinmarket_migrator", "pinmarket_verifier", "pinmarket_initial_history_writer", "pinmarket_key_admin"):
            with self.subTest(role=role):
                self.sql(f"ALTER ROLE {role} SET search_path = public")
                err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
                self.assertIn(f"role {role}: role-level configuration", str(err))
                self.sql(f"ALTER ROLE {role} RESET search_path")
                self.verify()

    def test_per_database_role_setting_drift(self):
        self.assertDrift(f"ALTER ROLE pinmarket_runtime IN DATABASE {self.db} SET work_mem = '1MB'", "role-level configuration (database oid")

    def test_unapproved_event_trigger_drift(self):
        self.assertDrift("""CREATE FUNCTION public.pm_evt_fn() RETURNS event_trigger LANGUAGE plpgsql AS $e$ BEGIN NULL; END; $e$;
                            CREATE EVENT TRIGGER pm_rogue_evt ON ddl_command_start EXECUTE FUNCTION public.pm_evt_fn()""",
                         "event trigger pm_rogue_evt")

    def test_disabled_unapproved_event_trigger_is_still_drift(self):
        self.assertDrift("""CREATE FUNCTION public.pm_evt_fn() RETURNS event_trigger LANGUAGE plpgsql AS $e$ BEGIN NULL; END; $e$;
                            CREATE EVENT TRIGGER pm_rogue_evt ON ddl_command_start EXECUTE FUNCTION public.pm_evt_fn();
                            ALTER EVENT TRIGGER pm_rogue_evt DISABLE""", "event trigger pm_rogue_evt")

    def test_state_row_checksum_mismatch(self):
        self.assertDrift("""ALTER TABLE catalog_security.installer_state DISABLE TRIGGER installer_state_no_update_delete;
                            UPDATE catalog_security.installer_state SET manifest_sha256 = repeat('0', 64)""", "installer_state: latest row", install_code=installer.EXIT_PRECONDITION)


@needs_db
class FailClosedInstallTests(DbCase):
    def test_install_failing_verification_rolls_back_everything(self):
        self.sql("GRANT INSERT ON catalog_product TO pinmarket_initial_history_writer")   # pre-existing excess privilege
        before = _snap_nostate(self.db)
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertEqual(self.q("SELECT count(*) FROM pg_namespace WHERE nspname='catalog_security'"), "0")
        self.assertEqual(_snap_nostate(self.db), before)
        self.assertEqual(self.q(f"SELECT prosecdef FROM pg_proc WHERE oid='{FN}'::regprocedure"), "f")

    def test_unexpected_role_setting_blocks_install_before_ddl(self):
        self.sql("ALTER ROLE pinmarket_runtime SET statement_timeout = '5s'")
        before = _snap_nostate(self.db)
        self.expect(installer.EXIT_PRECONDITION, "unexpected role-level configuration", self.install)
        self.assertEqual(self.q("SELECT count(*) FROM pg_namespace WHERE nspname='catalog_security'"), "0")
        self.assertEqual(_snap_nostate(self.db), before)
        self.assertEqual(self.q("SELECT count(*) FROM pg_db_role_setting WHERE setrole='pinmarket_runtime'::regrole"), "1")  # not reset

    def test_unapproved_event_trigger_blocks_install_before_ddl(self):
        self.sql("""CREATE FUNCTION public.pm_evt_fn() RETURNS event_trigger LANGUAGE plpgsql AS $e$ BEGIN NULL; END; $e$;
                    CREATE EVENT TRIGGER pm_rogue_evt ON ddl_command_start EXECUTE FUNCTION public.pm_evt_fn()""")
        self.expect(installer.EXIT_PRECONDITION, "unapproved event trigger pm_rogue_evt", self.install)
        self.assertEqual(self.q("SELECT count(*) FROM pg_namespace WHERE nspname='catalog_security'"), "0")
        self.assertEqual(self.q("SELECT count(*) FROM pg_event_trigger WHERE evtname='pm_rogue_evt'"), "1")      # not removed

    def test_wrong_table_owner_is_a_precondition_failure(self):
        self.sql("ALTER TABLE catalog_product OWNER TO pinmarket_migrator")
        self.expect(installer.EXIT_PRECONDITION, "PRECONDITION FAILED", self.install)

    def test_missing_required_migration(self):
        self.sql("DELETE FROM django_migrations WHERE name LIKE '0044%'")
        self.expect(installer.EXIT_PRECONDITION, "is not applied", self.install)

    def test_tampered_function_body_is_not_converted(self):
        self.sql(f"CREATE OR REPLACE FUNCTION {FN} RETURNS trigger LANGUAGE plpgsql AS $b$ BEGIN RETURN NEW; END; $b$")
        self.expect(installer.EXIT_PRECONDITION, "differs from the manifest", self.install)
        self.assertEqual(self.q(f"SELECT prosecdef FROM pg_proc WHERE oid='{FN}'::regprocedure"), "f")

    def test_public_create_blocks_install(self):
        self.sql("GRANT CREATE ON SCHEMA public TO pinmarket_runtime")
        self.expect(installer.EXIT_PRECONDITION, "CREATE on schema public", self.install)

    def test_non_superuser_cannot_install(self):
        h.sh("ALTER ROLE pinmarket_migrator PASSWORD 'pm-test-only'")
        self.addCleanup(h.sh, "ALTER ROLE pinmarket_migrator PASSWORD NULL")
        with mock.patch.dict(os.environ, {"PGPASSWORD": "pm-test-only"}):
            self.expect(installer.EXIT_PRECONDITION, "must run as a superuser", installer.install, "objects",
                        dsn=f"dbname={self.db} user=pinmarket_migrator", psql=h.PSQL)

    def test_tampered_sql_file_is_refused_before_any_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(PKG / "sql", Path(tmp) / "sql")
            shutil.copy(PKG / "manifest.json", Path(tmp) / "manifest.json")
            with open(Path(tmp) / "sql" / "020_objects.sql", "a") as fh:
                fh.write("\n-- tampered\n")
            self.expect(installer.EXIT_PRECONDITION, "checksum mismatch", self.install, manifest_path=Path(tmp) / "manifest.json")
        self.assertEqual(self.q("SELECT count(*) FROM pg_namespace WHERE nspname='catalog_security'"), "0")

    def test_extra_sql_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(PKG / "sql", Path(tmp) / "sql")
            shutil.copy(PKG / "manifest.json", Path(tmp) / "manifest.json")
            (Path(tmp) / "sql" / "999_extra.sql").write_text("SELECT 1;")
            self.expect(installer.EXIT_PRECONDITION, "differ from the manifest list", self.install, manifest_path=Path(tmp) / "manifest.json")

    def test_psql_missing_is_a_failure_not_success(self):
        self.expect(installer.EXIT_FAILURE, "not found", installer.verify, dsn=self.dsn, psql="/nonexistent/psql")


def _snap_nostate(db):
    sql = h.SNAPSHOT_NOSTATE.replace("  UNION ALL SELECT 'class '||c.oid::regclass", "  UNION ALL SELECT 'class '||c.oid::regclass")
    return h.q(sql, db)



ROLE_SNAPSHOT = r"""SELECT coalesce(md5(string_agg(x, E'\n' ORDER BY x)), 'empty') FROM (
    SELECT 'role '||rolname||rolsuper::int||rolcreatedb::int||rolcreaterole::int||rolcanlogin::int||rolreplication::int||rolbypassrls::int AS x
      FROM pg_roles WHERE rolname LIKE 'pinmarket\_%'
    UNION ALL SELECT 'member '||roleid::regrole||'>'||member::regrole||admin_option::int||inherit_option::int||set_option::int
      FROM pg_auth_members WHERE roleid::regrole::text LIKE 'pinmarket%' OR member::regrole::text LIKE 'pinmarket%'
    UNION ALL SELECT 'setting '||setrole::regrole||setdatabase||setconfig::text FROM pg_db_role_setting WHERE setrole::regrole::text LIKE 'pinmarket%'
) s"""


@synthetic_only
class RolesOnlyMembershipClosureTests(unittest.TestCase):
    """`install --phase roles` runs BEFORE the Django migrations (which run as pinmarket_migrator), so it must
    reject every unexpected membership itself, leave the cluster unchanged and never repair anything."""

    @classmethod
    def setUpClass(cls):
        if not h.enabled():
            raise unittest.SkipTest("destructive DB tests disabled")

    def setUp(self):
        h.drop_everything()

    def run_roles(self, expect_code=None, needle=None):
        before = h.q(ROLE_SNAPSHOT)
        if expect_code is None:
            installer.install("roles", psql=h.PSQL)
            return before
        with self.assertRaises(installer.InstallerError) as cm:
            installer.install("roles", psql=h.PSQL)
        self.assertEqual(cm.exception.code, expect_code, str(cm.exception))
        self.assertIn(needle, str(cm.exception))
        self.assertEqual(h.q(ROLE_SNAPSHOT), before, "a rejected roles phase must leave the cluster unchanged")
        return before

    def test_predefined_privileged_role_for_migrator_is_rejected(self):
        h.sh("CREATE ROLE pinmarket_migrator LOGIN; GRANT pg_read_all_data TO pinmarket_migrator")
        self.run_roles(installer.EXIT_PRECONDITION, "pg_read_all_data -> pinmarket_migrator")
        self.assertEqual(h.q("SELECT count(*) FROM pg_auth_members WHERE member='pinmarket_migrator'::regrole"), "1")  # not revoked

    def test_unexpected_membership_for_runtime_is_rejected(self):
        h.sh("CREATE ROLE pinmarket_runtime LOGIN; GRANT pg_monitor TO pinmarket_runtime")
        self.run_roles(installer.EXIT_PRECONDITION, "pg_monitor -> pinmarket_runtime")

    def test_runtime_in_owner_role_is_rejected(self):
        h.sh("CREATE ROLE pinmarket_owner NOLOGIN; CREATE ROLE pinmarket_runtime LOGIN; GRANT pinmarket_owner TO pinmarket_runtime")
        self.run_roles(installer.EXIT_PRECONDITION, "pinmarket_owner -> pinmarket_runtime")

    def test_membership_with_another_pinmarket_role_is_rejected_both_directions(self):
        h.sh("CREATE ROLE pinmarket_rogue; CREATE ROLE pinmarket_runtime LOGIN; GRANT pinmarket_rogue TO pinmarket_runtime")
        self.run_roles(installer.EXIT_PRECONDITION, "pinmarket_rogue -> pinmarket_runtime")
        h.drop_everything()
        h.sh("CREATE ROLE pinmarket_key_admin NOLOGIN; GRANT pinmarket_key_admin TO pg_signal_backend")   # pinmarket role as the granted role
        self.run_roles(installer.EXIT_PRECONDITION, "pinmarket_key_admin -> pg_signal_backend")
        h.drop_everything()
        h.sh("CREATE ROLE pinmarket_verifier NOLOGIN; GRANT pg_monitor TO pinmarket_verifier")             # pinmarket role as the member
        self.run_roles(installer.EXIT_PRECONDITION, "pg_monitor -> pinmarket_verifier")

    def test_wrong_m1_options_are_rejected(self):
        for options in ("WITH INHERIT TRUE", "WITH ADMIN TRUE", "WITH SET FALSE"):
            with self.subTest(options=options):
                h.drop_everything()
                h.sh(f"CREATE ROLE pinmarket_owner NOLOGIN; CREATE ROLE pinmarket_migrator LOGIN; GRANT pinmarket_owner TO pinmarket_migrator {options}")
                self.run_roles(installer.EXIT_PRECONDITION, "drifted options")

    def test_reverse_m1_direction_is_rejected(self):
        h.sh("CREATE ROLE pinmarket_owner NOLOGIN; CREATE ROLE pinmarket_migrator LOGIN; GRANT pinmarket_migrator TO pinmarket_owner")
        self.run_roles(installer.EXIT_FAILURE, "is a member of role")    # PostgreSQL itself refuses the circular M1

    def test_optional_m2_is_accepted_only_with_exact_options(self):
        h.sh("CREATE ROLE pinmarket_key_admin NOLOGIN; CREATE ROLE pinmarket_key_operator LOGIN; "
             "GRANT pinmarket_key_admin TO pinmarket_key_operator WITH ADMIN FALSE, INHERIT TRUE, SET TRUE")
        self.run_roles(installer.EXIT_PRECONDITION, "pinmarket_key_admin -> pinmarket_key_operator")
        h.drop_everything()
        h.sh("CREATE ROLE pinmarket_key_admin NOLOGIN; CREATE ROLE pinmarket_key_operator LOGIN; "
             "GRANT pinmarket_key_admin TO pinmarket_key_operator WITH ADMIN FALSE, INHERIT FALSE, SET TRUE")
        self.run_roles()                                     # exact M2 is permitted
        self.assertEqual(h.q("SELECT count(*) FROM pg_roles WHERE rolname LIKE 'pinmarket\\_%'"), "9")

    def test_exact_closed_set_succeeds(self):
        self.run_roles()
        self.assertEqual(h.q("SELECT count(*) FROM pg_auth_members WHERE roleid::regrole::text LIKE 'pinmarket%' OR member::regrole::text LIKE 'pinmarket%'"), "1")

    def test_membership_gap_not_reintroduced_between_phases(self):
        """The documented order runs migrate as pinmarket_migrator between the phases: a rogue membership added
        after a clean roles phase must be caught by the next roles run / objects preflight, never silently kept."""
        self.run_roles()
        h.sh("GRANT pg_read_all_data TO pinmarket_migrator")
        self.run_roles(installer.EXIT_PRECONDITION, "pg_read_all_data -> pinmarket_migrator")

    def test_role_level_configuration_is_rejected_and_not_reset(self):
        for stmt in ("ALTER ROLE pinmarket_runtime SET statement_timeout = '5s'",
                     "ALTER ROLE pinmarket_runtime SET search_path = pg_catalog",
                     "ALTER ROLE pinmarket_runtime IN DATABASE postgres SET work_mem = '1MB'"):
            with self.subTest(stmt=stmt):
                h.drop_everything()
                h.sh("CREATE ROLE pinmarket_runtime LOGIN; " + stmt)
                self.run_roles(installer.EXIT_PRECONDITION, "unexpected role-level configuration")
                self.assertEqual(h.q("SELECT count(*) FROM pg_db_role_setting WHERE setrole='pinmarket_runtime'::regrole"), "1")

@synthetic_only
class RolesPhaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not h.enabled():
            raise unittest.SkipTest("destructive DB tests disabled")

    def setUp(self):
        h.drop_everything()

    def test_roles_from_empty_cluster_and_idempotent(self):
        installer.install("roles", psql=h.PSQL)
        before = h.q(h.SNAPSHOT_NOSTATE.split("UNION ALL SELECT 'proc")[0] + ") s(x)")
        installer.install("roles", psql=h.PSQL)
        self.assertEqual(h.q(h.SNAPSHOT_NOSTATE.split("UNION ALL SELECT 'proc")[0] + ") s(x)"), before)
        self.assertEqual(h.q("SELECT count(*) FROM pg_roles WHERE rolname LIKE 'pinmarket\\_%'"), "8")

    def test_existing_role_with_wrong_attributes_is_not_altered(self):
        h.sh("CREATE ROLE pinmarket_runtime LOGIN SUPERUSER")
        with self.assertRaises(installer.InstallerError) as cm:
            installer.install("roles", psql=h.PSQL)
        self.assertEqual(cm.exception.code, installer.EXIT_PRECONDITION)
        self.assertIn("drifted attributes", str(cm.exception))
        self.assertEqual(h.q("SELECT rolsuper FROM pg_roles WHERE rolname='pinmarket_runtime'"), "t")   # untouched
        self.assertEqual(h.q("SELECT count(*) FROM pg_roles WHERE rolname='pinmarket_owner'"), "0")     # transaction rolled back

    def test_existing_membership_with_wrong_options_is_not_altered(self):
        h.sh("CREATE ROLE pinmarket_owner NOLOGIN; CREATE ROLE pinmarket_migrator LOGIN; GRANT pinmarket_owner TO pinmarket_migrator WITH INHERIT TRUE")
        with self.assertRaises(installer.InstallerError) as cm:
            installer.install("roles", psql=h.PSQL)
        self.assertIn("drifted options", str(cm.exception))
        self.assertEqual(h.q("SELECT inherit_option FROM pg_auth_members WHERE roleid='pinmarket_owner'::regrole"), "t")

    def test_optional_operator_role_is_never_created(self):
        installer.install("roles", psql=h.PSQL)
        self.assertEqual(h.q("SELECT count(*) FROM pg_roles WHERE rolname='pinmarket_key_operator'"), "0")


if __name__ == "__main__":
    unittest.main()
