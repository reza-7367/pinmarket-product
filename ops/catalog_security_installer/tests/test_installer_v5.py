"""Installer v5 (Stage 7): F-A pgsodium hardening as part of the contract, F-B exact restore-form allow-list, v4 -> v5 upgrade.

Contract: docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md.  DB tests are destructive (disposable PostgreSQL >= 16 superuser) and skip
loudly without PINMARKET_INSTALLER_TEST_DESTRUCTIVE=1.  Nothing here touches a real Staging / Production database.
"""
import hashlib
import json
import re
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from ops.catalog_security_installer import build_manifest, installer
from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, PKG, needs_db
from ops.catalog_security_installer.tests.test_key_registry import OPERATOR, run
from ops.catalog_security_installer.tests.test_signed_command import KEY_ADMIN, SEED, hx, make_signer
from ops.catalog_security_installer.tests.test_stage6_drills import PG_DUMP, PG_RESTORE

V4 = PKG / "tests" / "fixtures" / "installer_v4" / "manifest.json"
FN = "pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)"
EXT_ROLES = ("pgsodium_keyholder", "pgsodium_keyiduser", "pgsodium_keymaker")
# sha256 of the immutable previous manifests (raw bytes).  If one of these changes, an approved baseline was rewritten.
IMMUTABLE = {
    "manifest_v1.json": None, "manifest_v2.json": None, "manifest_v3.json": None,
    "manifest_v4.json": "cdd9477901a57fed660c",   # prefix; full digest asserted against the frozen fixture below
}


# ---------------------------------------------------------------------------------------------------------------------------
# a tiny boolean-structure parser, used ONLY by tests to prove that each allow-listed pair differs by AND/OR associativity
# (parenthesisation of a flat chain) and by nothing else.  The Installer itself never parses expressions.
# ---------------------------------------------------------------------------------------------------------------------------
def _split_top(text, word):
    parts, depth, cur, i = [], 0, "", 0
    while i < len(text):
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if depth == 0 and text.startswith(f" {word} ", i):
            parts.append(cur)
            cur, i = "", i + len(word) + 2
            continue
        cur += c
        i += 1
    parts.append(cur)
    return parts


def _tree(expr):
    expr = expr.strip()
    while expr.startswith("(") and _balanced_outer(expr):
        expr = expr[1:-1].strip()
    for word in ("OR", "AND"):
        parts = _split_top(expr, word)
        if len(parts) > 1:
            kids = []
            for p in parts:
                t = _tree(p)
                if isinstance(t, tuple) and t[0] == word:
                    kids.extend(t[1])          # associativity: flatten a nested chain of the SAME operator
                else:
                    kids.append(t)
            return (word, tuple(kids))
    return expr


def _balanced_outer(text):
    depth = 0
    for i, c in enumerate(text):
        depth += (c == "(") - (c == ")")
        if depth == 0 and i < len(text) - 1:
            return False
    return text.endswith(")")


def check_tree(defn):
    assert defn.startswith("CHECK "), defn
    return _tree(defn[len("CHECK "):])


class MiniParserSanity(unittest.TestCase):
    def test_associativity_only(self):
        self.assertEqual(check_tree("CHECK (((a >= 1) AND (b <= 2)) AND (c = 3))"), check_tree("CHECK ((a >= 1) AND (b <= 2) AND (c = 3))"))
        self.assertEqual(check_tree("CHECK ((x) OR ((y) OR (z)))"), check_tree("CHECK (((x) OR (y)) OR (z))"))

    def test_real_changes_are_visible(self):
        base = check_tree("CHECK ((a >= 1) AND (b <= 2) AND (c = 3))")
        for changed in ("CHECK ((a >= 2) AND (b <= 2) AND (c = 3))", "CHECK ((a >= 1) OR (b <= 2) AND (c = 3))",
                        "CHECK ((a >= 1) AND (b <= 2))", "CHECK ((b <= 2) AND (a >= 1) AND (c = 3))",    # operand order is NOT hidden
                        "CHECK ((a >= 1) AND ((b <= 2) OR (c = 3)))"):                                      # mixed operators are NOT flattened
            self.assertNotEqual(base, check_tree(changed), changed)


