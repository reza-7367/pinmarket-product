"""Stage 5 against the REAL Django-migrated Catalog schema (CI job `real-migrated-database`, PINMARKET_INSTALLER_FIXTURE=real).

Same production objects as the synthetic suite, but every table here is the real migrated one (real FKs, NOT NULLs, CHECKs,
the real trigger set on catalog_product, real authority tables seeded by the real bootstrap command).  Skipped - never
silently passed - everywhere else.  The actor/category are created by the Django probe; the authority that the Product
create must use is DISCOVERED from the database, not assumed.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import unittest
import uuid

from catalog.security.envelope import decode
from ops.catalog_security_installer import installer
from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, REPO, _snap, needs_db, real_only
from ops.catalog_security_installer.tests.test_key_registry import run, OPERATOR
from ops.catalog_security_installer.tests.test_signed_command import (
    KEY_ADMIN, RUNTIME, SEED, envelope_bytes, hx, make_signer, now_us)

PROBE = str(REPO / "ops" / "catalog_security_installer" / "tests" / "real_product_probe.py")
SCOPE_CODE = {"GLOBAL": 1, "CATEGORY": 2, "ENTITY": 3}


@needs_db
@real_only
@unittest.skipIf(make_signer is None, "no Ed25519 signer available")
class RealSchemaSignedCommandTests(DbCase):
    def setUp(self):
        super().setUp()
        env = dict(os.environ)
        env.update({"DB_NAME": self.db, "DB_USER": "postgres", "DB_PASSWORD": os.environ.get("PGPASSWORD", ""),
                    "DB_HOST": os.environ.get("PGHOST", "localhost"), "DB_PORT": os.environ.get("PGPORT", "5432"),
                    "CATALOG_SIGNED_PRODUCT_CREATE_ENABLED": "0"})
        proc = subprocess.run([sys.executable, PROBE, "seed"], capture_output=True, text=True, env=env, cwd=str(REPO))
        self.assertEqual(proc.returncode, 0, proc.stderr[-1500:])
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(out["ok"], out)
        self.user, self.category = out["user_id"], out["category_id"]
        self.install()
        self.verify()
        self.pub, self.sign = make_signer(SEED)
        self.sql(f"CREATE ROLE {OPERATOR} LOGIN; GRANT {KEY_ADMIN} TO {OPERATOR} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE")
        self.addCleanup(lambda: h.sh(f"DROP ROLE IF EXISTS {OPERATOR}", check=False))
        proc = run(self.db, f"SELECT catalog_security.register_public_key('k1', {hx(self.pub)}, now() - interval '1 hour', now() + interval '1 day', 'real-schema test');"
                            "SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'real-schema test');",
                   session_user=OPERATOR, role=KEY_ADMIN)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    # ---- helpers ------------------------------------------------------------------------------------------------
    def authority(self):
        row = self.q(
            "SELECT s.scope_type||'|'||s.id FROM public.catalog_catalogroleassignment a JOIN public.catalog_catalogscope s ON s.id = a.scope_id "
            "JOIN public.catalog_catalogrolepermission rp ON rp.role = a.role "
            "JOIN public.catalog_catalogpermission p ON p.id = rp.permission_id AND p.code = 'catalog.edit_draft' "
            f"WHERE a.user_id = {self.user} AND a.is_active AND (s.scope_type = 'GLOBAL' OR s.category_id = {self.category}) "
            "ORDER BY CASE s.scope_type WHEN 'ENTITY' THEN 1 WHEN 'CATEGORY' THEN 2 ELSE 3 END, a.id LIMIT 1")
        self.assertTrue(row, "the bootstrapped admin must hold catalog.edit_draft")
        kind, sid = row.split("|")
        return kind, int(sid)

    def signed(self, **kw):
        kw.setdefault("actor", self.user)
        kw.setdefault("target", ("CATEGORY", self.category))
        if "scope" not in kw:
            kw["scope"] = self.authority()
        env = envelope_bytes(**kw)
        return env, self.sign(env)

    def consume(self, env, sig, who=RUNTIME):
        return run(self.db, f"SELECT * FROM catalog_security.consume_signed_command({hx(env)}, {hx(sig)});", session_user=who)

    def ok(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def fails(self, proc, sqlstate, needle=""):
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"ERROR:  {sqlstate}:", proc.stderr)
        self.assertIn(needle, proc.stderr)

    def state(self):
        return self.q("SELECT (SELECT count(*) FROM public.catalog_product)||'|'||(SELECT count(*) FROM public.catalog_productcategoryassignment)||'|'"
                      "||(SELECT count(*) FROM catalog_security.command_ledger)||'|'||(SELECT count(*) FROM catalog_security.nonce_ledger)||'|'"
                      "||(SELECT count(*) FROM catalog_security.command_outcomes)")

    def popen(self, text, who=RUNTIME):
        proc = subprocess.Popen([h.PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", "-"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        proc.stdin.write(f"\\set VERBOSITY verbose\nSET SESSION AUTHORIZATION {who};\n{text}\n")
        proc.stdin.flush()
        return proc

    def finish(self, proc):
        out, err = proc.communicate(timeout=90)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)

    # ---- objects ----------------------------------------------------------------------------------------------------
    def test_production_objects_exist_with_the_exact_ownership_and_the_runtime_has_one_way_in(self):
        funcs = self.q("SELECT string_agg(proname, ',' ORDER BY proname) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'catalog_security'")
        for f in ("consume_signed_command", "verify_and_parse", "parse_envelope", "ed25519_verify", "key_is_eligible",
                  "lock_and_select_authority", "find_verification_key"):
            self.assertIn(f, funcs.split(","))
        self.assertNotIn("lock_product_create_authority", funcs)
        self.assertEqual(self.q("SELECT count(*) FROM pg_extension WHERE extname = 'pgsodium'"), "1")
        self.assertEqual(self.q("SELECT pg_get_userbyid(proowner)||':'||prosecdef FROM pg_proc WHERE proname = 'consume_signed_command'"), "pinmarket_verifier:true")
        self.assertEqual(self.q("SELECT pg_get_userbyid(proowner) FROM pg_proc WHERE proname = 'find_verification_key'"), "pinmarket_key_registry")
        self.assertEqual(self.q("SELECT string_agg(DISTINCT pg_get_userbyid(relowner), ',') FROM pg_class WHERE relnamespace = 'catalog_security'::regnamespace AND relname IN ('command_ledger','nonce_ledger','command_outcomes')"), "pinmarket_command_ledger")
        self.assertEqual(self.q("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'catalog_security.public_keys'::regclass"), "pinmarket_key_registry")
        self.assertEqual(self.q("SELECT has_function_privilege('pinmarket_runtime','catalog_security.consume_signed_command(bytea,bytea)','EXECUTE')::text"
                                "||has_function_privilege('pinmarket_runtime','catalog_security.verify_and_parse(bytea,bytea,boolean)','EXECUTE')::text"
                                "||has_function_privilege('pinmarket_runtime','catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea)','EXECUTE')::text"),
                         "truefalsefalse")
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace AND has_function_privilege('public', p.oid, 'EXECUTE')"), "0")

    # ---- the production path -------------------------------------------------------------------------------------
    def test_runtime_creates_a_real_product_with_real_history_and_ledger_rows_atomically(self):
        command = uuid.uuid4()
        env, sig = self.signed(command=command)
        out = self.ok(self.consume(env, sig)).split("|")
        self.assertEqual((out[0], out[3]), ("PRODUCT", "f"))
        self.assertEqual(self.state(), "1|1|1|1|1")
        self.assertEqual(self.q(f"SELECT category_id||'|'||created_by_id||'|'||lifecycle_status||'|'||(created_at IS NOT NULL)::text||'|'||coalesce(current_published_revision_id::text,'null')||'|'||coalesce(lifecycle_changed_at::text,'null') FROM public.catalog_product WHERE id = {out[1]}"),
                         f"{self.category}|{self.user}|ACTIVE|true|null|null")
        self.assertEqual(self.q(f"SELECT assignment_type||'|'||category_id||'|'||assigned_by_id||'|'||product_id FROM public.catalog_productcategoryassignment WHERE id = {out[2]}"),
                         f"INITIAL|{self.category}|{self.user}|{out[1]}")
        self.assertEqual(self.q("SELECT command_id::text FROM catalog_security.command_ledger"), str(command))
        self.assertEqual(self.q("SELECT result_entity_type||'|'||result_entity_id||'|'||result_history_id FROM catalog_security.command_outcomes"), f"3|{out[1]}|{out[2]}")
        self.assertEqual(self.q("SELECT encode(envelope_digest,'hex') FROM catalog_security.nonce_ledger"), hashlib.sha256(env).hexdigest())

    def test_replay_returns_the_recorded_result_without_a_write_and_reauthorizes_on_the_ledger_category(self):
        scope = self.authority()   # captured before the revocation below removes it
        env, sig = self.signed(scope=scope)
        first = self.ok(self.consume(env, sig)).split("|")
        before = (self.state(), _snap(self.db))
        again = self.ok(self.consume(env, sig)).split("|")
        self.assertEqual(again, [first[0], first[1], first[2], "t"])
        self.assertEqual((self.state(), _snap(self.db)), before)
        # authority revoked (the real revocation-consistency CHECK is respected by using the real columns)
        self.sql(f"UPDATE public.catalog_catalogroleassignment SET is_active = false, revoked_at = now(), revoked_by_id = {self.user} WHERE user_id = {self.user}")
        self.fails(self.consume(env, sig), "42501", "not authorized")
        self.assertEqual(self.state(), "1|1|1|1|1")
        # RP-2 order: identity -> digest -> nonce -> authorization, so conflicts are reported even though authority is gone
        env2, sig2 = self.signed(command=decode(env).command_id, nonce=decode(env).nonce, payload=uuid.uuid4().bytes, scope=scope)
        self.fails(self.consume(env2, sig2), "23505", "conflicts with a different recorded request")
        env3, sig3 = self.signed(command=decode(env).command_id, payload=decode(env).payload, scope=scope)
        self.fails(self.consume(env3, sig3), "23505", "nonce does not match")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_denials_are_generic_and_leave_nothing_behind(self):
        env, sig = self.signed(actor=self.user + 1000)
        self.fails(self.consume(env, sig), "42501", "not authorized")
        env, sig = self.signed(target=("CATEGORY", self.category + 1000))
        self.fails(self.consume(env, sig), "23503")
        kind, sid = self.authority()
        env, sig = self.signed(scope=("CATEGORY" if kind == "GLOBAL" else "GLOBAL", sid))
        self.fails(self.consume(env, sig), "PM001", "scope_mismatch")
        self.sql(f"UPDATE accounts_user SET is_active = false WHERE id = {self.user}")
        env, sig = self.signed()
        self.fails(self.consume(env, sig), "42501", "not authorized")
        self.assertEqual(self.state(), "0|0|0|0|0")

    def test_bad_signatures_and_keys_fail_with_the_generic_error(self):
        env, sig = self.signed()
        bad = bytearray(sig)
        bad[0] ^= 1
        self.fails(self.consume(env, bytes(bad)), "22000", "signed command verification failed")
        self.fails(self.consume(env[:-1] + bytes([env[-1] ^ 1]), sig), "22000", "signed command verification failed")
        self.fails(self.consume(*self.signed(key_id="nokey")), "22000", "signed command verification failed")
        proc = run(self.db, "SELECT catalog_security.transition_key_status('k1', 'REVOKED', 'x');", session_user=OPERATOR, role=KEY_ADMIN)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.fails(self.consume(env, sig), "22000", "signed command verification failed")
        self.assertEqual(self.state(), "0|0|0|0|0")

    def test_failure_injected_into_every_real_step_rolls_everything_back(self):
        inject = ("CREATE FUNCTION public.zz_fail() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected failure' USING ERRCODE = 'XX001'; END $$;"
                  "CREATE TRIGGER zz_fail {when} ON {table} FOR EACH ROW EXECUTE FUNCTION public.zz_fail();")
        for when, table in (("BEFORE INSERT", "public.catalog_product"), ("BEFORE INSERT", "public.catalog_productcategoryassignment"),
                            ("BEFORE INSERT", "catalog_security.nonce_ledger"), ("BEFORE INSERT", "catalog_security.command_outcomes"),
                            ("AFTER INSERT", "catalog_security.command_outcomes")):
            self.sql(inject.format(when=when, table=table))
            env, sig = self.signed()
            self.fails(self.consume(env, sig), "XX001", "injected failure")
            self.assertEqual(self.state(), "0|0|0|0|0", (when, table))
            self.sql(f"DROP TRIGGER zz_fail ON {table}; DROP FUNCTION public.zz_fail()")
        env, sig = self.signed()
        self.ok(self.consume(env, sig))
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_the_real_trigger_set_and_guards_still_apply_to_the_verifier_path(self):
        # a Product can only be created through the one entry point: direct DML by every non-owner identity is denied
        for who in (RUNTIME, "pinmarket_migrator", "pinmarket_verifier"):
            proc = run(self.db, f"INSERT INTO public.catalog_productcategoryassignment (assignment_type, event_id, created_at, assigned_by_id, product_id, category_id) "
                                f"VALUES ('INITIAL', gen_random_uuid(), now(), {self.user}, 1, {self.category});", session_user=who)
            self.assertNotEqual(proc.returncode, 0, who)
            self.assertIn("permission denied", proc.stderr)
        for stmt in ("UPDATE public.catalog_product SET category_id = category_id", "DELETE FROM public.catalog_product",
                     "UPDATE public.catalog_catalogroleassignment SET is_active = false", "UPDATE public.accounts_user SET is_active = false",
                     "SELECT * FROM catalog_security.public_keys", "SELECT * FROM catalog_security.command_ledger"):
            proc = run(self.db, stmt, session_user="pinmarket_verifier")
            self.assertNotEqual(proc.returncode, 0, stmt)
            self.assertIn("permission denied", proc.stderr)
        self.assertEqual(self.q("SELECT string_agg(tgname, ',' ORDER BY tgname COLLATE \"C\") FROM pg_trigger WHERE tgrelid = 'public.catalog_product'::regclass AND NOT tgisinternal"),
                         "catalog_product_category_immutable,catalog_product_category_initial_assignment,catalog_product_current_revision_context_guard,catalog_product_current_revision_guard,catalog_product_lifecycle_guard")

    # ---- real two-connection concurrency -------------------------------------------------------------------------
    def test_same_command_concurrently_creates_exactly_one_real_product(self):
        command, nonce = uuid.uuid4(), uuid.uuid4().bytes
        env, sig = self.signed(command=command, nonce=nonce)
        sql = f"SELECT * FROM catalog_security.consume_signed_command({hx(env)}, {hx(sig)});"
        a = self.popen(f"BEGIN;\n{sql}\nSELECT pg_sleep(2);\nCOMMIT;")
        time.sleep(1.0)
        b = self.consume(env, sig)
        a = self.finish(a)
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertTrue(a.stdout.strip().splitlines()[0].endswith("|f"), a.stdout)
        self.assertTrue(self.ok(b).endswith("|t"))
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_head_to_head_creators_for_one_command_never_duplicate(self):
        for _ in range(2):
            env, sig = self.signed()
            sql = f"SELECT * FROM catalog_security.consume_signed_command({hx(env)}, {hx(sig)});"
            res = [self.finish(p) for p in [self.popen(sql) for _ in range(3)]]
            self.assertTrue(all(r.returncode == 0 for r in res), [r.stderr for r in res])
            self.assertEqual(sum(1 for r in res if r.stdout.strip().endswith("|f")), 1)
        self.assertEqual(self.state(), "2|2|2|2|2")

    def test_authority_revoked_concurrently_is_re_evaluated_after_the_row_lock_wait(self):
        env, sig = self.signed()
        a = self.popen("BEGIN;\nUPDATE public.catalog_catalogroleassignment SET is_active = false, revoked_at = now(), "
                       f"revoked_by_id = {self.user} WHERE user_id = {self.user};\nSELECT pg_sleep(2);\nCOMMIT;", who="postgres")
        time.sleep(1.0)
        b = self.consume(env, sig)
        self.assertEqual(self.finish(a).returncode, 0)
        self.fails(b, "42501", "not authorized")
        self.assertEqual(self.state(), "0|0|0|0|0")

    def test_key_revocation_in_flight_is_honoured_and_never_deadlocks(self):
        env, sig = self.signed()
        a = subprocess.Popen([h.PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", "-"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        a.stdin.write(f"SET SESSION AUTHORIZATION {OPERATOR};\nSET ROLE {KEY_ADMIN};\nBEGIN;\n"
                      "SELECT catalog_security.transition_key_status('k1', 'REVOKED', 'x');\nSELECT pg_sleep(2);\nCOMMIT;\n")
        a.stdin.flush()
        time.sleep(1.0)
        b = self.consume(env, sig)
        a_res = self.finish(a)
        self.assertEqual(a_res.returncode, 0, a_res.stderr)
        self.fails(b, "22000", "signed command verification failed")
        self.assertEqual(self.state(), "0|0|0|0|0")


if __name__ == "__main__":
    unittest.main()
