"""Stage 3 (Amendment 001 step 3): signing-key registry tests -- groups G (key lifecycle) and H (installer drift / upgrade).

They run on whichever fixture is configured (synthetic or the real Django-migrated schema) because the registry only
lives in schema `catalog_security`.  No cryptography is exercised here (Stage 5); these tests prove the schema, the
lifecycle graph, authorization, append-only behaviour, audit atomicity and drift detection of a DISPOSABLE PostgreSQL
database.  They are not production evidence.
"""
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from ops.catalog_security_installer import installer
from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, PKG, REPO, _snap, needs_db

OPERATOR = "pinmarket_key_operator"
WINDOW = "now() - interval '1 minute', now() + interval '1 day'"


def key(n):
    return f"decode(repeat('{n:02x}', 32), 'hex')"


def run(db, text, session_user=None, role=None):
    pre = "\\set VERBOSITY verbose\n"
    if session_user:
        pre += f"SET SESSION AUTHORIZATION {session_user};\n"
    if role:
        pre += f"SET ROLE {role};\n"
    return subprocess.run([h.PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", db, "-f", "-"],
                          input=pre + text + "\n", capture_output=True, text=True)


class RegistryCase(DbCase):
    def setUp(self):
        super().setUp()
        self.install()
        self.verify()
        self.sql(f"CREATE ROLE {OPERATOR} LOGIN")
        self.sql(f"GRANT pinmarket_key_admin TO {OPERATOR} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE")
        self.addCleanup(lambda: h.sh(f"DROP ROLE IF EXISTS {OPERATOR}", check=False))
        self.addCleanup(lambda: h.sh("DROP ROLE IF EXISTS zz_rogue_admin", check=False))

    def admin(self, text):
        return run(self.db, text, session_user=OPERATOR, role="pinmarket_key_admin")

    def register(self, key_id="k1", n=1, window=WINDOW, reason="'initial registration'"):
        return self.admin(f"SELECT catalog_security.register_public_key('{key_id}', {key(n)}, {window}, {reason});")

    def transition(self, key_id, status, reason="'operator action'"):
        return self.admin(f"SELECT catalog_security.transition_key_status('{key_id}', '{status}', {reason});")

    def assertOk(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def assertFails(self, proc, sqlstate, needle=""):
        self.assertNotEqual(proc.returncode, 0, f"expected failure {sqlstate}; stdout={proc.stdout}")
        self.assertIn(f"ERROR:  {sqlstate}:", proc.stderr)
        self.assertIn(needle, proc.stderr)

    def counts(self):
        return self.q("SELECT (SELECT count(*) FROM catalog_security.public_keys)||'|'||(SELECT count(*) FROM catalog_security.key_audit_log)")


@needs_db
class KeyLifecycleTests(RegistryCase):
    def test_register_creates_pending_key_and_one_audit_row(self):
        audit_id = self.assertOk(self.register())
        self.assertRegex(audit_id, r"^\d+$")
        self.assertEqual(self.q("SELECT status||'|'||algorithm||'|'||octet_length(public_key)||'|'||(activated_at IS NULL)::int||(retired_at IS NULL)::int||(revoked_at IS NULL)::int "
                                "FROM catalog_security.public_keys WHERE key_id = 'k1'"), "PENDING|Ed25519|32|111")
        self.assertEqual(self.q("SELECT operation||'|'||coalesce(old_status,'-')||'|'||new_status||'|'||operator_session_user||'|'||reason||'|'||(public_key_sha256 = sha256(" + key(1) + "))::text "
                                "||'|'||(txid > 0)::text||'|'||(backend_pid > 0)::text FROM catalog_security.key_audit_log"),
                         f"REGISTER|-|PENDING|{OPERATOR}|initial registration|true|true|true")
        self.verify()

    def test_full_lifecycle_with_audit_trail(self):
        self.assertOk(self.register())
        for status in ("ACTIVE", "RETIRING", "REVOKED"):
            self.assertOk(self.transition("k1", status))
        self.assertEqual(self.q("SELECT status||'|'||(activated_at IS NOT NULL)::int||(retired_at IS NOT NULL)::int||(revoked_at IS NOT NULL)::int "
                                "FROM catalog_security.public_keys"), "REVOKED|111")
        self.assertEqual(self.q("SELECT string_agg(coalesce(old_status,'-')||'>'||new_status, ',' ORDER BY audit_id) FROM catalog_security.key_audit_log"),
                         "->PENDING,PENDING>ACTIVE,ACTIVE>RETIRING,RETIRING>REVOKED")
        self.verify()

    def test_revocation_is_allowed_from_every_non_terminal_state(self):
        for i, path in enumerate((("REVOKED",), ("ACTIVE", "REVOKED"), ("ACTIVE", "RETIRING", "REVOKED")), start=1):
            self.assertOk(self.register(f"k{i}", i))
            for status in path:
                self.assertOk(self.transition(f"k{i}", status))
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.public_keys WHERE status = 'REVOKED' AND revoked_at IS NOT NULL"), "3")
        self.verify()

    def test_multiple_active_keys_are_allowed_for_rotation(self):
        for i in (1, 2):
            self.assertOk(self.register(f"k{i}", i))
            self.assertOk(self.transition(f"k{i}", "ACTIVE"))
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.public_keys WHERE status = 'ACTIVE'"), "2")

    def test_duplicate_registration_is_rejected_and_leaves_no_trace(self):
        self.assertOk(self.register("k1", 1))
        self.assertFails(self.register("k1", 2), "23505", "public_keys_pkey")             # same key_id
        self.assertFails(self.register("k2", 1), "23505", "public_keys_public_key_key")   # same key material
        self.assertEqual(self.counts(), "1|1")

    def test_registration_input_validation(self):
        bad = [
            ("'bad id'", key(1), WINDOW, "'r'"), ("''", key(1), WINDOW, "'r'"), ("'-x'", key(1), WINDOW, "'r'"),
            ("'" + "a" * 65 + "'", key(1), WINDOW, "'r'"),
            ("'k'", "decode(repeat('01', 31), 'hex')", WINDOW, "'r'"), ("'k'", "decode(repeat('01', 33), 'hex')", WINDOW, "'r'"),
            ("'k'", "decode(repeat('00', 32), 'hex')", WINDOW, "'r'"), ("'k'", "NULL", WINDOW, "'r'"),
            ("NULL", key(1), WINDOW, "'r'"),
            ("'k'", key(1), "now(), now()", "'r'"), ("'k'", key(1), "now(), now() - interval '1 day'", "'r'"),
            ("'k'", key(1), "now() - interval '2 days', now() - interval '1 day'", "'r'"),     # already expired
            ("'k'", key(1), "NULL, now() + interval '1 day'", "'r'"),
            ("'k'", key(1), WINDOW, "''"), ("'k'", key(1), WINDOW, "'   '"), ("'k'", key(1), WINDOW, "NULL"),
            ("'k'", key(1), WINDOW, "'" + "r" * 501 + "'"),
        ]
        for key_id, material, window, reason in bad:
            proc = self.admin(f"SELECT catalog_security.register_public_key({key_id}, {material}, {window}, {reason});")
            self.assertFails(proc, "22023")
        self.assertEqual(self.counts(), "0|0")

    def test_invalid_transitions_are_rejected(self):
        self.assertOk(self.register("k1", 1))
        self.assertFails(self.transition("k1", "RETIRING"), "23514", "PENDING -> RETIRING")
        self.assertFails(self.transition("k1", "PENDING"), "22023")
        self.assertFails(self.transition("k1", "BOGUS"), "22023")
        self.assertFails(self.transition("nope", "ACTIVE"), "P0002")
        self.assertFails(self.transition("k1", "ACTIVE", "''"), "22023")
        self.assertOk(self.transition("k1", "ACTIVE"))
        self.assertFails(self.transition("k1", "ACTIVE"), "23514", "ACTIVE -> ACTIVE")
        self.assertOk(self.transition("k1", "RETIRING"))
        self.assertFails(self.transition("k1", "ACTIVE"), "23514", "RETIRING -> ACTIVE")
        self.assertOk(self.transition("k1", "REVOKED"))
        for target in ("ACTIVE", "RETIRING", "REVOKED"):
            self.assertFails(self.transition("k1", target), "23514", "REVOKED ->")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.key_audit_log"), "4")   # only the valid actions are audited

    def test_expired_key_cannot_be_activated(self):
        self.assertOk(self.register("k1", 1, window="now() - interval '1 minute', now() + interval '1 second'"))
        time.sleep(1.4)
        self.assertFails(self.transition("k1", "ACTIVE"), "22023", "expired")
        self.assertEqual(self.q("SELECT status FROM catalog_security.public_keys"), "PENDING")
        self.assertOk(self.transition("k1", "REVOKED"))   # an expired key can still be revoked

    def test_function_result_never_exposes_key_material(self):
        out = self.assertOk(self.register())
        self.assertNotIn("abab", out)


@needs_db
class KeyAuthorizationTests(RegistryCase):
    def test_runtime_migrator_and_writer_cannot_reach_any_key_object(self):
        self.assertOk(self.register())
        for who in ("pinmarket_runtime", "pinmarket_migrator", "pinmarket_initial_history_writer", "pinmarket_verifier"):
            for stmt in (f"SELECT catalog_security.register_public_key('x', {key(9)}, {WINDOW}, 'r');",
                         "SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'r');",
                         "SELECT * FROM catalog_security.public_keys;", "SELECT * FROM catalog_security.key_audit_log;",
                         "INSERT INTO catalog_security.public_keys (key_id, public_key, not_before, not_after) "
                         f"VALUES ('x', {key(9)}, now(), now() + interval '1 day');",
                         "UPDATE catalog_security.public_keys SET status = 'REVOKED';", "DELETE FROM catalog_security.key_audit_log;",
                         "TRUNCATE catalog_security.public_keys, catalog_security.key_audit_log;"):
                self.assertFails(run(self.db, stmt, session_user=who), "42501", "permission denied")
        self.assertEqual(self.counts(), "1|1")

    def test_key_admin_has_no_direct_table_privileges(self):
        self.assertOk(self.register())
        for stmt in ("SELECT * FROM catalog_security.public_keys;", "SELECT * FROM catalog_security.key_audit_log;",
                     "UPDATE catalog_security.public_keys SET status = 'REVOKED';",
                     "DELETE FROM catalog_security.key_audit_log;",
                     "TRUNCATE catalog_security.key_audit_log;",
                     f"INSERT INTO catalog_security.public_keys (key_id, public_key, not_before, not_after) VALUES ('x', {key(9)}, now(), now() + interval '1 day');",
                     "SELECT * FROM catalog_security.installer_state;"):
            self.assertFails(self.admin(stmt), "42501", "permission denied")
        self.assertEqual(self.counts(), "1|1")

    def test_function_refuses_a_session_that_is_not_a_key_admin_member(self):
        # defence in depth: even a role that was (wrongly) given EXECUTE must be a member of pinmarket_key_admin
        self.sql("CREATE ROLE zz_rogue_admin LOGIN")
        self.sql("GRANT USAGE ON SCHEMA catalog_security TO zz_rogue_admin")
        self.sql("GRANT EXECUTE ON FUNCTION catalog_security.register_public_key(text, bytea, timestamptz, timestamptz, text), "
                 "catalog_security.transition_key_status(text, text, text) TO zz_rogue_admin")
        self.assertFails(run(self.db, f"SELECT catalog_security.register_public_key('x', {key(9)}, {WINDOW}, 'r');", session_user="zz_rogue_admin"),
                         "42501", "requires membership of pinmarket_key_admin")
        self.assertOk(self.register())
        self.assertFails(run(self.db, "SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'r');", session_user="zz_rogue_admin"),
                         "42501", "requires membership")
        self.assertEqual(self.counts(), "1|1")
        self.assertIn("VERIFY FAILED", self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify).__str__())   # the extra grant is drift

    def test_operator_must_switch_role_and_is_audited_under_the_session_identity(self):
        # M2 is ADMIN FALSE / INHERIT FALSE / SET TRUE: without SET ROLE the operator has no EXECUTE
        self.assertFails(run(self.db, f"SELECT catalog_security.register_public_key('k1', {key(1)}, {WINDOW}, 'r');", session_user=OPERATOR),
                         "42501", "permission denied")
        self.assertOk(self.register())
        self.assertEqual(self.q("SELECT operator_session_user FROM catalog_security.key_audit_log"), OPERATOR)

    def test_guard_rules_still_apply_to_the_registry_role_itself(self):
        self.assertOk(self.register())
        for stmt, sqlstate, needle in (
                ("UPDATE catalog_security.public_keys SET public_key = " + key(7) + ";", "42501", "immutable"),
                ("UPDATE catalog_security.public_keys SET key_id = 'other';", "42501", "immutable"),
                ("UPDATE catalog_security.public_keys SET algorithm = 'RSA';", "42501", "immutable"),
                ("UPDATE catalog_security.public_keys SET not_after = not_after + interval '1 year';", "42501", "immutable"),
                ("UPDATE catalog_security.public_keys SET registered_at = now();", "42501", "immutable"),
                ("UPDATE catalog_security.public_keys SET revoked_at = now();", "42501", "only a status transition"),
                ("UPDATE catalog_security.public_keys SET status = 'RETIRING';", "23514", "invalid signing-key lifecycle transition"),
                ("DELETE FROM catalog_security.public_keys;", "42501", "append-only"),
                ("UPDATE catalog_security.key_audit_log SET reason = 'edited';", "42501", "append-only"),
                ("DELETE FROM catalog_security.key_audit_log;", "42501", "append-only")):
            self.assertFails(run(self.db, stmt, role="pinmarket_key_registry"), sqlstate, needle)
        self.assertEqual(self.q("SELECT status FROM catalog_security.public_keys"), "PENDING")

    def test_direct_mutation_by_a_superuser_is_blocked_by_the_identity_guards(self):
        self.assertOk(self.register())
        for stmt, needle in (
                ("UPDATE catalog_security.public_keys SET public_key = " + key(7) + ";", "only by the key API"),
                ("UPDATE catalog_security.public_keys SET status = 'REVOKED', revoked_at = now();", "only by the key API"),
                ("DELETE FROM catalog_security.public_keys;", "only by the key API"),
                (f"INSERT INTO catalog_security.public_keys (key_id, public_key, not_before, not_after) VALUES ('x', {key(9)}, now(), now() + interval '1 day');", "only by the key API"),
                ("TRUNCATE catalog_security.public_keys CASCADE;", "append-only"),
                ("UPDATE catalog_security.key_audit_log SET reason = 'edited';", "append-only"),
                ("DELETE FROM catalog_security.key_audit_log;", "append-only"),
                ("TRUNCATE catalog_security.key_audit_log;", "append-only"),
                ("UPDATE catalog_security.installer_state SET installer_version = 9;", "append-only")):
            self.assertFails(run(self.db, stmt), "42501", needle)
        self.assertEqual(self.q("SELECT status FROM catalog_security.public_keys"), "PENDING")
        self.assertEqual(self.counts(), "1|1")
        self.verify()


@needs_db
class KeyAuditAtomicityTests(RegistryCase):
    def test_key_change_without_a_paired_audit_row_cannot_commit(self):
        reg = "pinmarket_key_registry"
        self.assertFails(run(self.db, f"INSERT INTO catalog_security.public_keys (key_id, public_key, not_before, not_after) VALUES ('x', {key(5)}, now(), now() + interval '1 day');", role=reg),
                         "23514", "no paired key_audit_log row")
        self.assertOk(self.register())
        # a legal transition done directly (no audit row) is also refused at commit
        self.assertFails(run(self.db, "UPDATE catalog_security.public_keys SET status = 'ACTIVE', activated_at = clock_timestamp() WHERE key_id = 'k1';", role=reg),
                         "23514", "no paired key_audit_log row")
        self.assertEqual(self.q("SELECT status FROM catalog_security.public_keys"), "PENDING")
        self.assertEqual(self.counts(), "1|1")

    def test_mismatched_audit_row_does_not_satisfy_the_pairing(self):
        proc = run(self.db, f"""BEGIN;
            INSERT INTO catalog_security.public_keys (key_id, public_key, not_before, not_after) VALUES ('x', {key(5)}, now(), now() + interval '1 day');
            INSERT INTO catalog_security.key_audit_log (key_id, operation, old_status, new_status, reason, public_key_sha256, operator_session_user, backend_pid, txid, occurred_at)
              VALUES ('x', 'TRANSITION', 'PENDING', 'ACTIVE', 'wrong shape', sha256({key(5)}), 'someone', 1, txid_current(), now());
            COMMIT;""", role="pinmarket_key_registry")
        self.assertFails(proc, "23514", "no paired key_audit_log row")
        self.assertEqual(self.counts(), "0|0")

    def test_failure_after_the_state_change_rolls_back_key_and_audit_together(self):
        proc = run(self.db, f"""SET ROLE pinmarket_key_admin;
            BEGIN;
            SELECT catalog_security.register_public_key('k1', {key(1)}, {WINDOW}, 'r');
            SELECT 1/0;
            COMMIT;""")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.counts(), "0|0")

    def test_rolled_back_transition_leaves_no_audit_row(self):
        self.assertOk(self.register())
        self.assertOk(self.admin("BEGIN; SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'r'); ROLLBACK;"))
        self.assertEqual(self.q("SELECT status FROM catalog_security.public_keys"), "PENDING")
        self.assertEqual(self.counts(), "1|1")

    def test_two_transitions_in_one_transaction_are_each_audited(self):
        self.assertOk(self.register())
        self.assertOk(self.admin("BEGIN; SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'a'); "
                                 "SELECT catalog_security.transition_key_status('k1', 'RETIRING', 'b'); COMMIT;"))
        self.assertEqual(self.counts(), "1|3")
        self.verify()


