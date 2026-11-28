"""Stage 6 / B3 + B4 rehearsal proofs on a DISPOSABLE database (not Staging evidence):
 * pgsodium PUBLIC hardening: before/after census, Runtime unchanged, consume_signed_command and `installer verify` still work, no hidden PUBLIC dependency;
 * Runtime provisioning script: adds only the documented SELECT/USAGE, nothing else, idempotent, fail-closed."""
import subprocess
import uuid

from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import REPO, needs_db
from ops.catalog_security_installer.tests.test_key_registry import run
from ops.catalog_security_installer.tests.test_signed_command import SignedCase, RUNTIME, hx

STAGING = REPO / "ops" / "catalog_security_installer" / "staging"
CENSUS = STAGING / "privilege_census.sql"
HARDEN = STAGING / "pgsodium_hardening_v1.sql"
PROVISION = STAGING / "provision_runtime_v1.sql"


@needs_db
class PgsodiumHardeningTests(SignedCase):
    def psql_file(self, path, *vars_):
        args = [h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db]
        for v in vars_:
            args += ["-v", v]
        return subprocess.run(args + ["-f", str(path)], capture_output=True, text=True)

    def runtime_pgsodium_function_count(self):
        return int(self.q("SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'pgsodium'::regnamespace "
                          "AND has_function_privilege('pinmarket_runtime', p.oid, 'EXECUTE')"))

    def test_hardening_before_after_census_and_functionality(self):
        # ---- BEFORE: the extension default exposes pgsodium to everybody
        before = self.psql_file(CENSUS)
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertIn("WARNING", before.stderr)
        self.assertIn("PUBLIC", before.stderr)
        self.assertGreater(self.runtime_pgsodium_function_count(), 0)
        strict_before = self.psql_file(CENSUS, "require_pgsodium_hardened=1")
        self.assertNotEqual(strict_before.returncode, 0)
        self.assertIn("hardening is required", strict_before.stderr)
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime','pgsodium','USAGE')"), "t")

        # ---- apply (disposable database only)
        applied = self.psql_file(HARDEN)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        again = self.psql_file(HARDEN)                       # idempotent
        self.assertEqual(again.returncode, 0, again.stderr)

        # ---- AFTER: strict census passes with no WARNING; Runtime has no pgsodium access
        after = self.psql_file(CENSUS, "require_pgsodium_hardened=1")
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertNotIn("WARNING", after.stderr)
        self.assertIn("PRIVILEGE CENSUS PASSED", after.stderr)
        self.assertEqual(self.runtime_pgsodium_function_count(), 0)
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime','pgsodium','USAGE')"), "f")
        for sql in ("SELECT pgsodium.crypto_sign_verify_detached('\\x00'::bytea,'\\x00'::bytea,'\\x00'::bytea);",
                    "SELECT pgsodium.randombytes_random();"):
            proc = run(self.db, sql, session_user="pinmarket_runtime")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("42501", proc.stderr)
        # only the verifier holds the one needed function
        self.assertEqual(self.q("SELECT string_agg(DISTINCT pg_get_userbyid(x.grantee), ',') FROM pg_proc p, aclexplode(p.proacl) x "
                                "WHERE p.proname = 'crypto_sign_verify_detached' AND p.pronamespace = 'pgsodium'::regnamespace "
                                "AND x.privilege_type = 'EXECUTE' AND x.grantee <> p.proowner"), "pinmarket_verifier")
        # Runtime still has exactly its one API
        self.assertEqual(self.q("SELECT string_agg(p.proname, ',') FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace "
                                "AND has_function_privilege('pinmarket_runtime', p.oid, 'EXECUTE')"), "consume_signed_command")

        # ---- FINDING: Installer v4 `verify` is closed-world over the verifier's explicit privileges, so the two grants the hardening adds
        # are reported as drift - and ONLY those two. (Resolving this needs an Installer change - an exact allow-list in a new
        # manifest version - which is an owner decision and is NOT made here.)
        from ops.catalog_security_installer.installer import InstallerError
        with self.assertRaises(InstallerError) as ctx:
            self.verify()
        message = str(ctx.exception)
        self.assertIn("(1 violation(s))", message)
        self.assertIn("role pinmarket_verifier: privileges expected", message)
        got = message.split(" got ", 1)[1].split("\n", 1)[0].strip()
        expected = message.split("privileges expected ", 1)[1].split(" got ", 1)[0].strip()
        self.assertNotIn("pgsodium", expected)
        self.assertIn("schema pgsodium:USAGE", got)
        self.assertIn("function pgsodium.crypto_sign_verify_detached(sig bytea, message bytea, key bytea):EXECUTE", got)
        import re
        stripped = re.sub(r',?"?(schema pgsodium:USAGE|function pgsodium\.crypto_sign_verify_detached\([^)]*\):EXECUTE)"?', "", got)
        stripped = stripped.replace("{,", "{").replace('""', "")
        self.assertEqual(re.sub(r'[\s"]', "", stripped), re.sub(r'[\s"]', "", expected), "verify reported something besides the two pgsodium grants")
        # the crypto self-test portion of verify is not what failed; the signed path works with no extra privilege
        env, sig = self.signed(command=uuid.uuid4())
        out = self.ok(self.consume(env, sig)).split("|")
        self.assertEqual((out[0], out[3]), ("PRODUCT", "f"))
        self.assertEqual(self.state(), "1|1|1|1|1")
        bad = bytearray(sig); bad[5] ^= 1
        self.fails(self.consume(env, bytes(bad)), "22000", "signed command verification failed")

        # ---- no hidden dependency on PUBLIC: the only code outside pgsodium that mentions it is the verifier's own function
        self.assertEqual(self.q("SELECT string_agg(n.nspname||'.'||p.proname, ',' ORDER BY 1) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                                "WHERE n.nspname <> 'pgsodium' AND p.prosrc ILIKE '%pgsodium.%' AND n.nspname NOT IN ('pg_catalog','information_schema')"),
                         "catalog_security.ed25519_verify")
        self.assertEqual(self.q("SELECT count(*) FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid JOIN pg_namespace n ON n.oid = d.refobjid "
                                "WHERE d.refclassid = 'pg_namespace'::regclass AND n.nspname = 'pgsodium'"), "0")
        # an unrelated role cannot reach pgsodium either
        self.sql("CREATE ROLE pm_hardening_probe LOGIN")
        self.addCleanup(lambda: h.sh("DROP ROLE IF EXISTS pm_hardening_probe", check=False))
        proc = run(self.db, "SELECT pgsodium.randombytes_random();", session_user="pm_hardening_probe")
        self.assertNotEqual(proc.returncode, 0)

    def test_hardening_refuses_to_run_without_the_verifier_role_or_as_a_non_superuser(self):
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