# ---------------------------------------------------------------------------------------------------------------------------
class V5StaticTests(unittest.TestCase):
    def setUp(self):
        self.m = json.loads((PKG / "manifest.json").read_text())

    def test_version_and_pinned_previous_manifest(self):
        self.assertEqual(self.m["installer_version"], 5)
        prev = json.loads((PKG / "manifest_v4.json").read_text())
        self.assertEqual(prev["installer_version"], 4)
        self.assertEqual(self.m["previous_manifest_sha256"], installer.canonical_sha256(prev))
        # v5 package loads and every packaged SQL file matches its recorded hash
        manifest, sha, _ = installer.load_package()
        self.assertEqual(manifest["installer_version"], 5)

    def test_previous_manifests_are_immutable(self):
        v4 = (PKG / "manifest_v4.json").read_bytes()
        self.assertEqual(v4, V4.read_bytes(), "manifest_v4.json must equal the frozen v4 fixture byte for byte")
        self.assertTrue(hashlib.sha256(v4).hexdigest().startswith(IMMUTABLE["manifest_v4.json"]))
        # the frozen v4 package itself is intact: its SQL files hash to what the v4 manifest records
        v4m, _, base = installer.load_package(V4)
        self.assertEqual(v4m["installer_version"], 4)
        for name in ("manifest_v1.json", "manifest_v2.json", "manifest_v3.json"):
            self.assertTrue((PKG / name).exists())
        for fixture, name in (("installer_v3", "manifest.json"), ("installer_v2", "manifest.json")):
            self.assertTrue((PKG / "tests" / "fixtures" / fixture / name).exists())
        self.assertEqual((PKG / "manifest_v3.json").read_bytes(), (PKG / "tests" / "fixtures" / "installer_v4" / "manifest_v3.json").read_bytes())

    def test_committed_manifest_is_the_builder_output(self):
        self.assertEqual((PKG / "manifest.json").read_text(), build_manifest.dump(build_manifest.build()))

    def test_extension_acl_contract(self):
        ea = self.m["extension_acl"]
        self.assertEqual(ea["public_schema_privileges"], [])
        self.assertEqual(ea["public_function_execute"], [])
        self.assertEqual(ea["public_relation_privileges"], [])
        self.assertEqual(ea["schema_grants"], [{"role": "pinmarket_verifier", "privilege": "USAGE"}])
        self.assertEqual(ea["function_grants"], [{"role": "pinmarket_verifier", "function": FN, "privilege": "EXECUTE"}])
        verifier = next(r for r in self.m["role_state"] if r["role"] == "pinmarket_verifier")
        self.assertIn("schema pgsodium:USAGE", verifier["privileges"])
        self.assertTrue(any(p.startswith("function pgsodium.crypto_sign_verify_detached(") and p.endswith(":EXECUTE") for p in verifier["privileges"]))
        # no other role is granted anything on pgsodium, and every other role must be denied it effectively
        for r in self.m["role_state"]:
            if r["role"] == "pinmarket_verifier":
                continue
            self.assertFalse([p for p in r.get("privileges", []) if "pgsodium" in p], r["role"])
            self.assertIn({"kind": "schema", "object": "pgsodium", "privilege": "USAGE"}, r["denied"], r["role"])
            self.assertIn({"kind": "function", "object": FN, "privilege": "EXECUTE"}, r["denied"], r["role"])

    def test_restore_allow_list_is_exactly_five_associativity_only_pairs(self):
        allow = self.m["restore_equivalent_constraints"]
        self.assertEqual(sorted((a["table"], a["name"]) for a in allow), [
            ("catalog_security.command_ledger", "command_ledger_payload_check"),
            ("catalog_security.command_ledger", "command_ledger_target_check"),
            ("catalog_security.command_outcomes", "command_outcomes_result_check"),
            ("catalog_security.key_audit_log", "key_audit_log_reason_check"),
            ("catalog_security.nonce_ledger", "nonce_ledger_scope_check")])
        for a in allow:
            self.assertEqual(len(a["equivalent_defs"]), 1, a["name"])
            canon = next(c for t in self.m["table_defs"] if t["name"] == a["table"] for c in t["constraints"] if c["name"] == a["name"])
            self.assertEqual(canon["def"], a["def"])
            alt = a["equivalent_defs"][0]
            self.assertNotEqual(alt, a["def"], "an alternative identical to the canonical form is pointless")
            self.assertEqual(check_tree(a["def"]), check_tree(alt), f"{a['name']}: alternative differs by more than AND associativity")
            # the leaves (the actual comparisons) are identical multisets: nothing was added, dropped or altered
            leaves = lambda d: sorted(re.findall(r"\(([^()]*(?:\([^()]*\))?[^()]*)\)", d))
            self.assertEqual(leaves(a["def"]), leaves(alt))

    def test_a_constraint_cannot_be_allow_listed_for_the_wrong_canonical_definition(self):
        for a in self.m["restore_equivalent_constraints"]:
            others = [x for x in self.m["restore_equivalent_constraints"] if x is not a]
            for o in others:
                self.assertNotIn(a["equivalent_defs"][0], o["equivalent_defs"])


# ---------------------------------------------------------------------------------------------------------------------------
EXT_ACL_SQL = """
SELECT coalesce(string_agg(x, E'\\n' ORDER BY x), '') FROM (
  SELECT 'fn ' || p.oid::regprocedure || ' ' || pg_get_userbyid(a.grantee) || ':' || a.privilege_type AS x
    FROM pg_proc p, aclexplode(p.proacl) a
   WHERE p.pronamespace = 'pgsodium'::regnamespace AND a.grantee <> 0 AND pg_get_userbyid(a.grantee) IN ('pgsodium_keyholder','pgsodium_keyiduser','pgsodium_keymaker')
  UNION ALL
  SELECT 'rel ' || c.relname || ' ' || pg_get_userbyid(a.grantee) || ':' || a.privilege_type
    FROM pg_class c, aclexplode(c.relacl) a
   WHERE c.relnamespace = 'pgsodium'::regnamespace AND a.grantee <> 0 AND pg_get_userbyid(a.grantee) IN ('pgsodium_keyholder','pgsodium_keyiduser','pgsodium_keymaker')) s"""


class V5Case(DbCase):
    def install_v4(self):
        return installer.install("objects", dsn=self.dsn, psql=h.PSQL, manifest_path=V4)

    def verify_v4(self):
        return installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=V4)

    def states(self, db=None):
        return h.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state", db or self.db)

    def snap(self, db=None):
        return h.q(h.SNAPSHOT_SQL, db or self.db)

    def snap_nostate(self, db=None):
        return h.q(h.SNAPSHOT_NOSTATE, db or self.db)

    def public_usage(self, db=None):
        return h.q("SELECT has_schema_privilege('public', 'pgsodium', 'USAGE')", db or self.db)

    def pgsodium_acl(self, db=None):
        return h.q("SELECT coalesce(nspacl::text, '') || E'\\n' || (SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'pgsodium'::regnamespace "
                   "AND has_function_privilege('public', p.oid, 'EXECUTE'))::text FROM pg_namespace WHERE nspname = 'pgsodium'", db or self.db)

    def public_exec_count(self, db=None):
        return int(h.q("SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'pgsodium'::regnamespace AND has_function_privilege('public', p.oid, 'EXECUTE')", db or self.db))

    def add_operator_and_key(self, key_id="k1"):
        self.sql(f"CREATE ROLE {OPERATOR} LOGIN; GRANT {KEY_ADMIN} TO {OPERATOR} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE")
        self.addCleanup(lambda: h.sh(f"DROP ROLE IF EXISTS {OPERATOR}", check=False))
        pub, _ = make_signer(SEED)
        proc = run(self.db, f"SELECT catalog_security.register_public_key('{key_id}', {hx(pub)}, now() - interval '1 hour', now() + interval '1 day', 'v5 test');"
                            f"SELECT catalog_security.transition_key_status('{key_id}', 'ACTIVE', 'v5 test');", session_user=OPERATOR, role=KEY_ADMIN)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def counts(self, db=None):
        return h.q("SELECT (SELECT count(*) FROM catalog_security.public_keys)||'|'||(SELECT count(*) FROM catalog_security.key_audit_log)||'|'||"
                   "(SELECT count(*) FROM catalog_security.command_ledger)||'|'||(SELECT count(*) FROM catalog_security.nonce_ledger)||'|'||"
                   "(SELECT count(*) FROM catalog_security.command_outcomes)", db or self.db)


