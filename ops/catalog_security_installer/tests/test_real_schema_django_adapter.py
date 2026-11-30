"""Stage 5 acceptance: the REAL Django adapter (catalog.services.signed_product_create) against the REAL installed schema,
connected as the Runtime role (pinmarket_runtime). CI-only (needs Django, GDAL, PostGIS, pgsodium); skipped everywhere else.

Environment provisioning mirrors the documented Runtime grants: USAGE on schema public; SELECT on seven read-only identity/Catalog tables plus stores_storemembership/stores_store for the shared navigation context processor; and SELECT/INSERT/UPDATE/DELETE only on django_session for Django's DB-backed session engine. Runtime gets NO DML on store navigation tables and NO INSERT on catalog_product here; Product creation therefore must use consume_signed_command.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, REPO, needs_db, real_only
from ops.catalog_security_installer.tests.test_key_registry import run, OPERATOR
from ops.catalog_security_installer.tests.test_signed_command import KEY_ADMIN, SEED, hx, make_signer

PROBE = str(REPO / "ops" / "catalog_security_installer" / "tests" / "django_adapter_probe.py")


@needs_db
@real_only
@unittest.skipIf(make_signer is None, "no Ed25519 signer available")
class RealDjangoAdapterTests(DbCase):
    def probe(self, mode, runtime=True, **extra):
        env = dict(os.environ)
        env.update({"DB_NAME": self.db, "DB_USER": "postgres", "DB_PASSWORD": os.environ.get("PGPASSWORD", ""),
                    "DB_HOST": os.environ.get("PGHOST", "localhost"), "DB_PORT": os.environ.get("PGPORT", "5432"),
                    "CATALOG_SIGNED_PRODUCT_CREATE_ENABLED": "0", "CATALOG_SIGNING_KEY_ID": "k1",
                    "CATALOG_SIGNER_SOCKET_PATH": getattr(self, "signer_socket_path", "")})
        env.update({k: str(v) for k, v in extra.items()})
        proc = subprocess.run([sys.executable, PROBE, mode], capture_output=True, text=True, env=env, cwd=str(REPO))
        self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def setUp(self):
        super().setUp()
        seeded = self.probe("seed")
        self.assertTrue(seeded["ok"], seeded)
        self.ids = {"PROBE_USER_ID": seeded["user_id"], "PROBE_OUTSIDER_ID": seeded["outsider_id"],
                    "PROBE_CATEGORY_ID": seeded["category_id"], "PROBE_OTHER_CATEGORY_ID": seeded["other_category_id"]}
        self.install()
        self.verify()
        self.pub, self.sign = make_signer(SEED)
        self.sql(f"CREATE ROLE {OPERATOR} LOGIN; GRANT {KEY_ADMIN} TO {OPERATOR} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE")
        self.addCleanup(lambda: h.sh(f"DROP ROLE IF EXISTS {OPERATOR}", check=False))
        proc = run(self.db, f"SELECT catalog_security.register_public_key('k1', {hx(self.pub)}, now() - interval '1 hour', now() + interval '1 day', 'django adapter test');"
                            "SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'django adapter test');",
                   session_user=OPERATOR, role=KEY_ADMIN)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # B4: versioned Runtime procedure -- read-only domain/identity/navigation SELECT grants plus narrowly scoped Django session DML
        proc = subprocess.run([h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f",
                               str(REPO / "ops" / "catalog_security_installer" / "staging" / "provision_runtime_v1.sql")],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.sql("REVOKE INSERT ON public.catalog_product FROM pinmarket_runtime")  # the proof also removes any legacy direct INSERT
        self._start_signer()

    def _start_signer(self):
        self._signer_tmp = tempfile.TemporaryDirectory(prefix="pm-catalog-signer-")
        root = Path(self._signer_tmp.name)
        seed_file = root / "seed"
        seed_file.write_bytes(SEED)
        os.chmod(seed_file, 0o600)
        # CI only: the synthetic test key is held by a root-owned test daemon;
        # the Django test process connects as the distinct unprivileged runner UID.
        subprocess.run(["sudo", "-n", "chown", "root:root", str(seed_file)], check=True)
        subprocess.run(["sudo", "-n", "chown", f"root:{os.getgid()}", str(root)], check=True)
        subprocess.run(["sudo", "-n", "chmod", "0750", str(root)], check=True)
        self.signer_socket_path = str(root / "command.sock")
        # The signer test process receives no Django or database credentials.
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        self.signer_process = subprocess.Popen(
            ["sudo", "-n", sys.executable, "-m", "catalog.security.signer_daemon",
             "--socket-path", self.signer_socket_path, "--seed-file", str(seed_file),
             "--key-id", "k1", "--allowed-uid", str(os.getuid()),
             "--allowed-gid", str(os.getgid())],
            cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(self._stop_signer)
        for _ in range(100):
            if Path(self.signer_socket_path).exists():
                return
            if self.signer_process.poll() is not None:
                out, err = self.signer_process.communicate()
                self.fail(f"CI signer daemon exited early: {out} {err}")
            time.sleep(0.05)
        self.fail("CI signer daemon socket did not become ready")

    def _stop_signer(self):
        process = getattr(self, "signer_process", None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        directory = getattr(self, "_signer_tmp", None)
        if directory is not None:
            subprocess.run(["sudo", "-n", "rm", "-rf", directory.name], check=False)
            directory.cleanup()

    def test_adapter_end_to_end_as_runtime(self):
        out = self.probe("scenarios", **self.ids)
        self.assertEqual(out["identity"], ["pinmarket_runtime", "pinmarket_runtime"])
        self.assertEqual(out["runtime_has_insert"], 0, "Runtime must have no direct INSERT on catalog_product in this proof")
        first, replay = out["first"], out["replay"]
        self.assertTrue(first["ok"], first)
        # caller-supplied command_id: the retry returns the SAME Product and creates nothing new
        self.assertEqual(replay, first)
        self.assertEqual(out["products_after_replay"], out["products_before"] + 1)
        self.assertEqual(out["history_rows"], 1)
        # no command_id => a fresh identity per call => distinct Products
        self.assertTrue(out["fresh_a"]["ok"] and out["fresh_b"]["ok"], out)
        self.assertNotEqual(out["fresh_a"]["product_id"], out["fresh_b"]["product_id"])
        # authorization
        self.assertEqual(out["outsider"], {"ok": False, "error": "PermissionDenied"})
        self.assertEqual(out["missing_category"]["ok"], False)
        # scope claim is re-decided by the database (PM001), signature/key failures are generic (22000)
        self.assertEqual(out["wrong_scope"], {"ok": False, "error": "SignedCommandRejected", "sqlstate": "PM001"})
        self.assertEqual(out["unknown_key"], {"ok": False, "error": "SignerRejected"})
        # create_product routes to the adapter (flag overridden in-process only) and is idempotent per command_id
        self.assertEqual(out["routed"][0], out["routed"][1])
        self.assertEqual(out["no_atomic"], "RuntimeError")
        self.assertEqual(out["form_create"], {
            "get_status": 200, "first_status": 200, "replay_status": 200,
            "changed_payload_status": 409, "product_delta": 1,
            "replay_delta": 0, "changed_payload_delta": 0,
        }, "the real Catalog form/session must preserve command_id and replay under Runtime")

    def test_replay_after_revocation_is_reauthorized_by_the_database(self):
        cid = uuid.uuid4()
        first = self.probe("call", PROBE_COMMAND_ID=cid, **self.ids)
        self.assertTrue(first["ok"], first)
        self.assertEqual(self.probe("call", PROBE_COMMAND_ID=cid, **self.ids), first)
        kind = self.q(
            "SELECT s.scope_type||':'||s.id FROM catalog_catalogroleassignment a JOIN catalog_catalogscope s ON s.id=a.scope_id "
            f"WHERE a.user_id={self.ids['PROBE_USER_ID']} AND a.is_active ORDER BY a.id LIMIT 1")
        code = {"GLOBAL": 1, "CATEGORY": 2, "ENTITY": 3}[kind.split(":")[0]]
        self.sql(f"UPDATE catalog_catalogroleassignment SET is_active=false, revoked_at=now(), revoked_by_id={self.ids['PROBE_USER_ID']} "
                 f"WHERE user_id={self.ids['PROBE_USER_ID']}")
        # bypass the adapter's own read-only hint so the DATABASE answers: 42501 -> PermissionDenied, no result leaked
        denied = self.probe("call", PROBE_COMMAND_ID=cid, PROBE_FORCE_SCOPE=f"{code}:{kind.split(':')[1]}", **self.ids)
        self.assertEqual(denied, {"ok": False, "error": "PermissionDenied"})


if __name__ == "__main__":
    unittest.main()
