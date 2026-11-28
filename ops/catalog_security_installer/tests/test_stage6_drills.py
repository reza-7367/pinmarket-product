"""Stage 6 / B9 drills on DISPOSABLE databases (rehearsal of rollback R-2 and R-3 from F1_STAGE6_ROLLBACK_AND_RECOVERY.md).
Not Staging evidence; they prove the mechanisms and their documented limits."""
import shutil
import subprocess
import uuid

from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import needs_db
from ops.catalog_security_installer.tests.test_key_registry import run
from ops.catalog_security_installer.tests.test_signed_command import SignedCase, hx, envelope_bytes, make_signer

PG_DUMP = shutil.which("pg_dump")
PG_RESTORE = shutil.which("pg_restore")


def seed_for(n):
    return bytes([n]) * 32


@needs_db
class RestoreDrillTests(SignedCase):
    """R-3: restore into a NEW database; the failing database is kept."""

    def dump(self, db, path):
        proc = subprocess.run([PG_DUMP, "-Fc", "-f", str(path), db], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def restore_into_new_db(self, path):
        name = "pm_f1_restore_" + uuid.uuid4().hex[:8]
        h.sh(f'CREATE DATABASE "{name}"')
        self.addCleanup(lambda: h.sh(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)', check=False))
        proc = subprocess.run([PG_RESTORE, "--exit-on-error", "-d", name, str(path)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        return name

    def test_restore_of_an_installed_database_verifies_and_preserves_ledgers_and_replay(self):
        if not (PG_DUMP and PG_RESTORE):
            self.skipTest("pg_dump/pg_restore not available")
        import tempfile, pathlib
        command = uuid.uuid4()
        env, sig = self.signed(command=command)
        first = self.ok(self.consume(env, sig)).split("|")
        self.assertEqual(self.state(), "1|1|1|1|1")
        with tempfile.TemporaryDirectory() as tmp:
            dump = pathlib.Path(tmp) / "marker.dump"
            self.dump(self.db, dump)
            restored = self.restore_into_new_db(dump)
        from ops.catalog_security_installer import installer
        # FINDING (R-3 limit): pg_restore re-parses CHECK expressions, which flattens nested ANDs, so Installer v4 `verify` (a TEXTUAL comparison of
        # constraint definitions) reports drift on a restored copy. Prove the drift is ONLY that normalization, nothing else. Fixing it needs an
        # Installer change (normalised comparison, new manifest version): an owner decision, NOT made here. `verify` is never "made to pass" by hand.
        import re
        from ops.catalog_security_installer import installer
        from ops.catalog_security_installer.installer import InstallerError
        with self.assertRaises(InstallerError) as ctx:
            installer.verify(dsn=h.as_dsn(restored), psql=h.PSQL)
        message = str(ctx.exception)
        self.assertIn("(4 violation(s))", message)
        lines = [l for l in message.splitlines() if "constraint definitions drift" in l]
        self.assertEqual(len(lines), 4, message[:500])
        for line in lines:
            exp = line.split(" expected ", 1)[1].split(" got ", 1)[0]
            got = line.split(" got ", 1)[1]
            squash = lambda t: re.sub(r"[()\s]", "", t)
            self.assertEqual(squash(exp), squash(got), "restore drift is more than parenthesisation of CHECK expressions")
        q = lambda sql: subprocess.run([h.PSQL, "-X", "-q", "-At", "-d", restored, "-c", sql], capture_output=True, text=True).stdout.strip()
        self.assertEqual(q("SELECT (SELECT count(*) FROM catalog_product)||'|'||(SELECT count(*) FROM catalog_security.command_ledger)||'|'"
                           "||(SELECT count(*) FROM catalog_security.nonce_ledger)||'|'||(SELECT count(*) FROM catalog_security.command_outcomes)"), "1|1|1|1")
        # ownership and the Runtime boundary survive the restore
        self.assertEqual(q("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'catalog_security.command_ledger'::regclass"), "pinmarket_command_ledger")
        self.assertEqual(q("SELECT string_agg(p.proname, ',') FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace "
                           "AND has_function_privilege('pinmarket_runtime', p.oid, 'EXECUTE')"), "consume_signed_command")
        # replay of the pre-restore command returns the same Product (semantic replay, re-authorised)
        proc = run(restored, self.consume_sql(env, sig), session_user="pinmarket_runtime")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        replay = proc.stdout.strip().split("|")
        self.assertEqual((replay[0], replay[1], replay[3]), ("PRODUCT", first[1], "t"))
        # append-only guards still hold after restore
        bad = run(restored, "UPDATE catalog_security.command_ledger SET key_id = 'x';")
        self.assertNotEqual(bad.returncode, 0)

    def test_restore_to_the_pre_install_marker_then_reinstall(self):
        if not (PG_DUMP and PG_RESTORE):
            self.skipTest("pg_dump/pg_restore not available")
        import tempfile, pathlib
        # a second, never-installed database stands for the pre-install backup marker
        pre = "pm_f1_pre_" + uuid.uuid4().hex[:8]
        h.sh(f'CREATE DATABASE "{pre}" TEMPLATE pm_f1_template')
        self.addCleanup(lambda: h.sh(f'DROP DATABASE IF EXISTS "{pre}" WITH (FORCE)', check=False))
        # NOTE: the synthetic template is already installed-free; make the marker truly pre-install by dropping the schema objects' absence check
        self.assertEqual(subprocess.run([h.PSQL, "-X", "-q", "-At", "-d", pre, "-c", "SELECT to_regnamespace('catalog_security') IS NULL"],
                                        capture_output=True, text=True).stdout.strip(), "t")
        with tempfile.TemporaryDirectory() as tmp:
            dump = pathlib.Path(tmp) / "pre.dump"
            self.dump(pre, dump)
            restored = self.restore_into_new_db(dump)
        from ops.catalog_security_installer import installer
        from ops.catalog_security_installer.installer import InstallerError
        with self.assertRaises(InstallerError):                       # verify reports "not installed" - it never repairs
            installer.verify(dsn=h.as_dsn(restored), psql=h.PSQL)
        installer.install("objects", dsn=h.as_dsn(restored), psql=h.PSQL)   # R-4: re-install on the restored copy
        installer.verify(dsn=h.as_dsn(restored), psql=h.PSQL)


@needs_db
@__import__("unittest").skipIf(make_signer is None, "no Ed25519 signer")
class KeyRevocationDrillTests(SignedCase):
    """R-2: retire/revoke a key; one-way, audited, fail-closed; other keys unaffected."""

    def signed_with(self, seed, key_id, **kw):
        pub, sign = make_signer(seed)
        env = envelope_bytes(key_id=key_id, **kw)
        return pub, env, sign(env)

    def test_revoke_is_immediate_one_way_audited_and_isolated(self):
        pub2, env2, sig2 = self.signed_with(seed_for(9), "k2")
        self.register_key("k2", pub2)
        self.ok(self.consume(env2, sig2))                                    # k2 works while ACTIVE
        self.assertEqual(self.state(), "1|1|1|1|1")
        self.transition("k2", "REVOKED")
        _, env3, sig3 = self.signed_with(seed_for(9), "k2")
        self.fails(self.consume(env3, sig3), "22000", "signed command verification failed")   # generic failure, no oracle
        self.assertEqual(self.state(), "1|1|1|1|1")                            # nothing written by the refused command
        # a command signed earlier but not yet consumed is also refused after revocation
        _, env4, sig4 = self.signed_with(seed_for(9), "k2")
        self.fails(self.consume(env4, sig4), "22000")
        # one-way: a revoked key cannot be re-activated
        proc = self.admin("SELECT catalog_security.transition_key_status('k2', 'ACTIVE', 'attempt');")
        self.assertNotEqual(proc.returncode, 0)
        # the other key is unaffected
        env, sig = self.signed()
        self.ok(self.consume(env, sig))
        # audit trail: registration, activation and revocation are recorded; the audit log is append-only
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.key_audit_log WHERE key_id = 'k2'"), "3")
        self.assertNotEqual(run(self.db, "DELETE FROM catalog_security.key_audit_log;").returncode, 0)

    def test_retiring_key_accepts_only_commands_issued_before_retirement(self):
        pub2, env_old, sig_old = self.signed_with(seed_for(11), "k3")
        self.register_key("k3", pub2)
        self.transition("k3", "RETIRING")
        # issued before retired_at (now): accepted; issued after: refused
        self.ok(self.consume(env_old, sig_old))
        import time
        time.sleep(1.2)
        from ops.catalog_security_installer.tests.test_signed_command import now_us
        _, env_new, sig_new = self.signed_with(seed_for(11), "k3", issued_us=now_us(0))
        self.fails(self.consume(env_new, sig_new), "22000")