@needs_db
class UpgradeV4ToV5Tests(V5Case):
    """A genuine v4 estate (frozen v4 package) is upgraded in place by the v5 package."""

    def test_healthy_v4_upgrades_matches_fresh_v5_and_preserves_everything(self):
        self.install_v4()
        self.verify_v4()
        self.assertEqual(self.states(), "4")
        self.assertEqual(self.public_usage(), "t")                 # the v4 baseline really has the PUBLIC exposure (finding B3)
        self.assertGreater(self.public_exec_count(), 0)
        self.add_operator_and_key()
        before_counts = self.counts()
        before_ext = h.q(EXT_ACL_SQL, self.db)
        before_snap = self.snap_nostate()
        self.assertNotEqual(before_ext, "")
        self.install()                                             # v5 package on a healthy v4 estate
        self.verify()
        self.assertEqual(self.states(), "4,5")                     # append-only: the v4 row is kept, one v5 row added
        self.assertEqual(self.public_usage(), "f")
        self.assertEqual(self.public_exec_count(), 0)
        self.assertEqual(self.counts(), before_counts)             # key registry / audit / ledgers untouched
        self.assertEqual(h.q(EXT_ACL_SQL, self.db), before_ext)    # the extension's own explicit grants are unchanged
        self.assertEqual(self.snap_nostate(), before_snap)         # nothing in catalog_security / domain tables changed
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime', 'pgsodium', 'USAGE')"), "f")
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_verifier', 'pgsodium', 'USAGE')"), "t")
        self.assertEqual(self.q(f"SELECT has_function_privilege('pinmarket_verifier', '{FN}', 'EXECUTE')"), "t")
        other = h.fresh_db()
        self.addCleanup(h.drop_db, other)
        installer.install("objects", dsn=h.as_dsn(other), psql=h.PSQL)        # fresh v5
        self.assertEqual(self.states(other), "5")
        self.assertEqual(self.snap_nostate(other), self.snap_nostate())
        self.assertEqual(self.pgsodium_acl(other), self.pgsodium_acl())
        self.assertEqual(h.q(EXT_ACL_SQL, other), h.q(EXT_ACL_SQL, self.db))

    def test_rerunning_v5_is_idempotent(self):
        self.install_v4()
        self.install()
        snap, acl = self.snap(), self.pgsodium_acl()
        self.install()
        self.install()
        self.verify()
        self.assertEqual(self.snap(), snap)
        self.assertEqual(self.pgsodium_acl(), acl)
        self.assertEqual(self.states(), "4,5")

    def test_v4_with_drift_fails_closed_before_any_change(self):
        self.install_v4()
        self.sql("GRANT EXECUTE ON FUNCTION catalog_security.find_nonce(uuid) TO pinmarket_runtime")
        before, acl = self.snap(), self.pgsodium_acl()
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertIn("find_nonce", str(err))
        self.assertEqual(self.snap(), before)                      # no repair, no hardening, no state row
        self.assertEqual(self.pgsodium_acl(), acl)
        self.assertEqual(self.states(), "4")
        self.assertEqual(self.public_usage(), "t")

    def test_hand_hardened_v4_is_drift_and_is_not_silently_accepted(self):
        """The rehearsal script is NOT the contract: a v4 estate hardened outside the Installer fails closed on upgrade."""
        self.install_v4()
        proc = subprocess.run([h.PSQL, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", str(PKG / "staging" / "pgsodium_hardening_v1.sql")],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        before = self.snap()
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertIn("pgsodium", str(err))
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.states(), "4")

    def test_failure_after_hardening_rolls_the_whole_transaction_back(self):
        """Pre-upgrade verification passes (v4 does not look at pgsodium ACLs); the v5 hardening runs; the FINAL verification then fails because
        another role holds a direct pgsodium grant that the Installer must not repair -> everything, including the REVOKEs, is rolled back."""
        self.install_v4()
        self.sql("GRANT EXECUTE ON FUNCTION pgsodium.randombytes_random() TO pinmarket_runtime")
        before, acl, ext = self.snap(), self.pgsodium_acl(), h.q(EXT_ACL_SQL, self.db)
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertIn("extension_acl", str(err))
        self.assertEqual(self.states(), "4")
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.pgsodium_acl(), acl)                 # PUBLIC USAGE / EXECUTE are back: the REVOKEs were rolled back
        self.assertEqual(self.public_usage(), "t")
        self.assertEqual(self.q("SELECT count(*) FROM pg_namespace WHERE nspname = 'pgsodium' AND nspacl::text LIKE '%pinmarket_verifier%'"), "0")
        self.assertEqual(h.q(EXT_ACL_SQL, self.db), ext)

    def test_failure_at_the_pgsodium_precondition_changes_nothing(self):
        self.install_v4()
        self.sql(f'ALTER DATABASE "{self.db}" SET pgsodium.enable_event_trigger = on')
        before, acl = self.snap(), self.pgsodium_acl()
        self.expect(installer.EXIT_DRIFT, "pgsodium.enable_event_trigger", self.install)
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.pgsodium_acl(), acl)
        self.assertEqual(self.states(), "4")

    def test_v5_package_refuses_an_unpinned_or_altered_previous_manifest(self):
        self.install_v4()
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            (pkg / "sql").mkdir()
            for f in (PKG / "sql").glob("*.sql"):
                (pkg / "sql" / f.name).write_bytes(f.read_bytes())
            (pkg / "manifest.json").write_bytes((PKG / "manifest.json").read_bytes())
            prev = json.loads((PKG / "manifest_v4.json").read_text())
            prev["description"] = "tampered"
            (pkg / "manifest_v4.json").write_text(json.dumps(prev))
            self.expect(installer.EXIT_PRECONDITION, "does not match the checksum pinned", installer.install, "objects",
                        dsn=self.dsn, psql=h.PSQL, manifest_path=pkg / "manifest.json")
        self.assertEqual(self.states(), "4")

    def test_a_v5_estate_is_not_downgraded_by_the_v4_package(self):
        self.install()
        self.expect(installer.EXIT_PRECONDITION, "newer than this package", self.install_v4)
        self.assertEqual(self.states(), "5")

    def test_v3_estate_cannot_jump_to_v5(self):
        h.sh("DROP EXTENSION IF EXISTS pgsodium", self.db)
        self.addCleanup(h.sh, "CREATE EXTENSION IF NOT EXISTS pgsodium", self.db, check=False)
        installer.install("all", dsn=self.dsn, psql=h.PSQL, manifest_path=PKG / "tests" / "fixtures" / "installer_v3" / "manifest.json")
        before = self.snap()
        self.expect(installer.EXIT_PRECONDITION, "no upgrade path from installed version 3 to 5", self.install)
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.states(), "3")

    def test_upgrade_is_audited_in_the_append_only_state_table(self):
        self.install_v4()
        self.install()
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.installer_state WHERE installer_version = 5 AND manifest_sha256 = '%s'" % installer.load_package()[1]), "1")
        for stmt in ("UPDATE catalog_security.installer_state SET installer_version = 4", "DELETE FROM catalog_security.installer_state"):
            self.assertNotEqual(subprocess.run([h.PSQL, "-X", "-q", "-d", self.db, "-c", stmt], capture_output=True, text=True).returncode, 0)
        self.assertEqual(self.states(), "4,5")


