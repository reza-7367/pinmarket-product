"""Stage 4 (Amendment 001 step 4): semantic command / nonce / outcome ledgers on a DISPOSABLE PostgreSQL database.

Real PostgreSQL only (psql, separate backend connections).  Everything that plays the role of the future
`consume_signed_command` is a TEST-ONLY probe function owned by a test role: nothing in the Installer package grants
EXECUTE on the ledger API to anyone.  These tests are not production evidence.
"""
import hashlib
import json
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from ops.catalog_security_installer import installer
from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, PKG, _snap, needs_db
from ops.catalog_security_installer.tests.test_key_registry import run, OPERATOR

VERIFIER = "pinmarket_verifier"

LEDGER = "pinmarket_command_ledger"
C1, C2, C3 = ("c0000000-0000-0000-0000-00000000000%d" % i for i in (1, 2, 3))
N1, N2, N3, N4 = ("a0000000-0000-0000-0000-00000000000%d" % i for i in (1, 2, 3, 4))
ZERO = "00000000-0000-0000-0000-000000000000"
PAYLOAD = "decode(repeat('11', 16), 'hex')"
PAYLOAD2 = "decode(repeat('12', 16), 'hex')"
API = ("compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea)",
       "lock_command_and_nonce(uuid,uuid)",
       "record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea)",
       "record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint)", "find_command(uuid)", "find_nonce(uuid)")
TABLES = ("command_ledger", "nonce_ledger", "command_outcomes")


def reference_digest(op, actor_type, actor_id, target_type, target_id, psv, payload, version=1):
    """Independent reference implementation of Frozen design 9.2 (big-endian, domain separated)."""
    blob = b"PMCATSEM" + struct.pack(">HHBQ", version, op, actor_type, actor_id)
    blob += b"\x00" if target_type is None else b"\x01" + struct.pack(">BQ", target_type, target_id)
    blob += struct.pack(">HI", psv, len(payload)) + payload
    return hashlib.sha256(blob).hexdigest()


# (name, (operation, actor_type, actor_id, target_type, target_id, payload_schema_version, payload), sha256 hex)
GOLDEN = [
    ("product_create_user", (9, 1, 42, 2, 7, 1, bytes([0x11]) * 16), "431f038bcb70709afdada58e088b946d3ca9bbb6c7301ca5b4d23aa4a0e0e1b9"),
    ("product_create_system", (9, 2, 1, 2, 7, 1, bytes([0x11]) * 16), "2b516c3d5bdd8fb5f378f246e881c2287ae1b98fc8756b6aea0b64b9b6aa213a"),
    ("no_target", (1, 1, 42, None, None, 1, b"x"), "bd63c9d2f98e3f714eba3e31c9744a060f2ac68cdd6aebd6c7f8dee018413cb9"),
    ("max_ids", (9, 1, 2**63 - 1, 255, 2**63 - 1, 65535, b"\x00\xff" * 8), "b4b8f2140cde6ec87a297420f4c8654184b125d2c17b81468a8509ef6e0dc54e"),
    ("payload_differs", (9, 1, 42, 2, 7, 1, bytes([0x12]) * 16), "06ae3ff1ef8feb93c5c0e4cfc03da3340fa75b02951de5b44b4fde417f37630f"),
    ("schema_version_differs", (9, 1, 42, 2, 7, 2, bytes([0x11]) * 16), "791f9e9ae1b521abe21f2f9ce81de60b04a5291c8c6b27b05c0c64a25a2f17df"),
    ("target_differs", (9, 1, 42, 2, 8, 1, bytes([0x11]) * 16), "e154b3af0009f6f5a6c350e8dbca195a202c1a97c994f4d36b976af4ea600b8b"),
]


def lit(value):
    return "NULL" if value is None else str(value)


def attempt(cmd, nonce, actor=42, target=7, payload=PAYLOAD, key="k1", issued="now()", expires="now() + interval '5 minutes'",
            scope=(2, 7), op=9, actor_type=1, target_type=2, psv=1, envelope="sha256('env')", version=1):
    return (f"SELECT catalog_security.record_command_attempt('{cmd}', '{nonce}', '{key}', {envelope}, {issued}, {expires}, {scope[0]}, {scope[1]}, "
            f"{version}, {op}, {actor_type}, {actor}, {lit(target_type if target is not None else None)}, {lit(target)}, {psv}, {payload});")


def outcome(cmd, nonce, digest_of, entity=(1, 100, 200)):
    return (f"SELECT catalog_security.record_command_outcome('{cmd}', (SELECT request_digest FROM catalog_security.command_ledger WHERE command_id = '{digest_of}'), "
            f"'{nonce}', {entity[0]}, {entity[1]}, {entity[2]});")


def full_command(cmd, nonce, **kw):
    """One complete atomic unit: command + nonce attempt + outcome (what Stage 5 does around the Product insert)."""
    return "BEGIN;\n" + attempt(cmd, nonce, **kw) + "\n" + outcome(cmd, nonce, cmd) + "\nCOMMIT;"