@needs_db
class KeyConcurrencyTests(RegistryCase):
    def _two(self, first, second, delay=0.6):
        a = subprocess.Popen([h.PSQL, "-X", "-q", "-At", "-d", self.db, "-f", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        a.stdin.write("\\set VERBOSITY verbose\nSET SESSION AUTHORIZATION %s;\nSET ROLE pinmarket_key_admin;\n%s\n" % (OPERATOR, first))
        a.stdin.flush()
        time.sleep(delay)
        b = self.admin(second)
        out_a = a.communicate()   # communicate() closes stdin itself
        return a.returncode, out_a, b

    def test_concurrent_duplicate_registration_creates_exactly_one_key(self):
        first = (f"BEGIN; SELECT catalog_security.register_public_key('k1', {key(1)}, {WINDOW}, 'A'); SELECT pg_sleep(1.5); COMMIT;")
        rc, _, b = self._two(first, f"SELECT catalog_security.register_public_key('k1', {key(1)}, {WINDOW}, 'B');")
        self.assertEqual(rc, 0)
        self.assertFails(b, "23505", "public_keys_pkey")
        self.assertEqual(self.counts(), "1|1")
        self.assertEqual(self.q("SELECT reason FROM catalog_security.key_audit_log"), "A")

    def test_concurrent_transitions_serialise_and_the_loser_sees_the_new_state(self):
        self.assertOk(self.register())
        first = "BEGIN; SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'A'); SELECT pg_sleep(1.5); COMMIT;"
        rc, _, b = self._two(first, "SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'B');")
        self.assertEqual(rc, 0)
        self.assertFails(b, "23514", "ACTIVE -> ACTIVE")
        self.assertEqual(self.counts(), "1|2")

    def test_revocation_waits_for_an_in_flight_activation(self):
        self.assertOk(self.register())
        first = "BEGIN; SELECT catalog_security.transition_key_status('k1', 'ACTIVE', 'A'); SELECT pg_sleep(1.5); COMMIT;"
        rc, _, b = self._two(first, "SELECT catalog_security.transition_key_status('k1', 'REVOKED', 'B');")
        self.assertEqual(rc, 0)
        self.assertEqual(b.returncode, 0, b.stderr)
        self.assertEqual(self.q("SELECT string_agg(coalesce(old_status,'-')||'>'||new_status, ',' ORDER BY audit_id) FROM catalog_security.key_audit_log"),
                         "->PENDING,PENDING>ACTIVE,ACTIVE>REVOKED")


@needs_db
class KeyRegistryDriftTests(RegistryCase):
    """Every mutation is applied as superuser after a clean install; verify must report it, change nothing, and
    re-running install must not repair it."""

    def assertDrift(self, mutation, *needles):
        self.sql(mutation)
        before = _snap(self.db)
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        for needle in needles:
            self.assertIn(needle, str(err))
        self.assertEqual(_snap(self.db), before, "verify must never change the database")
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertEqual(_snap(self.db), before, "install re-run must not self-heal")

    def test_missing_audit_pairing_trigger(self):
        self.assertDrift("DROP TRIGGER public_keys_audit_pairing ON catalog_security.public_keys", "public_keys_audit_pairing")

    def test_disabled_guard_trigger(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys DISABLE TRIGGER public_keys_guard", "public_keys_guard", "definition drift")

    def test_pairing_trigger_made_immediate(self):
        self.assertDrift("DROP TRIGGER public_keys_audit_pairing ON catalog_security.public_keys; "
                         "CREATE CONSTRAINT TRIGGER public_keys_audit_pairing AFTER INSERT OR UPDATE ON catalog_security.public_keys "
                         "FOR EACH ROW EXECUTE FUNCTION catalog_security.public_keys_audit_pairing_fn()", "public_keys_audit_pairing", "definition drift")

    def test_audit_append_only_trigger_removed(self):
        self.assertDrift("DROP TRIGGER key_audit_log_no_update_delete ON catalog_security.key_audit_log", "key_audit_log_no_update_delete")

    def test_unexpected_trigger_added(self):
        self.assertDrift("CREATE TRIGGER zz_extra BEFORE INSERT ON catalog_security.key_audit_log FOR EACH ROW EXECUTE FUNCTION catalog_security.append_only_guard_fn()",
                         "zz_extra", "unexpected trigger")

    def test_function_body_drift(self):
        self.assertDrift("CREATE OR REPLACE FUNCTION catalog_security.public_keys_guard_fn() RETURNS trigger LANGUAGE plpgsql "
                         "SET search_path = pg_catalog, pg_temp AS $b$ BEGIN RETURN NEW; END; $b$", "public_keys_guard_fn", "body hash expected")

    def test_api_function_body_drift_with_attributes_intact(self):
        self.assertDrift("CREATE OR REPLACE FUNCTION catalog_security.transition_key_status(p_key_id text, p_new_status text, p_reason text) "
                         "RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, catalog_security, pg_temp "
                         "AS $b$ BEGIN RETURN 0; END; $b$", "transition_key_status", "body hash expected")

    def test_api_function_search_path_and_security_drift(self):
        self.assertDrift("ALTER FUNCTION catalog_security.register_public_key(text, bytea, timestamptz, timestamptz, text) SET search_path = public",
                         "register_public_key", "proconfig")
        self.assertDrift("ALTER FUNCTION catalog_security.transition_key_status(text, text, text) SECURITY INVOKER",
                         "transition_key_status", "SECURITY DEFINER expected true got f")

    def test_function_owner_drift(self):
        self.assertDrift("ALTER FUNCTION catalog_security.register_public_key(text, bytea, timestamptz, timestamptz, text) OWNER TO pinmarket_owner",
                         "register_public_key", "owner expected pinmarket_key_registry")

    def test_execute_granted_to_runtime_or_public(self):
        self.assertDrift("GRANT EXECUTE ON FUNCTION catalog_security.register_public_key(text, bytea, timestamptz, timestamptz, text) TO pinmarket_runtime",
                         "register_public_key", "ACL expected")

    def test_execute_granted_to_public(self):
        self.assertDrift("GRANT EXECUTE ON FUNCTION catalog_security.transition_key_status(text, text, text) TO PUBLIC", "transition_key_status", "ACL expected")

    def test_key_admin_loses_execute(self):
        self.assertDrift("REVOKE EXECUTE ON FUNCTION catalog_security.transition_key_status(text, text, text) FROM pinmarket_key_admin",
                         "transition_key_status", "ACL expected")

    def test_table_privilege_granted_to_runtime(self):
        self.assertDrift("GRANT SELECT ON catalog_security.public_keys TO pinmarket_runtime", "public_keys", "ACL drift")

    def test_table_privilege_granted_to_key_admin(self):
        self.assertDrift("GRANT UPDATE ON catalog_security.key_audit_log TO pinmarket_key_admin", "key_audit_log", "ACL drift")

    def test_schema_usage_revoked_from_runtime(self):
        self.assertDrift("REVOKE USAGE ON SCHEMA catalog_security FROM pinmarket_runtime", "schema catalog_security: ACL expected")

    def test_table_owner_drift(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys OWNER TO pinmarket_owner", "public_keys", "owner expected pinmarket_key_registry")

    def test_check_constraint_dropped(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys DROP CONSTRAINT public_keys_public_key_shape", "public_keys_public_key_shape")

    def test_check_constraint_weakened(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys DROP CONSTRAINT public_keys_algorithm_check; "
                         "ALTER TABLE catalog_security.public_keys ADD CONSTRAINT public_keys_algorithm_check CHECK (algorithm IN ('Ed25519', 'RSA'))",
                         "constraint definitions drift")

    def test_unique_key_material_constraint_dropped(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys DROP CONSTRAINT public_keys_public_key_key", "public_keys_public_key_key")

    def test_foreign_key_dropped(self):
        self.assertDrift("ALTER TABLE catalog_security.key_audit_log DROP CONSTRAINT key_audit_log_key_id_fkey", "key_audit_log_key_id_fkey")

    def test_extra_column_added(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys ADD COLUMN note text", "column definitions drift")

    def test_column_default_changed(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys ALTER COLUMN status SET DEFAULT 'ACTIVE'", "column definitions drift")

    def test_extra_index_added(self):
        self.assertDrift("CREATE INDEX zz_idx ON catalog_security.public_keys (status)", "zz_idx")

    def test_row_level_security_enabled(self):
        self.assertDrift("ALTER TABLE catalog_security.public_keys ENABLE ROW LEVEL SECURITY", "row-level security")

    def test_extra_object_in_schema(self):
        self.assertDrift("CREATE TABLE catalog_security.zz_extra (id int)", "relations expected")
        
    def test_extra_function_in_schema(self):
        self.assertDrift("CREATE FUNCTION catalog_security.zz_fn() RETURNS int LANGUAGE sql AS 'SELECT 1'", "functions expected")

    def test_key_admin_membership_drift(self):
        self.assertDrift("GRANT pinmarket_key_admin TO pinmarket_runtime", "membership pinmarket_key_admin -> pinmarket_runtime")


@needs_db
class UpgradeV1ToV2Tests(DbCase):
    """A genuine v1 installation (frozen copy of the v1 package) is upgraded in place; drift in the installed v1 state
    blocks the upgrade BEFORE any DDL; the upgrade never re-applies v1 objects."""
    FIX = Path(__file__).resolve().parent / "fixtures"
    V1 = FIX / "installer_v1" / "manifest.json"
    V2 = FIX / "installer_v2" / "manifest.json"   # since Stage 4 the v2 package is a frozen fixture; v3 is the current package

    def setUp(self):
        super().setUp()
        h.sh("DROP ROLE IF EXISTS pinmarket_command_ledger", check=False)   # a v1/v2 estate has no ledger role (cluster-global)
        h.sh("DROP EXTENSION IF EXISTS pgsodium", self.db)                   # ... and no pgsodium (its DDL event trigger is not in the v1/v2 manifests)
        self.addCleanup(h.sh, "CREATE EXTENSION IF NOT EXISTS pgsodium", self.db, check=False)

    def install(self, **kw):
        # the operator flow is `install --phase all` (roles first: creates pinmarket_key_registry, then the verified upgrade)
        kw.setdefault("manifest_path", self.V2)
        return installer.install("all", dsn=self.dsn, psql=h.PSQL, **kw)

    def verify(self):
        return installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=self.V2)

    def roles_phase(self):
        installer.install("roles", dsn=self.dsn, psql=h.PSQL, manifest_path=self.V2)   # additive: only creates the missing pinmarket_key_registry role

    def install_v1(self):
        h.sh("DROP ROLE IF EXISTS pinmarket_key_registry", check=False)   # roles are cluster-global; a real v1 estate has none
        installer.install("objects", dsn=self.dsn, psql=h.PSQL, manifest_path=self.V1)

    def test_v1_fixture_is_exactly_the_pinned_previous_manifest(self):
        self.assertEqual(self.V1.read_bytes(), (PKG / "manifest_v1.json").read_bytes())
        self.assertEqual(self.V1.read_bytes(), (self.V2.parent / "manifest_v1.json").read_bytes())
        for name in ("010_roles.sql", "020_objects.sql", "900_verify.sql"):
            self.assertTrue((self.V1.parent / "sql" / name).exists())

    def test_upgrade_adds_only_v2_objects_and_one_state_row(self):
        self.install_v1()
        self.assertEqual(self.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state"), "1")
        v1_funcs = self.q("SELECT p.oid::regprocedure||'|'||pg_get_userbyid(proowner)||'|'||prosecdef||'|'||coalesce(proacl::text,'')||'|'||coalesce(proconfig::text,'') "
                          "FROM pg_proc p WHERE p.oid IN ('catalog_security.installer_state_guard_fn()'::regprocedure, 'public.catalog_product_category_initial_assignment_fn()'::regprocedure) ORDER BY 1")
        # v1 package verification is still clean, and the v2 package verification is not (nothing installed yet)
        installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=self.V1)
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        self.install()
        self.verify()
        self.assertEqual(self.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state"), "1,2")
        self.assertEqual(self.q("SELECT p.oid::regprocedure||'|'||pg_get_userbyid(proowner)||'|'||prosecdef||'|'||coalesce(proacl::text,'')||'|'||coalesce(proconfig::text,'') "
                                "FROM pg_proc p WHERE p.oid IN ('catalog_security.installer_state_guard_fn()'::regprocedure, 'public.catalog_product_category_initial_assignment_fn()'::regprocedure) ORDER BY 1"), v1_funcs)
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.public_keys"), "0")
        before = _snap(self.db)
        self.install()      # same version: verification-only no-op
        self.assertEqual(_snap(self.db), before)

    def test_upgrade_and_fresh_install_reach_the_same_state(self):
        self.install_v1()
        self.install()
        other = h.fresh_db()
        self.addCleanup(h.drop_db, other)
        h.sh("DROP EXTENSION IF EXISTS pgsodium", other)
        installer.install("objects", dsn=h.as_dsn(other), psql=h.PSQL, manifest_path=self.V2)
        # the upgraded database legitimately carries one more (append-only) state row, so compare without state
        self.assertEqual(h.q(h.SNAPSHOT_NOSTATE, other), h.q(h.SNAPSHOT_NOSTATE, self.db))

    def test_drifted_v1_state_blocks_the_upgrade_before_any_ddl(self):
        self.install_v1()
        self.sql("GRANT EXECUTE ON FUNCTION public.catalog_product_category_initial_assignment_fn() TO pinmarket_runtime")
        self.roles_phase()
        before = _snap(self.db)
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertIn("catalog_product_category_initial_assignment_fn", str(err))
        self.assertEqual(_snap(self.db), before, "no v2 object may exist after a refused upgrade")
        self.assertEqual(self.q("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='catalog_security' AND c.relname='public_keys'"), "0")

    def test_upgrade_does_not_silently_repair_v1_attribute_drift(self):
        self.install_v1()
        self.sql("ALTER FUNCTION public.catalog_product_category_initial_assignment_fn() SET search_path = public")
        self.roles_phase()
        before = _snap(self.db)
        self.expect(installer.EXIT_DRIFT, "proconfig", self.install)
        self.assertEqual(_snap(self.db), before)

    def test_unexpected_membership_blocks_the_upgrade(self):
        self.install_v1()
        self.sql("GRANT pg_read_all_data TO pinmarket_migrator")
        before = _snap(self.db)
        self.expect(installer.EXIT_PRECONDITION, "unexpected membership", self.install)   # the roles phase refuses first
        self.assertEqual(_snap(self.db), before)

    def test_v1_state_with_a_different_checksum_is_not_upgraded(self):
        self.install_v1()
        self.sql("SET session_replication_role = replica; "
                 "ALTER TABLE catalog_security.installer_state DISABLE TRIGGER USER; "
                 "UPDATE catalog_security.installer_state SET manifest_sha256 = repeat('0', 64); "
                 "ALTER TABLE catalog_security.installer_state ENABLE TRIGGER USER")
        self.roles_phase()
        before = _snap(self.db)
        self.expect(installer.EXIT_PRECONDITION, "upgrades only the pinned version", self.install)
        self.assertEqual(_snap(self.db), before)

    def test_tampered_previous_manifest_is_refused_before_connecting(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(self.V2.parent / "sql", Path(tmp) / "sql")
            shutil.copy(self.V2, Path(tmp) / "manifest.json")
            prev = json.loads((self.V2.parent / "manifest_v1.json").read_text())
            prev["description"] = "tampered"
            (Path(tmp) / "manifest_v1.json").write_text(json.dumps(prev))
            self.expect(installer.EXIT_PRECONDITION, "does not match the checksum pinned", self.install, manifest_path=Path(tmp) / "manifest.json")
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(self.V2.parent / "sql", Path(tmp) / "sql")
            shutil.copy(self.V2, Path(tmp) / "manifest.json")
            self.expect(installer.EXIT_PRECONDITION, "cannot read the previous-version manifest", self.install, manifest_path=Path(tmp) / "manifest.json")

    def test_state_newer_than_the_package_is_refused(self):
        self.install()
        self.sql("SET session_replication_role = replica; ALTER TABLE catalog_security.installer_state DISABLE TRIGGER USER; "
                 "UPDATE catalog_security.installer_state SET installer_version = 4; ALTER TABLE catalog_security.installer_state ENABLE TRIGGER USER")
        self.expect(installer.EXIT_PRECONDITION, "is newer than this package", self.install)

    def test_verify_with_the_v1_package_after_upgrade_reports_version_drift(self):
        self.install_v1()
        self.install()
        self.expect(installer.EXIT_DRIFT, "installer_state", installer.verify, dsn=self.dsn, psql=h.PSQL, manifest_path=self.V1)


@needs_db
class KeyOwnershipBypassTests(RegistryCase):
    """Security gate after Stage 3: owning the schema/verifier identity must not be a bypass of the key API.
    Cause found in the first Stage 3 design: the key tables were owned by pinmarket_verifier, and ownership implies
    DML, so `session pinmarket_verifier` + forged-but-matching audit row COMMITTED (guards only saw the audit row,
    not who wrote it).  Fix: sole writer = NOLOGIN pinmarket_key_registry (owner of tables + API functions); verifier
    owns no key table; identity guards check current_user."""

    FORGED_REGISTER = f"""BEGIN;
        INSERT INTO catalog_security.public_keys (key_id, public_key, not_before, not_after) VALUES ('x', {key(9)}, now(), now() + interval '1 day');
        INSERT INTO catalog_security.key_audit_log (key_id, operation, old_status, new_status, reason, public_key_sha256, operator_session_user, backend_pid, txid, occurred_at)
          VALUES ('x', 'REGISTER', NULL, 'PENDING', 'forged', sha256({key(9)}), 'forger', 1, txid_current(), now());
        COMMIT;"""
    FORGED_TRANSITION = f"""BEGIN;
        UPDATE catalog_security.public_keys SET status = 'ACTIVE', activated_at = clock_timestamp() WHERE key_id = 'k1';
        INSERT INTO catalog_security.key_audit_log (key_id, operation, old_status, new_status, reason, public_key_sha256, operator_session_user, backend_pid, txid, occurred_at)
          VALUES ('k1', 'TRANSITION', 'PENDING', 'ACTIVE', 'forged', sha256({key(1)}), 'forger', 1, txid_current(), now());
        COMMIT;"""

    def test_verifier_session_with_matching_audit_cannot_register_or_transition(self):
        self.assertOk(self.register())
        before = self.counts()
        self.assertFails(run(self.db, self.FORGED_REGISTER, session_user="pinmarket_verifier"), "42501", "permission denied for table")
        self.assertFails(run(self.db, self.FORGED_TRANSITION, session_user="pinmarket_verifier"), "42501", "permission denied for table")
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.q("SELECT status FROM catalog_security.public_keys"), "PENDING")

    def test_superuser_with_matching_audit_is_stopped_by_the_identity_guards(self):
        self.assertOk(self.register())
        before = self.counts()
        self.assertFails(run(self.db, self.FORGED_REGISTER), "42501", "only by the key API")
        self.assertFails(run(self.db, self.FORGED_TRANSITION), "42501", "only by the key API")
        # the audit table itself cannot be forged directly either
        self.assertFails(run(self.db, f"INSERT INTO catalog_security.key_audit_log (key_id, operation, old_status, new_status, reason, public_key_sha256, operator_session_user, backend_pid, txid, occurred_at) "
                                      f"VALUES ('k1', 'TRANSITION', 'PENDING', 'ACTIVE', 'forged', sha256({key(1)}), 'f', 1, txid_current(), now());"), "42501", "only by the key API")
        self.assertEqual(self.counts(), before)

    def test_verifier_owns_no_key_object_and_has_no_privilege_on_it(self):
        self.assertEqual(self.q("SELECT string_agg(c.relname, ',' ORDER BY c.relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                "WHERE n.nspname = 'catalog_security' AND pg_get_userbyid(c.relowner) = 'pinmarket_verifier' AND c.relkind IN ('r','S')"),
                         "installer_state,installer_state_id_seq")   # (functions the verifier owns are not relations)
        self.assertEqual(self.q("SELECT string_agg(p.proname, ',' ORDER BY p.proname) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                                "WHERE n.nspname = 'catalog_security' AND pg_get_userbyid(p.proowner) = 'pinmarket_key_registry'"),
                         "find_verification_key,public_keys_audit_pairing_fn,register_public_key,transition_key_status")
        for table in ("public_keys", "key_audit_log"):
            self.assertEqual(self.q(f"SELECT has_table_privilege('pinmarket_verifier', 'catalog_security.{table}', 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"), "f")
        for fn in ("register_public_key(text,bytea,timestamptz,timestamptz,text)", "transition_key_status(text,text,text)"):
            self.assertEqual(self.q(f"SELECT has_function_privilege('pinmarket_verifier', 'catalog_security.{fn}', 'EXECUTE')"), "f")

    def test_verifier_cannot_take_the_registry_role_or_change_the_tables(self):
        self.assertOk(self.register())
        # (SET ROLE is judged from the catalog: after SET SESSION AUTHORIZATION psql keeps the *authenticated* user's
        # superuser status for SET ROLE, so executing it would not model a real non-superuser session)
        self.assertEqual(self.q("SELECT pg_has_role('pinmarket_verifier', 'pinmarket_key_registry', 'USAGE')::text||pg_has_role('pinmarket_verifier', 'pinmarket_key_registry', 'SET')::text"), "falsefalse")
        for stmt, needle in (("ALTER TABLE catalog_security.public_keys DISABLE TRIGGER ALL;", "must be owner"),
                             ("ALTER TABLE catalog_security.public_keys OWNER TO pinmarket_verifier;", "must be owner"),
                             # a SCHEMA owner may DROP any table in its schema and CREATE look-alikes: the verifier must not own the schema
                             ("DROP TABLE catalog_security.key_audit_log CASCADE;", "must be owner"),
                             ("DROP TABLE catalog_security.public_keys CASCADE;", "must be owner"),
                             ("CREATE TABLE catalog_security.public_keys_shadow (x int);", "permission denied for schema"),
                             ("DROP SCHEMA catalog_security CASCADE;", "must be owner"),
                             ("ALTER SCHEMA catalog_security OWNER TO pinmarket_verifier;", "must be owner")):
            self.assertFails(run(self.db, "\\set ON_ERROR_STOP 1\n" + stmt, session_user="pinmarket_verifier"), "42501", needle)
        run(self.db, "GRANT INSERT ON catalog_security.public_keys TO pinmarket_verifier;", session_user="pinmarket_verifier")   # WARNING only: no grant option
        self.assertEqual(self.q("SELECT has_table_privilege('pinmarket_verifier', 'catalog_security.public_keys', 'INSERT')"), "f")
        self.verify()

    def test_operators_cannot_become_the_registry_role(self):
        for who in (OPERATOR, "pinmarket_key_admin", "pinmarket_runtime", "pinmarket_migrator", "pinmarket_verifier"):
            self.assertEqual(self.q(f"SELECT pg_has_role('{who}', 'pinmarket_key_registry', 'USAGE')::text||pg_has_role('{who}', 'pinmarket_key_registry', 'SET')::text"), "falsefalse", who)

    def test_schema_is_owned_by_the_registry_role_not_the_verifier(self):
        self.assertEqual(self.q("SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = 'catalog_security'"), "pinmarket_key_registry")
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_verifier', 'catalog_security', 'USAGE')::text||has_schema_privilege('pinmarket_verifier', 'catalog_security', 'CREATE')::text"), "truefalse")

    def test_registry_role_is_nologin_and_has_no_memberships(self):
        self.assertEqual(self.q("SELECT rolcanlogin::text||rolsuper::text||rolcreaterole::text||rolcreatedb::text||rolbypassrls::text FROM pg_roles WHERE rolname = 'pinmarket_key_registry'"), "falsefalsefalsefalsefalse")
        self.assertEqual(self.q("SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.roleid, m.member) WHERE r.rolname = 'pinmarket_key_registry'"), "0")

    def test_documented_residual_a_superuser_can_impersonate_the_registry_role(self):
        # PostgreSQL superusers bypass every privilege check and may SET ROLE to any role; that is outside the threat
        # model (a superuser can also drop the triggers).  Pinned here so the limit is explicit, not silent.
        self.assertOk(run(self.db, self.FORGED_REGISTER, role="pinmarket_key_registry"))
        self.assertEqual(self.counts(), "1|1")