@needs_db
class HardeningContractTests(V5Case):
    """F-A on a fresh v5 install: positive proofs, drift detection (negative tests), privilege escalation, extension health."""

    def setUp(self):
        super().setUp()
        self.install()
        self.verify()

    def assert_drift(self, statement, fragment="extension_acl", cleanup=None):
        self.sql(statement)
        before = self.snap()
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        self.assertIn(fragment, str(err))
        self.assertEqual(self.snap(), before, "verify must stay read-only even when it fails")
        if cleanup:
            self.sql(cleanup)
            self.verify()                                           # reverting the change makes verify pass again: nothing was "repaired" by verify

    def test_positive_state(self):
        self.assertEqual(self.public_usage(), "f")
        self.assertEqual(self.public_exec_count(), 0)
        self.assertEqual(self.q("SELECT nspacl::text FROM pg_namespace WHERE nspname = 'pgsodium'"), "{postgres=UC/postgres,pinmarket_verifier=U/postgres}")
        self.assertEqual(self.q("SELECT string_agg(pg_get_userbyid(a.grantee) || ':' || a.privilege_type || ':' || a.is_grantable, ',') FROM pg_proc p, aclexplode(p.proacl) a "
                                f"WHERE p.oid = '{FN}'::regprocedure AND pg_get_userbyid(a.grantee) = 'pinmarket_verifier'"), "pinmarket_verifier:EXECUTE:false")
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a WHERE p.pronamespace = 'pgsodium'::regnamespace "
                                "AND pg_get_userbyid(a.grantee) = 'pinmarket_verifier'"), "1")          # the verifier holds exactly ONE function privilege in pgsodium
        for role in ("pinmarket_runtime", "pinmarket_migrator", "pinmarket_key_admin", "pinmarket_key_registry", "pinmarket_command_ledger",
                     "pinmarket_initial_history_writer", "pinmarket_owner"):
            self.assertEqual(self.q(f"SELECT has_schema_privilege('{role}', 'pgsodium', 'USAGE')"), "f", role)
            self.assertEqual(self.q(f"SELECT has_function_privilege('{role}', '{FN}', 'EXECUTE')"), "f", role)

    def test_runtime_is_denied_and_the_signed_path_still_works(self):
        proc = run(self.db, "SELECT pgsodium.randombytes_random()", session_user="pinmarket_runtime")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("permission denied for schema pgsodium", proc.stderr)
        proc = run(self.db, f"SELECT {FN.replace('(bytea,bytea,bytea)', '')}('\\x00'::bytea, '\\x00'::bytea, '\\x00'::bytea)", session_user="pinmarket_runtime")
        self.assertNotEqual(proc.returncode, 0)
        # the verifier performs the Ed25519 known-answer test through its own explicit grants
        proc = run(self.db, "SELECT pgsodium.crypto_sign_verify_detached('\\x92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00'::bytea,"
                        "'\\x72'::bytea, '\\x3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c'::bytea)", session_user="postgres", role="pinmarket_verifier")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "t")

    def test_no_privilege_escalation_path(self):
        # a brand-new role has nothing
        self.sql("CREATE ROLE pm_v5_random NOLOGIN")
        self.addCleanup(lambda: h.sh("DROP ROLE IF EXISTS pm_v5_random", check=False))
        self.assertEqual(self.q("SELECT has_schema_privilege('pm_v5_random', 'pgsodium', 'USAGE')"), "f")
        # the Runtime cannot grant itself access (not owner, no grant option)
        proc = run(self.db, "GRANT USAGE ON SCHEMA pgsodium TO pinmarket_runtime", session_user="pinmarket_runtime")
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime', 'pgsodium', 'USAGE')"), "f")
        # the verifier holds the two privileges WITHOUT grant option: it cannot pass them on
        run(self.db, "GRANT USAGE ON SCHEMA pgsodium TO pinmarket_runtime", session_user="postgres", role="pinmarket_verifier")
        run(self.db, f"GRANT EXECUTE ON FUNCTION {FN} TO pinmarket_runtime", session_user="postgres", role="pinmarket_verifier")
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime', 'pgsodium', 'USAGE')"), "f")
        self.assertEqual(self.q(f"SELECT has_function_privilege('pinmarket_runtime', '{FN}', 'EXECUTE')"), "f")
        self.assertEqual(self.q("SELECT count(*) FROM pg_namespace ns, aclexplode(ns.nspacl) a WHERE ns.nspname = 'pgsodium' AND a.is_grantable AND a.grantee <> ns.nspowner"), "0")
        self.verify()

    def test_extension_remains_healthy(self):
        # the extension's own explicit grants are untouched and the superuser still uses every part of it
        self.assertEqual(self.q("SELECT count(*) FROM pg_extension WHERE extname = 'pgsodium'"), "1")
        self.assertEqual(self.q("SELECT length(pgsodium.randombytes_buf(16))"), "16")
        self.assertGreater(len(h.q(EXT_ACL_SQL, self.db)), 0)
        for role in EXT_ROLES:
            self.assertEqual(self.q(f"SELECT count(*) FROM pg_roles WHERE rolname = '{role}' AND NOT rolcanlogin"), "1")
        # DDL by the migration role still works: pgsodium's event trigger runs and returns early (enable_event_trigger = off) with no pgsodium privilege
        proc = run(self.db, "ALTER TABLE public.catalog_category ADD COLUMN pm_v5_ddl_probe int; ALTER TABLE public.catalog_category DROP COLUMN pm_v5_ddl_probe",
                   session_user="pinmarket_migrator", role="pinmarket_owner")
        self.assertEqual(proc.returncode, 0, proc.stderr)


    def test_o71_no_compensating_grants_for_pgsodium_internal_roles(self):
        """O-7.1 (owner-approved): least privilege. F1 supports ONLY crypto_sign_verify_detached for pinmarket_verifier. The extension's own roles get
        NOTHING new (no schema USAGE, no function EXECUTE through PUBLIC); other pgsodium capabilities are outside the F1 support scope."""
        self.assertEqual(self.q("SELECT nspacl::text FROM pg_namespace WHERE nspname = 'pgsodium'"), "{postgres=UC/postgres,pinmarket_verifier=U/postgres}")
        for role in EXT_ROLES:
            self.assertEqual(self.q(f"SELECT has_schema_privilege('{role}', 'pgsodium', 'USAGE')"), "f", role)
            self.assertEqual(self.q(f"SELECT count(*) FROM pg_namespace ns, aclexplode(ns.nspacl) a WHERE ns.nspname = 'pgsodium' AND a.grantee = '{role}'::regrole"), "0", role)
        # their explicit function/relation grants are exactly what the extension created (never altered by the Installer): see the upgrade test, which
        # compares EXT_ACL_SQL before/after; here: the Installer added no grant to them
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc p, aclexplode(p.proacl) a WHERE p.pronamespace = 'pgsodium'::regnamespace "
                                "AND a.grantee = 'pinmarket_verifier'::regrole"), "1")
        # the F1 verifier path works; Runtime and PUBLIC cannot reach pgsodium
        self.assertEqual(self.q("SELECT has_function_privilege('pinmarket_verifier', 'pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)', 'EXECUTE')"), "t")
        self.assertEqual(self.q("SELECT has_schema_privilege('public', 'pgsodium', 'USAGE') OR has_schema_privilege('pinmarket_runtime', 'pgsodium', 'USAGE')"), "f")
        self.assertEqual(self.public_exec_count(), 0)

    def test_drift_public_schema_usage(self):
        self.assert_drift("GRANT USAGE ON SCHEMA pgsodium TO PUBLIC", "schema pgsodium privileges", "REVOKE USAGE ON SCHEMA pgsodium FROM PUBLIC")

    def test_drift_public_function_execute_as_after_an_extension_update(self):
        # what ALTER EXTENSION pgsodium UPDATE would do for a new / re-created function: default PUBLIC EXECUTE
        self.assert_drift("CREATE FUNCTION pgsodium.pm_v5_new_function() RETURNS int LANGUAGE sql AS 'SELECT 1'", "grant an unexpected privilege to PUBLIC",
                          "DROP FUNCTION pgsodium.pm_v5_new_function()")
        self.assert_drift("GRANT EXECUTE ON FUNCTION pgsodium.randombytes_random() TO PUBLIC", "grant an unexpected privilege to PUBLIC",
                          "REVOKE EXECUTE ON FUNCTION pgsodium.randombytes_random() FROM PUBLIC")

    def test_drift_runtime_direct_access(self):
        self.assert_drift("GRANT USAGE ON SCHEMA pgsodium TO pinmarket_runtime", "pinmarket_runtime", "REVOKE USAGE ON SCHEMA pgsodium FROM pinmarket_runtime")
        self.assert_drift("GRANT EXECUTE ON FUNCTION pgsodium.randombytes_random() TO pinmarket_runtime", "pinmarket_runtime",
                          "REVOKE EXECUTE ON FUNCTION pgsodium.randombytes_random() FROM pinmarket_runtime")

    def test_drift_verifier_loses_or_gains_pgsodium_privileges(self):
        self.assert_drift(f"REVOKE EXECUTE ON FUNCTION {FN} FROM pinmarket_verifier", "pinmarket_verifier", f"GRANT EXECUTE ON FUNCTION {FN} TO pinmarket_verifier")
        self.assert_drift("GRANT EXECUTE ON FUNCTION pgsodium.randombytes_random() TO pinmarket_verifier", "pinmarket_verifier",
                          "REVOKE EXECUTE ON FUNCTION pgsodium.randombytes_random() FROM pinmarket_verifier")
        self.assert_drift("REVOKE USAGE ON SCHEMA pgsodium FROM pinmarket_verifier", "pinmarket_verifier", "GRANT USAGE ON SCHEMA pgsodium TO pinmarket_verifier")

    def test_drift_relations_and_default_privileges(self):
        self.assert_drift("GRANT SELECT ON pgsodium.key TO PUBLIC", "relations in schema pgsodium", "REVOKE SELECT ON pgsodium.key FROM PUBLIC")
        self.sql("GRANT SELECT ON pgsodium.key TO pinmarket_runtime")
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        self.assertIn("pinmarket_runtime", str(err))
        self.sql("REVOKE SELECT ON pgsodium.key FROM pinmarket_runtime")
        self.assert_drift("ALTER DEFAULT PRIVILEGES IN SCHEMA pgsodium GRANT EXECUTE ON FUNCTIONS TO PUBLIC", "default privilege",
                          "ALTER DEFAULT PRIVILEGES IN SCHEMA pgsodium REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC")

    def test_extension_roles_keep_their_own_grants_without_being_flagged(self):
        # verify tolerates exactly the extension's own roles; a NEW explicit grant to one of them is still allowed (it is the extension's design), but
        # a grant to an arbitrary role is not
        self.sql("CREATE ROLE pm_v5_other NOLOGIN")
        self.addCleanup(lambda: h.sh("DROP ROLE IF EXISTS pm_v5_other", check=False))
        self.assert_drift("GRANT EXECUTE ON FUNCTION pgsodium.randombytes_random() TO pm_v5_other", "pm_v5_other",
                          "REVOKE EXECUTE ON FUNCTION pgsodium.randombytes_random() FROM pm_v5_other")

    def test_dropping_and_recreating_the_extension_is_drift(self):
        # the closest local simulation of an update that resets ACLs: re-creating the extension re-issues the PUBLIC defaults
        self.sql("DROP EXTENSION pgsodium CASCADE")
        self.sql("CREATE EXTENSION pgsodium")
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        self.assertIn("extension_acl", str(err))