class LedgerCase(DbCase):
    def setUp(self):
        super().setUp()
        self.install()
        self.verify()

    def run_sql(self, text, **kw):
        return run(self.db, text, **kw)

    def assertOk(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def assertFails(self, proc, sqlstate, needle=""):
        self.assertNotEqual(proc.returncode, 0, f"expected failure {sqlstate}; stdout={proc.stdout}")
        self.assertIn(f"ERROR:  {sqlstate}:", proc.stderr)
        self.assertIn(needle, proc.stderr)

    def counts(self):
        return self.q("SELECT (SELECT count(*) FROM catalog_security.command_ledger)||'|'||(SELECT count(*) FROM catalog_security.nonce_ledger)"
                      "||'|'||(SELECT count(*) FROM catalog_security.command_outcomes)")

    def commit_full(self, cmd, nonce, **kw):
        return self.assertOk(self.run_sql(full_command(cmd, nonce, **kw)))


# ---------------------------------------------------------------------------------------------------------------
@needs_db
class DigestContractTests(LedgerCase):
    def digest(self, op, at, aid, tt, tid, psv, payload):
        return self.q(f"SELECT encode(catalog_security.compute_request_digest(1, {op}, {at}, {aid}, {lit(tt)}, {lit(tid)}, {psv}, '\\x{payload.hex()}'::bytea), 'hex')")

    def test_golden_vectors_match_the_frozen_format_and_an_independent_implementation(self):
        for name, args, expected in GOLDEN:
            self.assertEqual(reference_digest(*args), expected, f"{name}: reference implementation drifted from the pinned vector")
            self.assertEqual(self.digest(*args), expected, f"{name}: SQL digest differs from the golden vector")

    def test_digest_has_exactly_the_documented_layout(self):
        # SHA-256("PMCATSEM" || u16 ver || u16 op || u8 actor_type || u64 actor_id || u8 present [|| u8 type || u64 id] || u16 psv || u32 len || payload)
        blob = self.q("SELECT encode('\\x504d43415453454d'::bytea || '\\x0001'::bytea || '\\x0009'::bytea || '\\x01'::bytea || '\\x000000000000002a'::bytea || '\\x01'::bytea || '\\x02'::bytea "
                      "|| '\\x0000000000000007'::bytea || '\\x0001'::bytea || '\\x00000010'::bytea || decode(repeat('11',16),'hex'), 'hex')")
        self.assertEqual(hashlib.sha256(bytes.fromhex(blob)).hexdigest(), GOLDEN[0][2])
        self.assertTrue(bytes.fromhex(blob).startswith(b"PMCATSEM"))

    def test_digest_is_domain_separated_and_covers_every_semantic_field(self):
        base = GOLDEN[0][2]
        self.assertNotEqual(base, hashlib.sha256(bytes([0x11]) * 16).hexdigest())
        digests = {base}
        for variant in (GOLDEN[4], GOLDEN[5], GOLDEN[6], GOLDEN[1]):   # payload / schema version / target / actor
            digests.add(variant[2])
        self.assertEqual(len(digests), 5)
        for field, args in (("operation", (1, 1, 42, 2, 7, 1, bytes([0x11]) * 16)), ("actor_id", (9, 1, 43, 2, 7, 1, bytes([0x11]) * 16)),
                            ("target_type", (9, 1, 42, 3, 7, 1, bytes([0x11]) * 16)), ("target_absent", (9, 1, 42, None, None, 1, bytes([0x11]) * 16))):
            self.assertNotEqual(self.digest(*args), base, field)

    def test_digest_function_has_no_scope_nonce_time_or_key_parameter(self):
        names = self.q("SELECT pg_get_function_identity_arguments('catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea)'::regprocedure)")
        for forbidden in ("scope", "nonce", "issued", "expires", "key_id", "envelope", "command_id"):
            self.assertNotIn(forbidden, names)

    def test_digest_is_unaffected_by_attempt_metadata(self):
        for cmd, nonce, kw in ((C1, N1, dict(key="k1", scope=(1, 0))), (C2, N2, dict(key="other-key", scope=(3, 99),
                               issued="now() - interval '1 hour'", expires="now() + interval '1 hour'", envelope="sha256('different')"))):
            self.commit_full(cmd, nonce, **kw)
        self.assertEqual(self.q("SELECT count(DISTINCT request_digest) FROM catalog_security.command_ledger"), "1")
        self.assertEqual(self.q("SELECT encode(request_digest, 'hex') FROM catalog_security.command_ledger LIMIT 1"), GOLDEN[0][2])

    def test_unknown_version_and_invalid_fields_are_rejected(self):
        for call in ("compute_request_digest(2, 9, 1, 42, 2, 7, 1, '\\x11')", "compute_request_digest(1, 0, 1, 42, 2, 7, 1, '\\x11')",
                     "compute_request_digest(1, 9, 0, 42, 2, 7, 1, '\\x11')", "compute_request_digest(1, 9, 1, 0, 2, 7, 1, '\\x11')",
                     "compute_request_digest(1, 9, 1, 42, 2, NULL, 1, '\\x11')", "compute_request_digest(1, 9, 1, 42, NULL, 7, 1, '\\x11')",
                     "compute_request_digest(1, 9, 1, 42, 0, 7, 1, '\\x11')", "compute_request_digest(1, 9, 1, 42, 2, 0, 1, '\\x11')",
                     "compute_request_digest(1, 9, 1, 42, 2, 7, 0, '\\x11')", "compute_request_digest(1, 9, 1, 42, 2, 7, 65536, '\\x11')",
                     "compute_request_digest(1, 9, 1, 42, 2, 7, 1, ''::bytea)", "compute_request_digest(1, 9, 1, 42, 2, 7, 1, NULL)",
                     "compute_request_digest(1, 9, 1, 42, 2, 7, 1, decode(repeat('00', 1048577), 'hex'))"):
            self.assertFails(self.run_sql(f"SELECT catalog_security.{call};"), "22023")
        # boundary: exactly 1 MiB is accepted
        self.assertOk(self.run_sql("SELECT catalog_security.compute_request_digest(1, 9, 1, 42, 2, 7, 1, decode(repeat('00', 1048576), 'hex'));"))


# ---------------------------------------------------------------------------------------------------------------
@needs_db
class LedgerSchemaContractTests(LedgerCase):
    """Direct inserts as the ledger role (the only identity that passes the identity guards) prove the DB-level
    constraints themselves, independently of the API functions."""
    def direct(self, text):
        return self.run_sql(text, role=LEDGER)

    def command_row(self, cmd=C1, **over):
        v = dict(command_id=f"'{cmd}'", digest_version="1", operation="9", actor_type="1", actor_id="42", target_type="2", target_id="7", psv="1", payload=PAYLOAD)
        v.update(over)
        digest = over.get("digest", f"catalog_security.compute_request_digest({v['digest_version']}, {v['operation']}, {v['actor_type']}, {v['actor_id']}, {v['target_type']}, {v['target_id']}, {v['psv']}, {v['payload']})")
        return (f"INSERT INTO catalog_security.command_ledger (command_id, digest_version, request_digest, operation, actor_type, actor_id, target_type, target_id, payload_schema_version, payload) "
                f"VALUES ({v['command_id']}, {v['digest_version']}, {digest}, {v['operation']}, {v['actor_type']}, {v['actor_id']}, {v['target_type']}, {v['target_id']}, {v['psv']}, {v['payload']});")

    def test_check_constraints_reject_malformed_rows(self):
        bad = {
            "command_ledger_command_id_nonzero": dict(command_id=f"'{ZERO}'"),
            "command_ledger_digest_version_check": dict(digest_version="2", digest="'\\x00'::bytea"),
            "command_ledger_digest_shape": dict(digest="'\\x00'::bytea"),
            "command_ledger_operation_check": dict(operation="10"),
            "command_ledger_actor_check": dict(actor_type="3"),
            "command_ledger_target_check": dict(target_type="NULL"),
            "command_ledger_payload_check": dict(psv="65536"),
            "command_ledger_digest_matches_semantics": dict(digest="sha256('forged')"),
        }
        for name, over in bad.items():
            proc = self.direct(self.command_row(**over))
            # compute_request_digest (22023) or some CHECK (23514, any of them) may fire first; every path is a DB-level rejection
            self.assertNotEqual(proc.returncode, 0, name)
            self.assertRegex(proc.stderr, r"ERROR:  (23514|22023):", name)
        self.assertEqual(self.counts(), "0|0|0")

    def test_digest_that_does_not_match_the_semantic_fields_cannot_be_stored(self):
        # a digest computed over DIFFERENT semantics (here: actor 43) must not be accepted for actor 42
        forged = "catalog_security.compute_request_digest(1, 9, 1, 43, 2, 7, 1, " + PAYLOAD + ")"
        self.assertFails(self.direct(self.command_row(digest=forged)), "23514", "command_ledger_digest_matches_semantics")

    def test_unit_of_work_cannot_commit_incomplete(self):
        # command without nonce+outcome
        self.assertFails(self.direct("BEGIN;\n" + self.command_row() + "\nCOMMIT;"), "23514", "cannot commit without its nonce attempt and its outcome")
        # command + nonce, no outcome
        self.assertFails(self.run_sql("BEGIN;\n" + attempt(C1, N1) + "\nCOMMIT;"), "23514", "cannot commit without")
        self.assertEqual(self.counts(), "0|0|0")

    def test_nonce_and_outcome_integrity_constraints(self):
        self.commit_full(C1, N1)
        # second nonce attempt for the same command (exactly one initial attempt per command)
        nonce_row = lambda cmd, nonce, digest, **o: (  # noqa: E731
            f"INSERT INTO catalog_security.nonce_ledger (nonce, command_id, request_digest, key_id, envelope_digest, issued_at, expires_at, scope_type, scope_id) "
            f"VALUES ('{nonce}', '{cmd}', {digest}, '{o.get('key', 'k1')}', {o.get('env', 'sha256(\'e\')')}, now(), {o.get('exp', 'now() + interval \'1 minute\'')}, {o.get('st', 2)}, 7);")
        d1 = "(SELECT request_digest FROM catalog_security.command_ledger WHERE command_id = '%s')" % C1
        self.assertFails(self.direct(nonce_row(C1, N2, d1)), "23505", "nonce_ledger_command_id_key")
        # digest that is not the command's digest -> composite FK
        self.assertFails(self.direct("BEGIN;\n" + self.command_row(C2) + "\n" + nonce_row(C2, N2, "sha256('x')") + "\nCOMMIT;"), "23503", "nonce_ledger_command_fkey")
        # unknown command
        self.assertFails(self.direct(nonce_row("c0000000-0000-0000-0000-0000000000ff", N2, d1)), "23503", "nonce_ledger_command_fkey")
        for name, kw in (("nonce_ledger_key_id_format", dict(key="bad key")), ("nonce_ledger_envelope_digest_shape", dict(env="'\\x00'::bytea")),
                         ("nonce_ledger_window_check", dict(exp="now() - interval '1 day'")), ("nonce_ledger_scope_check", dict(st=9))):
            self.assertFails(self.direct(nonce_row("c0000000-0000-0000-0000-0000000000ff", N2, d1, **kw)), "23514", name)
        # outcome: second outcome for the command, wrong digest, wrong nonce pairing, bad values
        out = lambda cmd, digest, nonce, et=1, eid=1, hid=1, status="'SUCCEEDED'": (  # noqa: E731
            f"INSERT INTO catalog_security.command_outcomes (command_id, request_digest, nonce, outcome_status, result_schema_version, result_entity_type, result_entity_id, result_history_id) "
            f"VALUES ('{cmd}', {digest}, '{nonce}', {status}, 1, {et}, {eid}, {hid});")
        self.assertFails(self.direct(out(C1, d1, N1)), "23505", "command_outcomes_pkey")
        d2 = "(SELECT request_digest FROM catalog_security.command_ledger WHERE command_id = '%s')" % C2
        unit = lambda last: "BEGIN;\n" + self.command_row(C2) + "\n" + nonce_row(C2, N2, d2) + "\n" + last + "\nCOMMIT;"  # noqa: E731
        self.assertFails(self.direct(unit(out(C2, "sha256('x')", N2))), "23503", "command_outcomes_command_fkey")
        self.assertFails(self.direct(unit(out(C2, d2, N3))), "23503", "command_outcomes_nonce_fkey")
        for name, kw in (("command_outcomes_status_check", dict(status="'FAILED'")), ("command_outcomes_result_check", dict(eid=0))):
            self.assertFails(self.direct(out(C1, d1, N1, **kw)), "23514", name)
        self.assertEqual(self.counts(), "1|1|1")

    def test_foreign_keys_are_restrict_and_no_cascade_exists(self):
        self.assertEqual(self.q("SELECT count(*) FROM pg_constraint c WHERE c.connamespace = 'catalog_security'::regnamespace AND c.contype = 'f' AND (c.confdeltype <> 'r' OR c.confupdtype <> 'a')"), "0")
        self.assertEqual(self.q("SELECT count(*) FROM pg_constraint c WHERE c.connamespace = 'catalog_security'::regnamespace AND c.contype = 'f' AND c.conrelid::regclass::text ~ '(command_ledger|nonce_ledger|command_outcomes)$'"), "3")

    def test_constraint_inventory(self):
        self.assertEqual(self.q("SELECT string_agg(conname, ',' ORDER BY conname) FROM pg_constraint WHERE conrelid = 'catalog_security.nonce_ledger'::regclass AND contype <> 'n'"),
                         "nonce_ledger_command_fkey,nonce_ledger_command_id_key,nonce_ledger_envelope_digest_shape,nonce_ledger_key_id_format,"
                         "nonce_ledger_nonce_command_key,nonce_ledger_nonce_nonzero,nonce_ledger_pkey,nonce_ledger_scope_check,nonce_ledger_window_check")
        self.assertEqual(self.q("SELECT string_agg(conname, ',' ORDER BY conname) FROM pg_constraint WHERE conrelid = 'catalog_security.command_outcomes'::regclass AND contype <> 'n'"),
                         "command_outcomes_command_fkey,command_outcomes_nonce_fkey,command_outcomes_nonce_key,command_outcomes_pkey,command_outcomes_result_check,"
                         "command_outcomes_result_schema_check,command_outcomes_status_check")


# ---------------------------------------------------------------------------------------------------------------
@needs_db
class LedgerApiSemanticsTests(LedgerCase):
    def test_complete_unit_is_recorded_with_audit_metadata(self):
        self.commit_full(C1, N1)
        self.assertEqual(self.counts(), "1|1|1")
        self.assertEqual(self.q("SELECT operation||'|'||actor_type||'|'||actor_id||'|'||target_type||'|'||target_id||'|'||payload_schema_version||'|'||digest_version FROM catalog_security.command_ledger"), "9|1|42|2|7|1|1")
        self.assertEqual(self.q("SELECT (recorded_txid > 0)::text||(recorded_backend_pid > 0)::text||(recorded_at <= clock_timestamp())::text||(recorded_session_user <> '')::text FROM catalog_security.command_ledger"), "truetruetruetrue")
        self.assertEqual(self.q("SELECT key_id||'|'||scope_type||'|'||scope_id FROM catalog_security.nonce_ledger"), "k1|2|7")
        self.assertEqual(self.q("SELECT outcome_status||'|'||result_entity_type||'|'||result_entity_id||'|'||result_history_id||'|'||(committed_txid > 0)::text FROM catalog_security.command_outcomes"), "SUCCEEDED|1|100|200|true")
        # one transaction wrote all three
        self.assertEqual(self.q("SELECT count(DISTINCT t) FROM (SELECT recorded_txid t FROM catalog_security.command_ledger UNION ALL SELECT recorded_txid FROM catalog_security.nonce_ledger UNION ALL SELECT committed_txid FROM catalog_security.command_outcomes) x"), "1")

    def test_command_id_is_unique_and_the_stored_digest_is_server_computed(self):
        self.commit_full(C1, N1)
        self.assertFails(self.run_sql("BEGIN;\n" + attempt(C1, N2) + "\nCOMMIT;"), "23505", "command_ledger_pkey")
        self.assertFails(self.run_sql("BEGIN;\n" + attempt(C1, N2, actor=43) + "\nCOMMIT;"), "23505", "command_ledger_pkey")   # different digest: still no effect
        self.assertEqual(self.counts(), "1|1|1")
        self.assertEqual(self.q("SELECT encode(request_digest, 'hex') FROM catalog_security.command_ledger"), GOLDEN[0][2])

    def test_nonce_reuse_fails_across_commands_and_leaves_no_partial_row(self):
        self.commit_full(C1, N1)
        self.assertFails(self.run_sql("BEGIN;\n" + attempt(C2, N1) + "\n" + outcome(C2, N1, C2) + "\nCOMMIT;"), "23505", "nonce_ledger_pkey")
        self.assertEqual(self.counts(), "1|1|1")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.command_ledger WHERE command_id = '%s'" % C2), "0")

    def test_find_command_and_find_nonce_report_the_recorded_identity(self):
        self.commit_full(C1, N1)
        self.assertEqual(self.q(f"SELECT operation||'|'||actor_id||'|'||target_id||'|'||nonce||'|'||outcome_status||'|'||result_entity_id||'|'||result_history_id FROM catalog_security.find_command('{C1}')"),
                         f"9|42|7|{N1}|SUCCEEDED|100|200")
        self.assertEqual(self.q(f"SELECT count(*) FROM catalog_security.find_command('{C2}')"), "0")
        self.assertEqual(self.q(f"SELECT catalog_security.find_nonce('{N1}')"), C1)
        self.assertEqual(self.q(f"SELECT coalesce(catalog_security.find_nonce('{N2}')::text, 'none')"), "none")

    def test_no_unauthenticated_outcome_lookup_function_exists(self):
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace AND p.proname ~* 'get_command_outcome|get_outcome'"), "0")
        self.assertEqual(self.q("SELECT string_agg(p.proname, ',' ORDER BY p.proname) FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace AND p.proname ~ '^(verify_and_parse|consume_signed_command|lock_product_create_authority)$'"), "consume_signed_command,verify_and_parse")   # Stage 5: no preflight coordinator any more

    def test_ledger_api_requires_read_committed(self):
        proc = self.run_sql("BEGIN ISOLATION LEVEL REPEATABLE READ;\n" + attempt(C1, N1) + "\nROLLBACK;")
        self.assertFails(proc, "25000", "READ COMMITTED")
        self.assertFails(self.run_sql(f"BEGIN ISOLATION LEVEL SERIALIZABLE; SELECT catalog_security.lock_command_and_nonce('{C1}', '{N1}'); ROLLBACK;"), "25000", "READ COMMITTED")

    def test_nothing_is_ever_cleaned_up(self):
        for i, (c, n) in enumerate(((C1, N1), (C2, N2), (C3, N3)), 1):
            self.commit_full(c, n, actor=40 + i)
        before = _snap(self.db)
        self.assertEqual(self.counts(), "3|3|3")
        # no DELETE/TRUNCATE path exists even for the schema's own owner roles
        for who in (LEDGER, "pinmarket_key_registry", "pinmarket_verifier"):
            for table in TABLES:
                self.assertNotEqual(self.run_sql(f"DELETE FROM catalog_security.{table};", role=who).returncode, 0, (who, table))
                self.assertNotEqual(self.run_sql(f"TRUNCATE catalog_security.{table} CASCADE;", role=who).returncode, 0, (who, table))
        self.assertEqual(self.counts(), "3|3|3")
        self.assertEqual(_snap(self.db), before)
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc WHERE pronamespace = 'catalog_security'::regnamespace AND proname ~* '(cleanup|purge|prune|expire|delete|archive)'"), "0")


# ---------------------------------------------------------------------------------------------------------------
@needs_db
class LedgerPrivilegeAndBypassTests(LedgerCase):
    """Direct-DML bypass analysis: who can write the ledgers, and through what."""
    FORGED = f"""BEGIN;
        INSERT INTO catalog_security.command_ledger (command_id, digest_version, request_digest, operation, actor_type, actor_id, target_type, target_id, payload_schema_version, payload)
          VALUES ('{C3}', 1, catalog_security.compute_request_digest(1, 9, 1, 42, 2, 7, 1, {PAYLOAD}), 9, 1, 42, 2, 7, 1, {PAYLOAD});
        INSERT INTO catalog_security.nonce_ledger (nonce, command_id, request_digest, key_id, envelope_digest, issued_at, expires_at, scope_type, scope_id)
          VALUES ('{N3}', '{C3}', (SELECT request_digest FROM catalog_security.command_ledger WHERE command_id = '{C3}'), 'k1', sha256('e'), now(), now() + interval '1 minute', 2, 7);
        INSERT INTO catalog_security.command_outcomes (command_id, request_digest, nonce, outcome_status, result_schema_version, result_entity_type, result_entity_id, result_history_id)
          VALUES ('{C3}', (SELECT request_digest FROM catalog_security.command_ledger WHERE command_id = '{C3}'), '{N3}', 'SUCCEEDED', 1, 1, 1, 1);
        COMMIT;"""

    def test_no_role_but_the_ledger_owner_holds_any_privilege(self):
        roles = ("pinmarket_runtime", "pinmarket_migrator", "pinmarket_verifier", "pinmarket_initial_history_writer", "pinmarket_key_admin", "pinmarket_key_registry", "pinmarket_owner")
        for who in roles:
            for table in TABLES:
                self.assertEqual(self.q(f"SELECT has_table_privilege('{who}', 'catalog_security.{table}', 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"), "f", (who, table))
            for fn in API:
                # Stage 5: the ledger API EXECUTE belongs to the verifier (the owner of consume_signed_command) and to nobody else
                self.assertEqual(self.q(f"SELECT has_function_privilege('{who}', 'catalog_security.{fn}', 'EXECUTE')"),
                                 "t" if who == "pinmarket_verifier" else "f", (who, fn))
        # the Runtime has schema USAGE only to reach consume_signed_command; it has no ledger table or ledger API privilege
        self.assertEqual(self.q(f"SELECT has_schema_privilege('pinmarket_runtime', 'catalog_security', 'USAGE')::text"), "true")
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace AND has_function_privilege('public', p.oid, 'EXECUTE')"), "0")   # PUBLIC
        for table in TABLES:
            self.assertEqual(self.q(f"SELECT coalesce(relacl::text, 'owner-only') FROM pg_class WHERE oid = 'catalog_security.{table}'::regclass"), "owner-only")

    def test_ownership_acl_search_path_and_security_attributes(self):
        self.assertEqual(self.q("SELECT string_agg(c.relname||':'||pg_get_userbyid(c.relowner), ',' ORDER BY c.relname) FROM pg_class c WHERE c.relnamespace = 'catalog_security'::regnamespace AND c.relkind = 'r' AND c.relname IN ('command_ledger','nonce_ledger','command_outcomes')"),
                         f"command_ledger:{LEDGER},command_outcomes:{LEDGER},nonce_ledger:{LEDGER}")
        rows = self.q("SELECT string_agg(p.proname||':'||pg_get_userbyid(p.proowner)||':'||p.prosecdef||':'||coalesce(p.proconfig::text,'-')||':'||coalesce(p.proacl::text,'-'), E'\\n' ORDER BY p.proname) "
                      "FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace AND p.proname IN ('compute_request_digest','lock_command_and_nonce','record_command_attempt','record_command_outcome','find_command','find_nonce')").splitlines()
        self.assertEqual(len(rows), 6)
        for row in rows:
            name, owner, secdef, config, acl = row.split(":", 4)
            self.assertEqual(owner, LEDGER, name)
            self.assertEqual(acl, "{%s=X/%s,%s=X/%s}" % (LEDGER, LEDGER, VERIFIER, LEDGER), name)
            if name in ("record_command_attempt", "record_command_outcome", "find_command", "find_nonce"):
                self.assertEqual(secdef, "true", name)
                self.assertIn("search_path=pg_catalog, catalog_security, pg_temp", config, name)
            else:
                self.assertEqual(secdef, "false", name)
                self.assertIn("search_path=pg_catalog, pg_temp", config, name)
        self.assertEqual(self.q(f"SELECT rolcanlogin::text||rolsuper::text||rolinherit::text FROM pg_roles WHERE rolname = '{LEDGER}'"), "falsefalsetrue")
        self.assertEqual(self.q(f"SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.roleid, m.member) WHERE r.rolname = '{LEDGER}'"), "0")

    def test_runtime_migrator_and_other_identities_are_denied_every_operation(self):
        self.commit_full(C1, N1)
        stmts = []
        for table in TABLES:
            stmts += [f"SELECT * FROM catalog_security.{table};", f"DELETE FROM catalog_security.{table};", f"UPDATE catalog_security.{table} SET recorded_at = now();" if table != "command_outcomes" else "UPDATE catalog_security.command_outcomes SET committed_at = now();",
                      f"TRUNCATE catalog_security.{table};"]
        stmts += [self.FORGED, attempt(C3, N3), outcome(C1, N1, C1), f"SELECT catalog_security.find_command('{C1}');", f"SELECT catalog_security.find_nonce('{N1}');",
                  f"SELECT catalog_security.lock_command_and_nonce('{C1}', '{N1}');", "SELECT catalog_security.compute_request_digest(1, 9, 1, 42, 2, 7, 1, '\\x11');"]
        api_stmts = {s for s in stmts if "catalog_security.find_" in s or "catalog_security.lock_command" in s or "compute_request_digest" in s
                     or s == attempt(C3, N3) or s == outcome(C1, N1, C1)}
        for who in ("pinmarket_runtime", "pinmarket_migrator", "pinmarket_initial_history_writer", "pinmarket_key_admin", "pinmarket_verifier", "pinmarket_key_registry"):
            for stmt in stmts:
                if who == "pinmarket_verifier" and stmt in api_stmts:
                    continue    # Stage 5: the verifier legitimately holds EXECUTE on the ledger API (never on a table, never a forged unit)
                self.assertFails(run(self.db, stmt, session_user=who), "42501", "permission denied")
        self.assertEqual(self.counts(), "1|1|1")

    def test_verifier_with_a_matching_forged_unit_cannot_commit(self):
        # the Stage 3 lesson: ownership must not be a bypass; the verifier owns none of the ledger objects
        before = self.counts()
        self.assertFails(self.run_sql(self.FORGED, session_user="pinmarket_verifier"), "42501", "permission denied")
        self.assertFails(self.run_sql(self.FORGED, session_user="pinmarket_key_registry"), "42501", "permission denied")
        self.assertEqual(self.counts(), before)

    def test_superuser_direct_dml_is_stopped_by_the_identity_guards(self):
        self.assertFails(self.run_sql(self.FORGED), "42501", "only by the ledger API")
        self.assertEqual(self.counts(), "0|0|0")

    def test_residual_superuser_can_impersonate_the_ledger_role(self):
        # documented limit: superusers can SET ROLE to any role (outside the threat model, as in Stage 3)
        self.assertOk(self.run_sql(self.FORGED, role=LEDGER))
        self.assertEqual(self.counts(), "1|1|1")

    def test_guards_hold_even_for_the_ledger_role_itself(self):
        self.commit_full(C1, N1)
        for table in TABLES:
            for stmt in (f"DELETE FROM catalog_security.{table};", f"TRUNCATE catalog_security.{table} CASCADE;"):
                self.assertFails(self.run_sql(stmt, role=LEDGER), "42501", "append-only")
        self.assertFails(self.run_sql("UPDATE catalog_security.command_ledger SET actor_id = 99;", role=LEDGER), "42501", "append-only")
        self.assertFails(self.run_sql("UPDATE catalog_security.nonce_ledger SET key_id = 'zz';", role=LEDGER), "42501", "append-only")
        self.assertFails(self.run_sql("UPDATE catalog_security.command_outcomes SET result_entity_id = 999;", role=LEDGER), "42501", "append-only")
        self.assertEqual(self.counts(), "1|1|1")

    def test_other_identities_cannot_take_the_ledger_role(self):
        for who in ("pinmarket_runtime", "pinmarket_migrator", "pinmarket_verifier", "pinmarket_key_registry", "pinmarket_key_admin", "pinmarket_initial_history_writer"):
            self.assertEqual(self.q(f"SELECT pg_has_role('{who}', '{LEDGER}', 'USAGE')::text||pg_has_role('{who}', '{LEDGER}', 'SET')::text"), "falsefalse", who)

    def test_schema_ownership_stays_with_the_registry_and_verify_is_clean(self):
        self.assertEqual(self.q("SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = 'catalog_security'"), "pinmarket_key_registry")
        self.verify()


# ---------------------------------------------------------------------------------------------------------------
PROBE = """
CREATE ROLE zz_probe_owner NOLOGIN;
GRANT USAGE ON SCHEMA catalog_security TO zz_probe_owner;
GRANT EXECUTE ON FUNCTION catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea),
                         catalog_security.lock_command_and_nonce(uuid,uuid),
                         catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea),
                         catalog_security.record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint),
                         catalog_security.find_command(uuid), catalog_security.find_nonce(uuid) TO zz_probe_owner;
CREATE SCHEMA zz_probe AUTHORIZATION zz_probe_owner;
CREATE TABLE zz_probe.effects (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, command_id uuid NOT NULL UNIQUE, note text);
ALTER TABLE zz_probe.effects OWNER TO zz_probe_owner;
-- TEST-ONLY stand-in for the future consume_signed_command: same protocol, no crypto, no Product.
CREATE FUNCTION zz_probe.run(p_command uuid, p_nonce uuid, p_actor bigint, p_target bigint, p_payload bytea,
                             p_fail text DEFAULT NULL, p_sleep double precision DEFAULT 0, p_scope bigint DEFAULT 7)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, catalog_security, zz_probe, pg_temp AS $f$
DECLARE
    c record; v_digest bytea; v_id bigint;
BEGIN
    PERFORM catalog_security.lock_command_and_nonce(p_command, p_nonce);                       -- L1
    SELECT * INTO c FROM catalog_security.find_command(p_command);
    v_digest := catalog_security.compute_request_digest(1, 9, 1, p_actor, 2, p_target, 1, p_payload);
    IF FOUND THEN
        IF c.request_digest <> v_digest THEN
            RAISE EXCEPTION 'command_id_conflict' USING ERRCODE = '23505';
        END IF;
        RETURN 'REPLAY:' || c.result_entity_id || ':' || c.result_history_id;                   -- no write at all
    END IF;
    IF catalog_security.find_nonce(p_nonce) IS NOT NULL THEN
        RAISE EXCEPTION 'nonce_reused' USING ERRCODE = '23505';
    END IF;
    PERFORM catalog_security.record_command_attempt(p_command, p_nonce, 'k1', sha256('env'), now(), now() + interval '5 minutes', 2, p_scope,
                                                    1, 9, 1, p_actor, 2, p_target, 1, p_payload);
    IF p_fail = 'after_attempt' THEN RAISE EXCEPTION 'injected failure after attempt' USING ERRCODE = 'XX001'; END IF;
    INSERT INTO zz_probe.effects (command_id, note) VALUES (p_command, 'effect') RETURNING id INTO v_id;
    IF p_fail = 'after_effect' THEN RAISE EXCEPTION 'injected failure after effect' USING ERRCODE = 'XX001'; END IF;
    IF p_sleep > 0 THEN PERFORM pg_sleep(p_sleep); END IF;
    PERFORM catalog_security.record_command_outcome(p_command, v_digest, p_nonce, 1, v_id, v_id);
    IF p_fail = 'after_outcome' THEN RAISE EXCEPTION 'injected failure after outcome' USING ERRCODE = 'XX001'; END IF;
    RETURN 'CREATED:' || v_id;
END $f$;
ALTER FUNCTION zz_probe.run(uuid, uuid, bigint, bigint, bytea, text, double precision, bigint) OWNER TO zz_probe_owner;
"""


class ProbeCase(LedgerCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: (h.sh("DROP OWNED BY zz_probe_owner", self.db, check=False), h.sh("DROP ROLE IF EXISTS zz_probe_owner", check=False)))
        h.sh("DROP ROLE IF EXISTS zz_probe_owner", check=False)
        self.assertOk(self.run_sql(PROBE))

    def call(self, cmd, nonce, actor=42, target=7, payload=PAYLOAD, **kw):
        extra = "".join(f", p_{k} => {v}" for k, v in kw.items())
        return self.run_sql(f"SELECT zz_probe.run('{cmd}', '{nonce}', {actor}, {target}, {payload}{extra});")

    def effects(self):
        return self.q("SELECT count(*) FROM zz_probe.effects")

    def popen(self, sql_text):
        proc = subprocess.Popen([h.PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        proc.stdin.write("\\set VERBOSITY verbose\n" + sql_text + "\n")
        proc.stdin.flush()
        return proc

    def finish(self, proc):
        out, err = proc.communicate(timeout=60)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


@needs_db
class AtomicityProbeTests(ProbeCase):
    def test_probe_cannot_be_used_by_roles_without_the_test_grant_and_the_package_grants_nothing(self):
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace AND p.proacl::text ~ 'zz_probe'"), "6")   # test scaffolding only
        h.sh("DROP SCHEMA zz_probe CASCADE", self.db)
        h.sh("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA catalog_security FROM zz_probe_owner; REVOKE USAGE ON SCHEMA catalog_security FROM zz_probe_owner", self.db)
        self.verify()   # removing the scaffolding restores the exact package state (it was the ONLY difference)

    def test_happy_path_writes_all_four_effects_atomically(self):
        self.assertEqual(self.assertOk(self.call(C1, N1)), "CREATED:1")
        self.assertEqual(self.counts(), "1|1|1")
        self.assertEqual(self.effects(), "1")

    def test_failure_after_each_step_rolls_everything_back(self):
        for step in ("after_attempt", "after_effect", "after_outcome"):
            self.assertFails(self.call(C1, N1, fail=f"'{step}'"), "XX001", "injected failure")
            self.assertEqual(self.counts(), "0|0|0", step)
            self.assertEqual(self.effects(), "0", step)

    def test_retry_after_failure_with_the_same_command_id_creates_exactly_one_effect(self):
        self.assertFails(self.call(C1, N1, fail="'after_effect'"), "XX001")
        self.assertEqual(self.assertOk(self.call(C1, N2)), "CREATED:2")        # identity sequence advanced by the rolled-back try; effect count is what matters
        self.assertEqual(self.counts(), "1|1|1")
        self.assertEqual(self.effects(), "1")
        self.assertEqual(self.q("SELECT nonce FROM catalog_security.nonce_ledger"), N2)   # the failed attempt's nonce was NOT consumed

    def test_replay_with_same_semantics_returns_the_recorded_result_with_no_new_effect_even_with_a_new_nonce(self):
        self.assertOk(self.call(C1, N1))
        before = (self.counts(), self.effects(), _snap(self.db))
        self.assertEqual(self.assertOk(self.call(C1, N1)), "REPLAY:1:1")           # identical envelope again
        self.assertEqual(self.assertOk(self.call(C1, N2, scope=99)), "REPLAY:1:1")   # re-signed: fresh nonce, other scope/metadata
        self.assertEqual((self.counts(), self.effects(), _snap(self.db)), before)
        self.assertEqual(self.q(f"SELECT count(*) FROM catalog_security.nonce_ledger WHERE nonce = '{N2}'"), "0")   # a replay consumes no nonce

    def test_same_command_id_with_a_different_digest_is_a_conflict_without_effect(self):
        self.assertOk(self.call(C1, N1))
        before = (self.counts(), self.effects())
        for kw in (dict(actor=43), dict(target=8), dict(payload=PAYLOAD2)):
            self.assertFails(self.call(C1, N2, **kw), "23505", "command_id_conflict")
        self.assertEqual((self.counts(), self.effects()), before)

    def test_nonce_reuse_by_another_command_is_rejected_without_effect(self):
        self.assertOk(self.call(C1, N1))
        self.assertFails(self.call(C2, N1), "23505", "nonce_reused")
        self.assertEqual((self.counts(), self.effects()), ("1|1|1", "1"))

    def test_ledger_rows_and_effect_are_in_one_transaction(self):
        self.assertOk(self.call(C1, N1))
        self.assertEqual(self.q("SELECT (SELECT recorded_txid FROM catalog_security.command_ledger) = (SELECT committed_txid FROM catalog_security.command_outcomes) AND "
                                "(SELECT recorded_txid FROM catalog_security.nonce_ledger) = (SELECT committed_txid FROM catalog_security.command_outcomes)"), "t")

    def test_probe_in_one_transaction_with_a_later_error_leaves_nothing(self):
        proc = self.run_sql(f"BEGIN; SELECT zz_probe.run('{C1}', '{N1}', 42, 7, {PAYLOAD}); SELECT 1/0; COMMIT;")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual((self.counts(), self.effects()), ("0|0|0", "0"))


@needs_db
class LedgerConcurrencyTests(ProbeCase):
    """Two real, independent PostgreSQL backends."""
    DELAY = 0.8

    def race(self, first, second):
        a = self.popen(first)
        time.sleep(self.DELAY)
        b = self.run_sql(second)
        return self.finish(a), b

    def test_same_command_same_digest_has_one_winner_and_the_loser_replays(self):
        a, b = self.race(f"SELECT zz_probe.run('{C1}', '{N1}', 42, 7, {PAYLOAD}, p_sleep => 2);", f"SELECT zz_probe.run('{C1}', '{N2}', 42, 7, {PAYLOAD});")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(a.stdout.strip(), "CREATED:1")
        self.assertEqual(b.stdout.strip(), "REPLAY:1:1", b.stderr)
        self.assertEqual((self.counts(), self.effects()), ("1|1|1", "1"))

    def test_same_command_different_digest_loser_gets_a_conflict_and_no_effect(self):
        a, b = self.race(f"SELECT zz_probe.run('{C1}', '{N1}', 42, 7, {PAYLOAD}, p_sleep => 2);", f"SELECT zz_probe.run('{C1}', '{N2}', 43, 7, {PAYLOAD});")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertFails(b, "23505", "command_id_conflict")
        self.assertEqual((self.counts(), self.effects()), ("1|1|1", "1"))
        self.assertEqual(self.q("SELECT actor_id FROM catalog_security.command_ledger"), "42")

    def test_different_commands_with_the_same_nonce_exactly_one_succeeds(self):
        a, b = self.race(f"SELECT zz_probe.run('{C1}', '{N1}', 42, 7, {PAYLOAD}, p_sleep => 2);", f"SELECT zz_probe.run('{C2}', '{N1}', 44, 7, {PAYLOAD});")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertFails(b, "23505", "nonce_reused")
        self.assertEqual((self.counts(), self.effects()), ("1|1|1", "1"))

    def test_same_nonce_raced_head_to_head_never_creates_two_effects(self):
        # two commands, one nonce, both start together with no head start (statement-level race, 4 repetitions)
        for i in range(4):
            cmds = (f"c1000000-0000-0000-0000-{i:012d}", f"c2000000-0000-0000-0000-{i:012d}")
            nonce = f"a1000000-0000-0000-0000-{i:012d}"
            procs = [self.popen(f"SELECT zz_probe.run('{c}', '{nonce}', {42 + k}, 7, {PAYLOAD});") for k, c in enumerate(cmds)]
            results = [self.finish(p) for p in procs]
            self.assertEqual(sum(1 for r in results if r.returncode == 0), 1, [r.stderr for r in results])
            self.assertEqual(self.q(f"SELECT count(*) FROM catalog_security.nonce_ledger WHERE nonce = '{nonce}'"), "1")
        self.assertEqual(self.effects(), "4")

    def test_same_command_with_different_nonces_has_one_recorded_nonce_and_one_effect(self):
        a, b = self.race(f"SELECT zz_probe.run('{C1}', '{N1}', 42, 7, {PAYLOAD}, p_sleep => 2);", f"SELECT zz_probe.run('{C1}', '{N3}', 42, 7, {PAYLOAD});")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(b.stdout.strip(), "REPLAY:1:1")
        self.assertEqual(self.q("SELECT string_agg(nonce::text, ',') FROM catalog_security.nonce_ledger"), N1)
        self.assertEqual(self.effects(), "1")

    def test_failure_in_the_winner_lets_the_waiting_attempt_execute_and_commit_once(self):
        a = self.popen(f"SELECT zz_probe.run('{C1}', '{N1}', 42, 7, {PAYLOAD}, p_fail => 'after_effect', p_sleep => 0);\n")
        # the winner fails before releasing; whoever waits then performs the initial execution
        b = self.run_sql(f"SELECT zz_probe.run('{C1}', '{N2}', 42, 7, {PAYLOAD});")
        a = self.finish(a)
        outcomes = sorted([a.returncode, b.returncode])
        self.assertIn(0, outcomes)
        self.assertEqual((self.counts(), self.effects()), ("1|1|1", "1"))

    def test_concurrent_outcome_creation_for_one_command_creates_exactly_one_outcome(self):
        # two backends try to record an outcome for the same already-attempted command (no advisory lock: the DB constraints decide)
        setup = self.popen(f"BEGIN;\n{attempt(C1, N1)}\nSELECT pg_sleep(1.5);\n{outcome(C1, N1, C1, (1, 1, 1))}\nCOMMIT;")
        time.sleep(self.DELAY)
        second = self.run_sql(f"BEGIN;\n{outcome(C1, N1, C1, (1, 2, 2))}\nCOMMIT;")
        first = self.finish(setup)
        # the second backend cannot even see the uncommitted command: FK/uniqueness reject it, or it waits and then hits the PK
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertNotEqual(second.returncode, 0)
        self.assertRegex(second.stderr, r"ERROR:  (23502|23503|23505|23514):")
        self.assertEqual(self.counts(), "1|1|1")
        self.assertEqual(self.q("SELECT result_entity_id FROM catalog_security.command_outcomes"), "1")

    def test_two_outcome_inserts_race_on_one_committed_attempt_unit(self):
        # unit committed up to the outcome; two competing outcome writers: exactly one row
        self.commit_full(C1, N1)
        a = self.popen(f"BEGIN;\n{outcome(C1, N1, C1, (1, 8, 8))}\nSELECT pg_sleep(1.5);\nCOMMIT;")
        time.sleep(self.DELAY)
        b = self.run_sql(f"BEGIN;\n{outcome(C1, N1, C1, (1, 9, 9))}\nCOMMIT;")
        a = self.finish(a)
        # the unit is already complete: every further outcome writer is rejected, the original outcome stands
        self.assertNotEqual(a.returncode, 0)
        self.assertNotEqual(b.returncode, 0)
        self.assertRegex(a.stderr + b.stderr, r"ERROR:  23505:")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.command_outcomes"), "1")
        self.assertEqual(self.q("SELECT result_entity_id FROM catalog_security.command_outcomes"), "100")   # the original committed outcome stands

    def test_lock_order_is_numeric_and_deadlock_free_for_crossed_command_nonce_pairs(self):
        # (command X, nonce Y) against (command Y-as-uuid, nonce X-as-uuid): the hash order differs per key domain;
        # a numeric lock order must make crossed pairs deadlock-free (no 40P01), ever.
        x, y = "d0000000-0000-0000-0000-000000000001", "d0000000-0000-0000-0000-000000000002"
        for i in range(6):
            p1 = self.popen(f"BEGIN; SELECT catalog_security.lock_command_and_nonce('{x}', '{y}'); SELECT pg_sleep(0.3); COMMIT;")
            p2 = self.popen(f"BEGIN; SELECT catalog_security.lock_command_and_nonce('{y}', '{x}'); SELECT pg_sleep(0.3); COMMIT;")
            for p in (p1, p2):
                r = self.finish(p)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("40P01", r.stderr)

    def test_ledger_inserts_take_no_lock_outside_the_documented_order(self):
        # LOCK ORDER: advisory (L1) first, ledger row inserts last (L6); the ledger tables take no row locks on other domains
        self.assertEqual(self.q("SELECT count(*) FROM pg_constraint c WHERE c.conrelid IN ('catalog_security.command_ledger'::regclass, 'catalog_security.nonce_ledger'::regclass, 'catalog_security.command_outcomes'::regclass) AND c.contype = 'f' AND c.confrelid::regclass::text !~ 'catalog_security\\.(command_ledger|nonce_ledger)$'"), "0")
        self.assertEqual(self.q("SELECT count(*) FROM pg_constraint c WHERE c.conrelid IN ('catalog_security.command_ledger'::regclass, 'catalog_security.nonce_ledger'::regclass, 'catalog_security.command_outcomes'::regclass) AND c.contype = 'f' AND c.confrelid::regclass::text ~ '^public\\.'"), "0")


# ---------------------------------------------------------------------------------------------------------------
V2 = Path(__file__).resolve().parent / "fixtures" / "installer_v2" / "manifest.json"


@needs_db
class LedgerInstallerTests(LedgerCase):
    def test_rerun_of_the_same_version_changes_nothing(self):
        self.commit_full(C1, N1)
        before = _snap(self.db)
        for _ in range(2):
            self.install()
        self.assertEqual(_snap(self.db), before)
        self.assertEqual(self.counts(), "1|1|1")
        self.assertEqual(self.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state"), "5")

    def assertDrift(self, mutation, *needles):
        self.sql(mutation)
        before = _snap(self.db)
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        for needle in needles:
            self.assertIn(needle, str(err))
        self.assertEqual(_snap(self.db), before, "verify must never change the database")
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertEqual(_snap(self.db), before, "install re-run must not self-heal")

    def test_drift_dropped_or_disabled_triggers(self):
        self.assertDrift("DROP TRIGGER command_ledger_complete ON catalog_security.command_ledger", "command_ledger_complete")
        self.assertDrift("ALTER TABLE catalog_security.nonce_ledger DISABLE TRIGGER nonce_ledger_insert_guard", "nonce_ledger_insert_guard")
        self.assertDrift("DROP TRIGGER command_outcomes_no_truncate ON catalog_security.command_outcomes", "command_outcomes_no_truncate")
        self.assertDrift("CREATE TRIGGER zz_extra BEFORE INSERT ON catalog_security.command_outcomes FOR EACH ROW EXECUTE FUNCTION catalog_security.append_only_guard_fn()", "zz_extra")

    def test_drift_completeness_trigger_made_immediate(self):
        self.assertDrift("DROP TRIGGER command_ledger_complete ON catalog_security.command_ledger; "
                         "CREATE CONSTRAINT TRIGGER command_ledger_complete AFTER INSERT ON catalog_security.command_ledger FOR EACH ROW EXECUTE FUNCTION catalog_security.command_ledger_complete_fn()",
                         "command_ledger_complete")

    def test_drift_function_body_and_attributes(self):
        self.assertDrift("CREATE OR REPLACE FUNCTION catalog_security.find_nonce(p_nonce uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER "
                         "SET search_path = pg_catalog, catalog_security, pg_temp AS $b$ SELECT NULL::uuid $b$", "find_nonce", "body")
        self.assertDrift("ALTER FUNCTION catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea) VOLATILE", "compute_request_digest", "volatility")
        self.assertDrift("ALTER FUNCTION catalog_security.find_nonce(uuid) SET search_path = public", "find_nonce", "proconfig")
        self.assertDrift("ALTER FUNCTION catalog_security.record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint) SECURITY INVOKER", "record_command_outcome", "SECURITY DEFINER")
        self.assertDrift("ALTER FUNCTION catalog_security.find_command(uuid) OWNER TO pinmarket_verifier", "find_command", "owner expected")

    def test_drift_execute_granted_to_anyone(self):
        self.assertDrift("GRANT EXECUTE ON FUNCTION catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea) TO pinmarket_runtime",
                         "record_command_attempt", "ACL")

    def test_drift_public_execute_and_verifier_execute(self):
        self.assertDrift("GRANT EXECUTE ON FUNCTION catalog_security.find_command(uuid) TO PUBLIC", "find_command", "ACL")

    def test_drift_table_privileges_and_ownership(self):
        self.assertDrift("GRANT SELECT ON catalog_security.command_outcomes TO pinmarket_runtime", "command_outcomes", "ACL")
        self.assertDrift("ALTER TABLE catalog_security.command_ledger OWNER TO pinmarket_verifier", "command_ledger", "owner expected")

    def test_drift_constraints_columns_indexes(self):
        self.assertDrift("ALTER TABLE catalog_security.command_ledger DROP CONSTRAINT command_ledger_digest_matches_semantics", "command_ledger_digest_matches_semantics")
        self.assertDrift("ALTER TABLE catalog_security.nonce_ledger DROP CONSTRAINT nonce_ledger_command_id_key", "nonce_ledger_command_id_key")
        self.assertDrift("ALTER TABLE catalog_security.command_outcomes DROP CONSTRAINT command_outcomes_nonce_fkey", "command_outcomes_nonce_fkey")
        self.assertDrift("ALTER TABLE catalog_security.command_outcomes ADD COLUMN note text", "column definitions drift")
        self.assertDrift("CREATE INDEX zz_idx ON catalog_security.nonce_ledger (key_id)", "zz_idx")
        self.assertDrift("ALTER TABLE catalog_security.command_ledger ENABLE ROW LEVEL SECURITY", "row-level security")

    def test_drift_extra_object_in_schema_and_schema_usage_for_runtime(self):
        self.assertDrift("CREATE TABLE catalog_security.zz_extra (x int)", "relations expected")
        self.assertDrift("GRANT USAGE ON SCHEMA catalog_security TO pinmarket_runtime", "schema catalog_security")

    def test_ledger_role_membership_drift(self):
        self.assertDrift(f"GRANT {LEDGER} TO pinmarket_runtime", "membership")


@needs_db
class UpgradeV2ToV3Tests(DbCase):
    """A genuine v2 installation (frozen copy of the v2 package) is upgraded in place to v3: the installed state is
    verified against the pinned v2 manifest BEFORE any DDL, v1/v2 objects are never re-applied, and ledgers appear
    exactly as in a fresh v3 install."""

    V3 = V2.parent.parent / "installer_v3" / "manifest.json"   # since Stage 5 the v3 package is a frozen fixture; v4 is current

    def setUp(self):
        super().setUp()
        h.sh("DROP EXTENSION IF EXISTS pgsodium", self.db)   # a v2/v3 estate has no pgsodium (its event trigger is not in those manifests)
        self.addCleanup(h.sh, "CREATE EXTENSION IF NOT EXISTS pgsodium", self.db, check=False)

    def roles_phase(self):
        installer.install("roles", dsn=self.dsn, psql=h.PSQL)

    def install_v2(self):
        for role in ("pinmarket_command_ledger",):
            h.sh(f"DROP ROLE IF EXISTS {role}", check=False)   # a real v2 estate has no ledger role
        installer.install("objects", dsn=self.dsn, psql=h.PSQL, manifest_path=V2)

    def install_v3(self):
        return installer.install("all", dsn=self.dsn, psql=h.PSQL, manifest_path=self.V3)

    def test_pinned_previous_manifest_is_the_v2_package_byte_for_byte(self):
        self.assertEqual(V2.read_bytes(), (self.V3.parent / "manifest_v2.json").read_bytes())
        self.assertEqual(json.loads(self.V3.read_text())["previous_manifest_sha256"],
                         installer.canonical_sha256(json.loads((self.V3.parent / "manifest_v2.json").read_text())))

    def test_upgrade_adds_only_the_v3_objects_and_one_state_row(self):
        self.install_v2()
        installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=V2)
        self.assertEqual(self.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state"), "2")
        old = self.q("SELECT string_agg(x, E'\\n' ORDER BY x) FROM (SELECT p.oid::regprocedure||'|'||pg_get_userbyid(proowner)||'|'||prosecdef||'|'||coalesce(proacl::text,'')||'|'||coalesce(proconfig::text,'')||'|'||md5(prosrc) x "
                     "FROM pg_proc p WHERE p.pronamespace IN ('catalog_security'::regnamespace) OR p.proname = 'catalog_product_category_initial_assignment_fn') s")
        old_tables = self.q("SELECT string_agg(c.relname||'|'||pg_get_userbyid(c.relowner)||'|'||coalesce(c.relacl::text,''), E'\\n' ORDER BY c.relname) FROM pg_class c WHERE c.relnamespace = 'catalog_security'::regnamespace AND c.relkind = 'r'")
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", installer.verify, dsn=self.dsn, psql=h.PSQL, manifest_path=self.V3)   # v3 package against a v2 estate: not yet installed
        self.install_v3()
        installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=self.V3)
        self.assertEqual(self.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state"), "2,3")
        for line in old.splitlines():
            self.assertIn(line, self.q("SELECT string_agg(x, E'\\n' ORDER BY x) FROM (SELECT p.oid::regprocedure||'|'||pg_get_userbyid(proowner)||'|'||prosecdef||'|'||coalesce(proacl::text,'')||'|'||coalesce(proconfig::text,'')||'|'||md5(prosrc) x "
                                       "FROM pg_proc p WHERE p.pronamespace IN ('catalog_security'::regnamespace) OR p.proname = 'catalog_product_category_initial_assignment_fn') s"))
        for line in old_tables.splitlines():
            self.assertIn(line, self.q("SELECT string_agg(c.relname||'|'||pg_get_userbyid(c.relowner)||'|'||coalesce(c.relacl::text,''), E'\\n' ORDER BY c.relname) FROM pg_class c WHERE c.relnamespace = 'catalog_security'::regnamespace AND c.relkind = 'r'"))
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.command_ledger"), "0")
        before = _snap(self.db)
        self.install_v3()
        self.assertEqual(_snap(self.db), before)

    def test_upgrade_and_fresh_install_reach_the_same_state(self):
        self.install_v2()
        self.install_v3()
        other = h.fresh_db()
        self.addCleanup(h.drop_db, other)
        h.sh("DROP EXTENSION IF EXISTS pgsodium", other)
        installer.install("objects", dsn=h.as_dsn(other), psql=h.PSQL, manifest_path=self.V3)
        self.assertEqual(h.q(h.SNAPSHOT_NOSTATE, other), h.q(h.SNAPSHOT_NOSTATE, self.db))

    def test_upgrade_preserves_existing_key_registry_data(self):
        self.install_v2()
        self.sql("CREATE ROLE pinmarket_key_operator LOGIN")
        self.sql("GRANT pinmarket_key_admin TO pinmarket_key_operator WITH ADMIN FALSE, INHERIT FALSE, SET TRUE")
        self.addCleanup(lambda: h.sh("DROP ROLE IF EXISTS pinmarket_key_operator", check=False))
        proc = run(self.db, "SELECT catalog_security.register_public_key('k1', decode(repeat('ab',32),'hex'), now() - interval '1 minute', now() + interval '1 day', 'pre-upgrade');",
                   session_user=OPERATOR, role="pinmarket_key_admin")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.sql("REVOKE pinmarket_key_admin FROM pinmarket_key_operator")   # the roles phase refuses unexpected memberships
        self.install_v3()
        self.assertEqual(self.q("SELECT count(*)||'|'||min(status) FROM catalog_security.public_keys"), "1|PENDING")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.key_audit_log"), "1")

    def test_drifted_v2_state_blocks_the_upgrade_before_any_ddl(self):
        self.install_v2()
        self.roles_phase()
        self.sql("GRANT EXECUTE ON FUNCTION catalog_security.register_public_key(text, bytea, timestamptz, timestamptz, text) TO pinmarket_runtime")
        before = _snap(self.db)
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install_v3)
        self.assertIn("register_public_key", str(err))
        self.assertEqual(_snap(self.db), before)
        self.assertEqual(self.q("SELECT count(*) FROM pg_class WHERE relnamespace = 'catalog_security'::regnamespace AND relname = 'command_ledger'"), "0")

    def test_v2_body_drift_is_not_repaired_by_the_upgrade(self):
        self.install_v2()
        self.roles_phase()
        self.sql("ALTER TABLE catalog_security.public_keys DISABLE TRIGGER public_keys_guard")
        before = _snap(self.db)
        self.expect(installer.EXIT_DRIFT, "public_keys_guard", self.install_v3)
        self.assertEqual(_snap(self.db), before)

    def test_state_checksum_not_equal_to_the_pinned_v2_is_refused(self):
        self.install_v2()
        self.roles_phase()
        self.sql("SET session_replication_role = replica; ALTER TABLE catalog_security.installer_state DISABLE TRIGGER USER; "
                 "UPDATE catalog_security.installer_state SET manifest_sha256 = repeat('0', 64); ALTER TABLE catalog_security.installer_state ENABLE TRIGGER USER")
        before = _snap(self.db)
        self.expect(installer.EXIT_PRECONDITION, "upgrades only the pinned version", self.install_v3)
        self.assertEqual(_snap(self.db), before)

    def test_no_jump_from_v1_and_tampered_previous_manifest_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(self.V3.parent / "sql", Path(tmp) / "sql")
            shutil.copy(self.V3, Path(tmp) / "manifest.json")
            prev = json.loads((self.V3.parent / "manifest_v2.json").read_text())
            prev["description"] = "tampered"
            (Path(tmp) / "manifest_v2.json").write_text(json.dumps(prev))
            self.expect(installer.EXIT_PRECONDITION, "does not match the checksum pinned", installer.install, "objects", dsn=self.dsn, psql=h.PSQL, manifest_path=Path(tmp) / "manifest.json")
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(self.V3.parent / "sql", Path(tmp) / "sql")
            shutil.copy(self.V3, Path(tmp) / "manifest.json")
            self.expect(installer.EXIT_PRECONDITION, "cannot read the previous-version manifest", installer.install, "objects", dsn=self.dsn, psql=h.PSQL, manifest_path=Path(tmp) / "manifest.json")
        # a v1 estate has no upgrade path to v3 (v1 -> v2 is done by the v2 package, which is frozen as a fixture)
        h.sh("DROP ROLE IF EXISTS pinmarket_command_ledger", check=False)
        h.sh("DROP ROLE IF EXISTS pinmarket_key_registry", check=False)
        installer.install("objects", dsn=self.dsn, psql=h.PSQL, manifest_path=V2.parent.parent / "installer_v1" / "manifest.json")
        self.roles_phase()
        self.expect(installer.EXIT_PRECONDITION, "no upgrade path", self.install_v3)


if __name__ == "__main__":
    unittest.main()
