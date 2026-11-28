"""Stage 6 / B2, B10, B11: the preflight scripts work (mechanism proof on a DISPOSABLE server; the REAL Staging server must run them itself)."""
import subprocess
import sys

from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import REPO, needs_db

STAGING = REPO / "ops" / "catalog_security_installer" / "staging"


@needs_db
class ServerPreflightTests(__import__("unittest").TestCase):
    def pf(self, *vars_):
        args = [h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", "postgres"]
        for v in vars_:
            args += ["-v", v]
        return subprocess.run(args + ["-f", str(STAGING / "server_preflight.sql")], capture_output=True, text=True)

    def test_passes_on_a_server_that_meets_the_requirements(self):
        # the local synthetic server has no PostGIS; CI (PG18 + PostGIS) runs the strict default
        proc = self.pf("require_postgis=0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("SERVER PREFLIGHT PASSED", proc.stderr + proc.stdout)
        self.assertIn("server_version_num", proc.stdout)

    def test_fails_when_the_version_is_too_old(self):
        proc = self.pf("min_version_num=990000", "require_postgis=0")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("older than required", proc.stderr)

    def test_missing_postgis_is_a_failure_by_default(self):
        import subprocess as sp
        have = sp.run([h.PSQL, '-X', '-At', '-d', 'postgres', '-c', "SELECT count(*) FROM pg_available_extensions WHERE name='postgis'"], capture_output=True, text=True).stdout.strip()
        if have != '0':
            self.skipTest('PostGIS is available here; the negative case needs a server without it')
        proc = self.pf()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('postgis is not available', proc.stderr)

    def test_clock_check_runs_and_reports_skew(self):
        proc = subprocess.run([sys.executable, str(STAGING / "clock_check.py"), "--samples", "3", "--psql", h.PSQL], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("median_skew_s=", proc.stdout)
        self.assertIn("CLOCK CHECK PASSED", proc.stdout)

    def test_clock_check_fails_closed_beyond_the_limit(self):
        proc = subprocess.run([sys.executable, str(STAGING / "clock_check.py"), "--samples", "3", "--max-skew", "0.0000001", "--psql", h.PSQL], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 3)