FN_TYPES = "pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)"


@needs_db
class PgsodiumFunctionIdentityTests(V5Case):
    """O-7.2: the verifier's pgsodium function is identified by schema + name + argument TYPES (in order) + return type + security properties;
    argument NAMES are not part of the identity.  The ACL contract is checked independently (see HardeningContractTests)."""

    def setUp(self):
        super().setUp()
        self.install()
        self.verify()

    def replace_function(self, arg_decl, returns="boolean", types=None):
        """Re-create the pgsodium function with another declaration (same C symbol), keep extension membership and the exact verifier-only ACL."""
        current = f"pgsodium.crypto_sign_verify_detached({getattr(self, '_types', 'bytea,bytea,bytea')})"
        probin, prosrc = self.q(f"SELECT probin || '|' || prosrc FROM pg_proc WHERE oid = '{current}'::regprocedure").split("|")
        types = types or "bytea,bytea,bytea"
        self._types = types
        self.sql(f"ALTER EXTENSION pgsodium DROP FUNCTION {current}; DROP FUNCTION {current}; "
                 f"CREATE FUNCTION pgsodium.crypto_sign_verify_detached({arg_decl}) RETURNS {returns} AS '{probin}', '{prosrc}' LANGUAGE c IMMUTABLE; "
                 f"ALTER EXTENSION pgsodium ADD FUNCTION pgsodium.crypto_sign_verify_detached({types}); "
                 f"REVOKE EXECUTE ON FUNCTION pgsodium.crypto_sign_verify_detached({types}) FROM PUBLIC; "
                 f"GRANT EXECUTE ON FUNCTION pgsodium.crypto_sign_verify_detached({types}) TO pinmarket_verifier")

    def assert_fails(self, fragment, verify=None):
        before = self.snap()
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", verify or self.verify)
        self.assertIn(fragment, str(err))
        self.assertNotIn("known-answer", str(err))                          # the KAT path must not have produced any outcome for a failed contract
        self.assertEqual(self.snap(), before, "verify must stay read-only")
        return err

    def tampered_package(self, edit):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pkg = Path(tmp.name)
        (pkg / "sql").mkdir()
        for f in (PKG / "sql").glob("*.sql"):
            (pkg / "sql" / f.name).write_bytes(f.read_bytes())
        (pkg / "manifest_v4.json").write_bytes((PKG / "manifest_v4.json").read_bytes())
        m = json.loads((PKG / "manifest.json").read_text())
        edit(m)
        (pkg / "manifest.json").write_text(json.dumps(m))
        return pkg / "manifest.json"

    # 1 -----------------------------------------------------------------------------------------------------------------
    def test_1_correct_signature_with_the_expected_argument_names_passes(self):
        self.assertEqual(self.q(f"SELECT pg_get_function_arguments('{FN_TYPES}'::regprocedure)"), "sig bytea, message bytea, key bytea")
        self.assertEqual(self.q(f"SELECT oidvectortypes(proargtypes) FROM pg_proc WHERE oid = '{FN_TYPES}'::regprocedure"), "bytea, bytea, bytea")
        self.verify()

    # 2 -----------------------------------------------------------------------------------------------------------------
    def test_2_same_exact_signature_with_different_argument_names_passes(self):
        self.replace_function("a bytea, b bytea, c bytea")
        self.assertEqual(self.q(f"SELECT pg_get_function_arguments('{FN_TYPES}'::regprocedure)"), "a bytea, b bytea, c bytea")
        self.verify()                                                      # no false drift; the known-answer test still runs and passes
        self.replace_function("bytea, bytea, bytea")                        # unnamed arguments too
        self.verify()
        self.assertEqual(self.q("SELECT has_function_privilege('pinmarket_runtime', 'pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)', 'EXECUTE')"), "f")

    # 3 / 4 -------------------------------------------------------------------------------------------------------------
    def test_3_wrong_argument_type_fails(self):
        self.replace_function("sig bytea, message bytea, key text", types="bytea,bytea,text")
        self.assert_fails("crypto: function pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea) is missing")

    def test_4_wrong_argument_order_fails(self):
        self.replace_function("sig text, message bytea, key bytea", types="text,bytea,bytea")
        self.assert_fails("crypto: function pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea) is missing")
        # and the manifest side: an expectation with the types in another order is not accepted for the real function
        pkg = self.tampered_package(lambda m: m["crypto"]["function_contract"].update(arg_types=["bytea", "text", "bytea"]))
        self.replace_function("sig bytea, message bytea, key bytea")
        self.assert_fails("not found with exactly these argument types", lambda: installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=pkg))

    # 5 -----------------------------------------------------------------------------------------------------------------
    def test_5_wrong_return_type_fails_before_the_function_is_ever_called(self):
        self.replace_function("sig bytea, message bytea, key bytea", returns="integer")
        self.assert_fails("function return type expected boolean got integer")

    # 6 -----------------------------------------------------------------------------------------------------------------
    def test_6_wrong_function_name_or_schema_fails(self):
        self.sql(f"ALTER FUNCTION {FN_TYPES} RENAME TO crypto_sign_verify_detached_renamed")
        self.assert_fails("crypto: function pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea) is missing")
        self.sql("ALTER FUNCTION pgsodium.crypto_sign_verify_detached_renamed(bytea,bytea,bytea) RENAME TO crypto_sign_verify_detached")
        self.verify()
        # a look-alike in another schema does not satisfy the contract (and does not disturb the real one)
        self.sql("CREATE FUNCTION public.crypto_sign_verify_detached(bytea, bytea, bytea) RETURNS boolean LANGUAGE sql AS 'SELECT true'")
        self.verify()
        pkg = self.tampered_package(lambda m: m["crypto"]["function_contract"].update(schema="public"))
        err = self.assert_fails("is not a member of extension pgsodium", lambda: installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=pkg))
        self.assertIn("function language expected c got sql", str(err))      # the look-alike is rejected on language AND membership, and never executed
        pkg = self.tampered_package(lambda m: m["crypto"]["function_contract"].update(name="crypto_sign_verify"))
        self.assert_fails("crypto: function pgsodium.crypto_sign_verify(", lambda: installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=pkg))

    # 7 -----------------------------------------------------------------------------------------------------------------
    def test_7_incorrect_acl_fails_independently_of_the_signature(self):
        for stmt, undo, fragment in (
                (f"GRANT EXECUTE ON FUNCTION {FN_TYPES} TO PUBLIC", f"REVOKE EXECUTE ON FUNCTION {FN_TYPES} FROM PUBLIC", "unexpected privilege to PUBLIC"),
                (f"GRANT EXECUTE ON FUNCTION {FN_TYPES} TO pinmarket_runtime", f"REVOKE EXECUTE ON FUNCTION {FN_TYPES} FROM pinmarket_runtime", "pinmarket_runtime"),
                (f"REVOKE EXECUTE ON FUNCTION {FN_TYPES} FROM pinmarket_verifier", f"GRANT EXECUTE ON FUNCTION {FN_TYPES} TO pinmarket_verifier", "pinmarket_verifier")):
            self.sql(stmt)
            self.assert_fails(fragment)
            self.sql(undo)
            self.verify()

    # 8 -----------------------------------------------------------------------------------------------------------------
    def test_8_incorrect_owner_or_security_properties_fail(self):
        self.sql(f"ALTER FUNCTION {FN_TYPES} SECURITY DEFINER")
        self.assert_fails("function security_definer expected false got t")
        self.sql(f"ALTER FUNCTION {FN_TYPES} SECURITY INVOKER")
        self.verify()
        self.sql(f"ALTER FUNCTION {FN_TYPES} SET search_path = public")
        self.assert_fails("function config (search_path / GUC overrides)")
        self.sql(f"ALTER FUNCTION {FN_TYPES} RESET search_path")
        self.verify()
        self.sql(f"ALTER EXTENSION pgsodium DROP FUNCTION {FN_TYPES}")               # a look-alike that is not the extension's function
        self.assert_fails("is not a member of extension pgsodium")
        self.sql(f"ALTER EXTENSION pgsodium ADD FUNCTION {FN_TYPES}")
        self.verify()
        self.sql(f"ALTER FUNCTION {FN_TYPES} OWNER TO pinmarket_owner")
        self.assert_fails("is not a superuser")

    def test_names_are_not_part_of_the_verifier_privilege_string(self):
        manifest = json.loads((PKG / "manifest.json").read_text())
        verifier = next(r for r in manifest["role_state"] if r["role"] == "pinmarket_verifier")
        self.assertIn("function pgsodium.crypto_sign_verify_detached(bytea, bytea, bytea):EXECUTE", verifier["privileges"])
        self.assertFalse([p for p in verifier["privileges"] if "sig bytea" in p])
        self.assertEqual(manifest["crypto"]["function_contract"]["arg_types"], ["bytea", "bytea", "bytea"])


