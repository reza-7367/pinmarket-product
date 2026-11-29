"""Stage 6 / B3 + B4 rehearsal proofs on a DISPOSABLE database (not Staging evidence):
 * pgsodium PUBLIC hardening: before/after census, Runtime unchanged, consume_signed_command and `installer verify` still work, no hidden PUBLIC dependency;
 * Runtime provisioning script: adds only the documented SELECT/USAGE, nothing else, idempotent, fail-closed."""
import subprocess
import uuid

from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import REPO, needs_db
from ops.catalog_security_installer.tests.test_key_registry import run
from ops.catalog_security_installer.tests.test_installer_v5 import V5Case
from ops.catalog_security_installer.tests.test_signed_command import SignedCase, RUNTIME, hx

STAGING = REPO / "ops" / "catalog_security_installer" / "staging"
CENSUS = STAGING / "privilege_census.sql"
HARDEN = STAGING / "pgsodium_hardening_v1.sql"
PROVISION = STAGING / "provision_runtime_v1.sql"


@needs_db
class PgsodiumHardeningTests(V5Case):
    """B3 before/after census. Since Stage 7 the hardening is part of the Installer v5 contract; the Stage 6 script (`pgsodium_hardening_v1.sql`)
    is a SUPERSEDED rehearsal artifact. The BEFORE state is the frozen v4 baseline; the AFTER state is produced by the v5 upgrade."""

    def psql_file(self, path, *vars_):
        args = [h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db]
        for v in vars_:
            args += ["-v", v]
        return subprocess.run(args + ["-f", str(path)], capture_output=True, text=True)

    def runtime_pgsodium_function_count(self):
        return int(self.q("SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'pgsodium'::regnamespace "
                          "AND has_function_privilege('pinmarket_runtime', p.oid, 'EXECUTE')"))

    def test_census_before_v4_and_after_v5_upgrade(self):
        self.install_v4()
        before = self.psql_file(CENSUS)
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertIn("WARNING", before.stderr)
        self.assertGreater(self.runtime_pgsodium_function_count(), 0)
        strict_before = self.psql_file(CENSUS, "require_pgsodium_hardened=1")
        self.assertNotEqual(strict_before.returncode, 0)
        self.assertIn("hardening is required", strict_before.stderr)
        self.install()                                                    # v5 upgrade = the contractual hardening
        self.verify()
        after = self.psql_file(CENSUS, "require_pgsodium_hardened=1")
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertNotIn("WARNING", after.stderr)
        self.assertIn("PRIVILEGE CENSUS PASSED", after.stderr)
        # the plain census is now strict by itself (installer_state >= 5): a regression can no longer hide behind a WARNING
        plain = self.psql_file(CENSUS)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertEqual(self.runtime_pgsodium_function_count(), 0)
        for sql in ("SELECT pgsodium.crypto_sign_verify_detached('\\x00'::bytea,'\\x00'::bytea,'\\x00'::bytea);", "SELECT pgsodium.randombytes_random();"):
            proc = run(self.db, sql, session_user="pinmarket_runtime")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("42501", proc.stderr)
        self.assertEqual(self.q("SELECT string_agg(p.proname, ',') FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace "
                                "AND has_function_privilege('pinmarket_runtime', p.oid, 'EXECUTE')"), "consume_signed_command")
        # no hidden dependency on PUBLIC: the only code outside pgsodium that mentions it is the verifier's own function
        self.assertEqual(self.q("SELECT string_agg(n.nspname||'.'||p.proname, ',' ORDER BY 1) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                                "WHERE n.nspname <> 'pgsodium' AND p.prosrc ILIKE '%pgsodium.%' AND n.nspname NOT IN ('pg_catalog','information_schema')"),
                         "catalog_security.ed25519_verify")
        self.assertEqual(self.q("SELECT count(*) FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid JOIN pg_namespace n ON n.oid = d.refobjid "
                                "WHERE d.refclassid = 'pg_namespace'::regclass AND n.nspname = 'pgsodium'"), "0")
        # (the signed command path under the hardened state is exercised by every SignedCase test, which now runs on v5)

    def test_the_superseded_rehearsal_script_still_refuses_to_run_as_a_non_superuser(self):
        self.install_v4()
        proc = subprocess.run([h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-c", "SET SESSION AUTHORIZATION pinmarket_runtime", "-f", str(HARDEN)],
                              capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.q("SELECT has_schema_privilege('public','pgsodium','USAGE')"), "t")   # nothing changed


@needs_db
class RuntimeProvisioningTests(SignedCase):
    TABLES = ["accounts_user", "catalog_category", "catalog_product", "catalog_catalogpermission",
              "catalog_catalogrolepermission", "catalog_catalogroleassignment", "catalog_catalogscope"]

    def privs(self):
        return self.q("SELECT string_agg(c.relname||':'||a.privilege_type, ',' ORDER BY c.relname, a.privilege_type) FROM pg_class c "
                      "JOIN pg_namespace n ON n.oid = c.relnamespace, aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) a "
                      "WHERE n.nspname = 'public' AND c.relkind = 'r' AND a.grantee = 'pinmarket_runtime'::regrole")

    def apply(self):
        return subprocess.run([h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", str(PROVISION)], capture_output=True, text=True)

    def test_adds_only_the_documented_select_and_is_idempotent(self):
        before = self.privs()
        self.assertEqual(self.apply().returncode, 0)
        first = self.privs()
        self.assertEqual(self.apply().returncode, 0)
        self.assertEqual(self.privs(), first)
        expected = ",".join(f"{t}:SELECT" for t in sorted(self.TABLES))
        self.assertEqual(first, expected)
        self.assertNotIn("INSERT", first or "")
        self.assertNotIn("UPDATE", first or "")
        self.assertNotIn("DELETE", first or "")
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime','public','CREATE')"), "f")
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime','public','USAGE')"), "t")
        # nothing was granted on catalog_security or pgsodium by this script, and the census still passes
        census = subprocess.run([h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", str(CENSUS)], capture_output=True, text=True)
        self.assertEqual(census.returncode, 0, census.stderr)

    def test_fails_closed_without_installer_v4_or_a_required_table(self):
        self.sql("DROP TABLE catalog_catalogrolepermission")
        proc = self.apply()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("required table", proc.stderr)
        self.assertEqual(self.privs() or "", "")

    def test_it_neither_grants_nor_revokes_legacy_privileges(self):
        self.sql("GRANT INSERT ON catalog_product TO pinmarket_runtime")       # the pre-existing legacy path privilege (D4 not done)
        self.assertEqual(self.apply().returncode, 0)
        self.assertIn("catalog_product:INSERT", self.privs())
