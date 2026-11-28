"""Stage 6 readiness: the read-only privilege census script passes on a clean v4 install and FAILS on injected privilege drift.
Disposable database only; not Staging evidence (Staging must run the script itself)."""
import subprocess

from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, REPO, needs_db

CENSUS = REPO / "ops" / "catalog_security_installer" / "staging" / "privilege_census.sql"


@needs_db
class PrivilegeCensusTests(DbCase):
    def census(self):
        return subprocess.run([h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", str(CENSUS)],
                              capture_output=True, text=True)

    def test_script_is_read_only(self):
        import re
        text = CENSUS.read_text()
        self.assertIn("SET TRANSACTION READ ONLY", text)
        code = re.sub(r"--[^\n]*", "", text)           # comments
        code = re.sub(r"'(?:[^']|'')*'", "''", code)    # string literals
        for word in ("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP", "GRANT", "REVOKE", "TRUNCATE", "COMMIT"):
            self.assertIsNone(re.search(r"\b%s\b" % word, code, re.I), word)

    def test_census_passes_on_a_clean_install(self):
        self.install()
        proc = self.census()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PRIVILEGE CENSUS PASSED", proc.stderr + proc.stdout)

    def assert_census_fails(self, statement, expected):
        self.install()
        self.sql(statement)
        proc = self.census()
        self.assertNotEqual(proc.returncode, 0, "census must fail for: " + statement)
        self.assertIn(expected, proc.stderr)

    def test_census_fails_when_runtime_reads_the_key_registry(self):
        self.assert_census_fails("GRANT SELECT ON catalog_security.public_keys TO pinmarket_runtime", "Runtime has privileges on catalog_security.public_keys")

    def test_census_fails_when_runtime_can_execute_an_internal_function(self):
        self.assert_census_fails("GRANT EXECUTE ON FUNCTION catalog_security.verify_and_parse(bytea, bytea, boolean) TO pinmarket_runtime", "Runtime can EXECUTE verify_and_parse")

    def test_census_fails_when_public_can_execute(self):
        self.assert_census_fails("GRANT EXECUTE ON FUNCTION catalog_security.find_verification_key(text, boolean) TO PUBLIC", "PUBLIC can EXECUTE")

    def test_census_fails_when_verifier_has_dml_on_a_ledger(self):
        self.assert_census_fails("GRANT INSERT ON catalog_security.command_ledger TO pinmarket_verifier", "Verifier has DML on catalog_security.command_ledger")

    def test_census_fails_when_a_nologin_role_can_login(self):
        self.assert_census_fails("ALTER ROLE pinmarket_command_ledger LOGIN", "pinmarket_command_ledger can LOGIN")