@needs_db
class RestoreV5Tests(V5Case):
    """F-B: a pg_dump / pg_restore round trip of a v5 estate verifies, but ONLY the five allow-listed CHECKs are tolerated."""

    ALLOWED = [("command_ledger", "command_ledger_payload_check"), ("command_ledger", "command_ledger_target_check"),
               ("command_outcomes", "command_outcomes_result_check"), ("key_audit_log", "key_audit_log_reason_check"),
               ("nonce_ledger", "nonce_ledger_scope_check")]

    def restore(self, source_db):
        if not (PG_DUMP and PG_RESTORE):
            self.skipTest("pg_dump/pg_restore not available")
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "v5.dump"
            proc = subprocess.run([PG_DUMP, "-Fc", "-f", str(dump), source_db], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            name = "pm_f1_v5_restore_" + uuid.uuid4().hex[:8]
            h.sh(f'CREATE DATABASE "{name}"')
            self.addCleanup(lambda: h.sh(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)', check=False))
            proc = subprocess.run([PG_RESTORE, "--exit-on-error", "-d", name, str(dump)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        return name

    def check_defs(self, db):
        out = {}
        for line in h.q("SELECT conrelid::regclass::text || '.' || conname || '|' || pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE contype = 'c' AND connamespace = 'catalog_security'::regnamespace", db).splitlines():
            key, defn = line.split("|", 1)
            out[key] = defn
        return out

    def test_real_restore_changes_exactly_the_five_allow_listed_definitions(self):
        self.install()
        restored = self.restore(self.db)
        before, after = self.check_defs(self.db), self.check_defs(restored)
        changed = sorted(k for k in before if before[k] != after[k])
        self.assertEqual(changed, sorted(f"catalog_security.{t}.{n}" for t, n in self.ALLOWED))
        manifest = json.loads((PKG / "manifest.json").read_text())
        for a in manifest["restore_equivalent_constraints"]:
            key = f"{a['table']}.{a['name']}"
            self.assertEqual(before[key], a["def"])
            self.assertIn(after[key], a["equivalent_defs"], "the restored form on THIS server is not in the approved allow-list")

    def test_restored_v5_verifies_and_reports_the_accepted_forms(self):
        self.install()
        self.add_operator_and_key()
        restored = self.restore(self.db)
        sha, proc = installer.verify(dsn=h.as_dsn(restored), psql=h.PSQL)
        self.assertIn("VERIFY NOTE: 5 CHECK constraint(s) accepted in their approved restore-normalised form", proc.stderr)
        for _, name in self.ALLOWED:
            self.assertIn(name, proc.stderr)
        self.assertEqual(self.counts(restored), self.counts(self.db))
        self.assertEqual(self.public_usage(restored), "f")            # the hardened pgsodium ACL survives dump/restore
        self.assertEqual(self.public_exec_count(restored), 0)
        # a non-restored (pristine) estate prints no note: the allowance is not used when not needed
        _, pristine = installer.verify(dsn=self.dsn, psql=h.PSQL)
        self.assertNotIn("VERIFY NOTE", pristine.stderr)

    def test_frozen_v4_verify_still_rejects_the_restored_form(self):
        """v4 behaviour is immutable: the frozen v4 package reports the textual drift (the fix lives only in v5)."""
        self.install_v4()
        restored = self.restore(self.db)
        with self.assertRaises(installer.InstallerError) as cm:
            installer.verify(dsn=h.as_dsn(restored), psql=h.PSQL, manifest_path=V4)
        self.assertEqual(cm.exception.code, installer.EXIT_DRIFT)
        self.assertIn("constraint definitions drift", str(cm.exception))

    def test_upgrade_of_a_restored_v4_estate_succeeds_and_preserves_data(self):
        self.install_v4()
        self.add_operator_and_key()
        restored = self.restore(self.db)
        rdsn = h.as_dsn(restored)
        counts = self.counts(restored)
        installer.install("objects", dsn=rdsn, psql=h.PSQL)          # pre-upgrade verification of the restored v4 copy tolerates ONLY the allow-list
        installer.verify(dsn=rdsn, psql=h.PSQL)
        self.assertEqual(self.states(restored), "4,5")
        self.assertEqual(self.counts(restored), counts)
        self.assertEqual(self.public_usage(restored), "f")

    def mutate_and_expect_drift(self, db, table, name, restored_def, mutated_def):
        self.sql_on(db, f"ALTER TABLE catalog_security.{table} DROP CONSTRAINT {name}; ALTER TABLE catalog_security.{table} ADD CONSTRAINT {name} {mutated_def}")
        before = self.snap(db)
        with self.assertRaises(installer.InstallerError) as cm:
            installer.verify(dsn=h.as_dsn(db), psql=h.PSQL)
        self.assertEqual(cm.exception.code, installer.EXIT_DRIFT)
        self.assertIn(f"table catalog_security.{table}: constraint definitions drift", str(cm.exception), mutated_def)
        self.assertEqual(self.snap(db), before)
        self.sql_on(db, f"ALTER TABLE catalog_security.{table} DROP CONSTRAINT {name}; ALTER TABLE catalog_security.{table} ADD CONSTRAINT {name} {restored_def}")
        installer.verify(dsn=h.as_dsn(db), psql=h.PSQL)               # putting the approved form back verifies again

    def sql_on(self, db, statement):
        return h.sh(statement, db)

    def test_any_semantic_change_to_a_check_is_still_drift_even_if_tiny(self):
        self.install()
        restored = self.restore(self.db)
        defs = self.check_defs(restored)
        for table, name in self.ALLOWED:
            base = defs[f"catalog_security.{table}.{name}"]
            expr = base[len("CHECK "):]
            mutations = {
                "constant": re.sub(r">= 1", ">= 2", base, count=1),
                "comparison": re.sub(r"<= ", "< ", base, count=1),
                "and_to_or": base.replace(" AND ", " OR ", 1),
                "extra_leading_conjunct": f"CHECK (true AND {expr})",         # semantically equal but NOT an approved form
            }
            for label, mutated in mutations.items():
                self.assertNotEqual(mutated, base, (name, label))
                self.mutate_and_expect_drift(restored, table, name, base, mutated)

    def test_an_equivalent_but_unlisted_operand_order_is_rejected(self):
        self.install()
        restored = self.restore(self.db)
        table, name = "nonce_ledger", "nonce_ledger_scope_check"
        # logically identical (AND is commutative) but not one of the approved textual forms: drift by design (the allow-list is exact)
        approved = self.check_defs(restored)[f"catalog_security.{table}.{name}"]
        swapped = "CHECK (((scope_id >= 0) AND (scope_type >= 1) AND (scope_type <= 3)))"
        self.assertEqual(check_tree(approved) == check_tree(swapped), False)
        self.mutate_and_expect_drift(restored, table, name, approved, swapped)

    def test_the_allowance_does_not_extend_to_other_constraints_or_to_swapped_definitions(self):
        self.install()
        restored = self.restore(self.db)
        defs = self.check_defs(restored)
        # (1) a constraint that is not on the allow-list gets an extra wrapper: drift
        other = defs["catalog_security.nonce_ledger.nonce_ledger_window_check"]
        self.mutate_and_expect_drift(restored, "nonce_ledger", "nonce_ledger_window_check", other, f"CHECK (true AND {other[len('CHECK '):]})")
        # (2) an approved restored form attached to the WRONG constraint name: drift
        payload_restored = defs["catalog_security.command_ledger.command_ledger_payload_check"]
        target_restored = defs["catalog_security.command_ledger.command_ledger_target_check"]
        self.mutate_and_expect_drift(restored, "command_ledger", "command_ledger_target_check", target_restored, payload_restored)


@needs_db
class VerifyIsReadOnlyTests(V5Case):
    def test_verify_never_changes_anything_even_with_the_new_checks(self):
        self.install()
        self.sql("GRANT USAGE ON SCHEMA pgsodium TO PUBLIC")
        before, acl = self.snap(), self.pgsodium_acl()
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.pgsodium_acl(), acl)
        self.assertIn("SET TRANSACTION READ ONLY", (PKG / "installer.py").read_text())
        text = (PKG / "sql" / "900_verify.sql").read_text()
        self.assertNotRegex(re.sub(r"--.*", "", text), r"(?i)\b(GRANT|REVOKE|ALTER|CREATE|DROP|INSERT|UPDATE|DELETE|TRUNCATE)\b\s+(?!.*should)(TABLE|FUNCTION|ROLE|SCHEMA|INTO|ON)\b")


if __name__ == "__main__":
    unittest.main()
