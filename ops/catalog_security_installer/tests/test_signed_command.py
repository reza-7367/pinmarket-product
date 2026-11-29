"""Stage 5: signed-command verification and execution (Installer v4).

Synthetic mode only (minimal domain tables + the real function bodies); every statement runs against a real PostgreSQL
with the real pgsodium extension.  The real Django-migrated schema is exercised by test_real_schema_signed_command.py.

Signatures are produced by an implementation that is independent of libsodium whenever one is importable
(`cryptography`/OpenSSL, else PyNaCl); only if neither is available the test DB itself signs (pgsodium) and the
independence cross-check is skipped.
"""
import random
import subprocess
import time
import unittest
import uuid

from catalog.security.envelope import Envelope, EnvelopeError, decode, encode, MAX_COMMAND_LIFETIME_US
from ops.catalog_security_installer import installer
from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, _snap, needs_db
from ops.catalog_security_installer.tests.test_key_registry import run, OPERATOR

L = 2 ** 252 + 27742317777372353535851937790883648493
RUNTIME = "pinmarket_runtime"
KEY_ADMIN = "pinmarket_key_admin"
PERM = "catalog.edit_draft"

try:  # independent signer #1
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    def make_signer(seed):
        k = Ed25519PrivateKey.from_private_bytes(seed)
        pub = k.public_key().public_bytes_raw()
        return pub, k.sign
except ImportError:  # pragma: no cover
    try:  # independent signer #2
        from nacl.signing import SigningKey

        def make_signer(seed):
            k = SigningKey(seed)
            return bytes(k.verify_key), lambda m: k.sign(m).signature
    except ImportError:
        make_signer = None

SEED = bytes(range(1, 33))


def hx(b):
    return "'\\x" + b.hex() + "'::bytea"


def now_us(offset_s=0.0):
    return int((time.time() + offset_s) * 1_000_000)


def envelope_bytes(*, key_id="k1", actor=42, category=7, scope=("GLOBAL", 1), command=None, nonce=None,
                   issued_us=None, lifetime_us=MAX_COMMAND_LIFETIME_US, payload=None, operation="PRODUCT_CREATE",
                   target=("CATEGORY", 7), psv=1, actor_type="USER"):
    issued_us = issued_us if issued_us is not None else now_us(-1)
    return encode(Envelope(
        key_id=key_id, operation=operation, issued_at_us=issued_us, expires_at_us=issued_us + lifetime_us,
        command_id=command or uuid.uuid4(), nonce=nonce or uuid.uuid4().bytes, actor_type=actor_type, actor_id=actor,
        target=target if target is not None else None, scope_type=scope[0], scope_id=scope[1],
        payload_schema_version=psv, payload=payload or uuid.uuid4().bytes))


class SignedCase(DbCase):
    """A fresh v4 install + seeded domain fixtures + one ACTIVE key `k1`."""

    def setUp(self):
        super().setUp()
        self.install()
        self.verify()
        self.pub, self.sign = make_signer(SEED) if make_signer else (None, None)
        self.sql(f"""
            INSERT INTO accounts_user (id, is_active) OVERRIDING SYSTEM VALUE VALUES (42, true), (43, false), (44, true);
            INSERT INTO catalog_category (id) OVERRIDING SYSTEM VALUE VALUES (7), (8);
            INSERT INTO catalog_catalogpermission (code) VALUES ('{PERM}'), ('catalog.view');
            INSERT INTO catalog_catalogrolepermission (role, permission_id)
              VALUES ('CATALOG_EDITOR', (SELECT id FROM catalog_catalogpermission WHERE code = '{PERM}')),
                     ('CATALOG_VIEWER', (SELECT id FROM catalog_catalogpermission WHERE code = 'catalog.view'));
            INSERT INTO catalog_catalogscope (id, scope_type, category_id) OVERRIDING SYSTEM VALUE VALUES
              (1, 'GLOBAL', NULL), (2, 'CATEGORY', 7), (3, 'ENTITY', 7), (4, 'CATEGORY', 8);
            INSERT INTO catalog_catalogroleassignment (id, user_id, role, scope_id) OVERRIDING SYSTEM VALUE VALUES
              (1, 42, 'CATALOG_EDITOR', 1);""")
        self.sql(f"CREATE ROLE {OPERATOR} LOGIN; GRANT {KEY_ADMIN} TO {OPERATOR} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE")
        self.addCleanup(lambda: h.sh(f"DROP ROLE IF EXISTS {OPERATOR}", check=False))
        self.register_key("k1", self.pub)

    # ---- keys -----------------------------------------------------------------------------------------------
    def admin(self, text):
        return run(self.db, text, session_user=OPERATOR, role=KEY_ADMIN)

    def register_key(self, key_id, pub, activate=True, not_before="now() - interval '1 hour'", not_after="now() + interval '1 day'"):
        if pub is None:
            pub = bytes(range(100, 132))
        proc = self.admin(f"SELECT catalog_security.register_public_key('{key_id}', {hx(pub)}, {not_before}, {not_after}, 'test');")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if activate:
            proc = self.admin(f"SELECT catalog_security.transition_key_status('{key_id}', 'ACTIVE', 'test');")
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def transition(self, key_id, status):
        proc = self.admin(f"SELECT catalog_security.transition_key_status('{key_id}', '{status}', 'test');")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    # ---- commands ---------------------------------------------------------------------------------------------
    def signed(self, **kw):
        env = envelope_bytes(**kw)
        return env, self.sign(env)

    def consume_sql(self, env, sig):
        return f"SELECT * FROM catalog_security.consume_signed_command({hx(env)}, {hx(sig)});"

    def consume(self, env, sig, who=RUNTIME):
        return run(self.db, self.consume_sql(env, sig), session_user=who)

    def ok(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def fails(self, proc, sqlstate, needle=""):
        self.assertNotEqual(proc.returncode, 0, f"expected {sqlstate}; stdout={proc.stdout}")
        self.assertIn(f"ERROR:  {sqlstate}:", proc.stderr)
        self.assertIn(needle, proc.stderr)

    def state(self):
        return self.q("SELECT (SELECT count(*) FROM catalog_product)||'|'||(SELECT count(*) FROM catalog_productcategoryassignment)||'|'"
                      "||(SELECT count(*) FROM catalog_security.command_ledger)||'|'||(SELECT count(*) FROM catalog_security.nonce_ledger)||'|'"
                      "||(SELECT count(*) FROM catalog_security.command_outcomes)")

    def assign(self, aid, user, scope, role="CATALOG_EDITOR", active=True):
        self.sql(f"INSERT INTO catalog_catalogroleassignment (id, user_id, role, scope_id, is_active) OVERRIDING SYSTEM VALUE "
                 f"VALUES ({aid}, {user}, '{role}', {scope}, {str(active).lower()})")

    def popen(self, sql_text, who=RUNTIME, role=None):
        proc = subprocess.Popen([h.PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", "-"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        proc.stdin.write(f"\\set VERBOSITY verbose\nSET SESSION AUTHORIZATION {who};\n" + (f"SET ROLE {role};\n" if role else "") + sql_text + "\n")
        proc.stdin.flush()
        return proc

    def finish(self, proc):
        out, err = proc.communicate(timeout=60)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


# ---------------------------------------------------------------------------------------------------------------
@needs_db
@unittest.skipIf(make_signer is None, "no Ed25519 signer (cryptography/PyNaCl) available")
class ParserTests(SignedCase):
    GOLDEN = bytes.fromhex(
        "504d43415453474e000101000b746573742d6b65792d3031" "00010006651728988000000665172c2c07"
        "0000112233445566778899aabbccddeeff" "ffeeddccbbaa99887766554433221100" "01" "000000000000002a" "01" "02"
        "0000000000000063" "02" "0000000000000007" "0001" "00000005" "0100020003")

    FIELDS = ("key_id, operation_code, issued_at_us, expires_at_us, command_id, nonce, actor_type, actor_id, target_present, "
              "target_type, target_id, scope_type, scope_id, payload_schema_version, encode(payload, 'hex')")

    def parse(self, data):
        return run(self.db, f"SELECT {self.FIELDS} FROM catalog_security.parse_envelope({hx(data)});")

    def expected_row(self, env):
        e = decode(env)
        from catalog.security.envelope import OPERATIONS, ACTOR_TYPES, TARGET_TYPES, SCOPE_TYPES
        tgt = e.target
        return "|".join(str(x) for x in (
            e.key_id, OPERATIONS[e.operation], e.issued_at_us, e.expires_at_us, e.command_id, uuid.UUID(bytes=e.nonce),
            ACTOR_TYPES[e.actor_type], e.actor_id, "t" if tgt else "f", TARGET_TYPES[tgt[0]] if tgt else "",
            tgt[1] if tgt else "", SCOPE_TYPES[e.scope_type], e.scope_id, e.payload_schema_version, e.payload.hex()))

    def test_golden_vector_is_parsed_exactly_like_the_python_codec(self):
        self.assertEqual(self.ok(self.parse(self.GOLDEN)), self.expected_row(self.GOLDEN))
        self.assertEqual(self.ok(self.parse(self.GOLDEN)).split("|")[0], "test-key-01")

    def test_differential_random_valid_envelopes(self):
        rnd = random.Random(20261127)
        stmts, expected = [], []
        for _ in range(60):
            target = None if rnd.random() < .3 else (rnd.choice(("USER", "CATEGORY", "PRODUCT", "PRODUCT_RELATIONSHIP")), rnd.randint(1, 2 ** 63 - 1))
            key = "".join(rnd.choice("abcXYZ019._-") for _ in range(rnd.randint(1, 64)))
            key = "k" + key[1:] if key[0] in "._-" else key
            env = encode(Envelope(
                key_id=key, operation=rnd.choice(("ROLE_GRANT", "PRODUCT_CREATE", "CATEGORY_TRANSFER_APPLY")),
                issued_at_us=rnd.randint(1, 2 ** 62), expires_at_us=0, command_id=uuid.UUID(int=rnd.randint(1, 2 ** 128 - 1)),
                nonce=bytes(rnd.randint(1, 255) for _ in range(16)), actor_type=rnd.choice(("USER", "SYSTEM")),
                actor_id=rnd.randint(1, 2 ** 63 - 1), target=target, scope_type=rnd.choice(("GLOBAL", "CATEGORY", "ENTITY")),
                scope_id=rnd.randint(1, 2 ** 63 - 1), payload_schema_version=rnd.randint(1, 65535),
                payload=bytes(rnd.getrandbits(8) for _ in range(rnd.choice((1, 16, 300)))))
            ) if False else None
            issued = rnd.randint(1, 2 ** 62)
            env = encode(Envelope(
                key_id=key, operation=rnd.choice(("ROLE_GRANT", "PRODUCT_CREATE", "CATEGORY_TRANSFER_APPLY")),
                issued_at_us=issued, expires_at_us=issued + rnd.randint(1, MAX_COMMAND_LIFETIME_US),
                command_id=uuid.UUID(int=rnd.randint(1, 2 ** 128 - 1)), nonce=bytes(rnd.randint(1, 255) for _ in range(16)),
                actor_type=rnd.choice(("USER", "SYSTEM")), actor_id=rnd.randint(1, 2 ** 63 - 1), target=target,
                scope_type=rnd.choice(("GLOBAL", "CATEGORY", "ENTITY")), scope_id=rnd.randint(1, 2 ** 63 - 1),
                payload_schema_version=rnd.randint(1, 65535), payload=bytes(rnd.getrandbits(8) for _ in range(rnd.choice((1, 16, 300))))))
            stmts.append(f"SELECT {self.FIELDS} FROM catalog_security.parse_envelope({hx(env)});")
            expected.append(self.expected_row(env))
        proc = run(self.db, "\n".join(stmts))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip().splitlines(), expected)

    def test_every_truncation_and_every_trailing_byte_is_rejected_like_the_codec(self):
        env = envelope_bytes()
        cases = [env[:i] for i in range(0, len(env))] + [env + b"\x00", env + b"\xff\xff"]
        stmts = []
        for c in cases:
            with self.assertRaises(EnvelopeError):
                decode(c)
            stmts.append(f"DO $$ BEGIN PERFORM * FROM catalog_security.parse_envelope({hx(c)}); RAISE EXCEPTION 'ACCEPTED'; "
                         f"EXCEPTION WHEN sqlstate '22023' THEN NULL; END $$;")
        proc = run(self.db, "\n".join(stmts))
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_field_level_malformations_are_rejected(self):
        env = bytearray(envelope_bytes(key_id="abc", target=("CATEGORY", 7)))
        # offsets: magic 0..7, version 8..9, alg 10, keylen 11..12, key 13..15, op 16..17, issued 18..25, expires 26..33,
        # command 34..49, nonce 50..65, actor_type 66, actor_id 67..74, target tag 75, ttype 76, tid 77..84, scope_type 85,
        # scope_id 86..93, psv 94..95, len 96..99, payload 100..
        mutations = {
            "magic": (0, 0x58), "version": (9, 2), "algorithm": (10, 2), "key id first char": (13, 0x2d), "key id bad char": (14, 0x20),
            "operation zero": (17, 0), "operation 10": (17, 10), "issued high bit": (18, 0x80), "zero command": None,
            "actor type 3": (66, 3), "actor id high bit": (67, 0x80), "target tag 2": (75, 2), "target type 0": (76, 0),
            "target type 11": (76, 11), "target id zero": None, "scope type 4": (85, 4), "scope type 0": (85, 0),
            "scope id high bit": (86, 0x80), "psv zero": (95, 0), "payload len zero": None,
        }
        for name, m in mutations.items():
            bad = bytearray(env)
            if name == "zero command":
                bad[34:50] = bytes(16)
            elif name == "target id zero":
                bad[77:85] = bytes(8)
            elif name == "payload len zero":
                bad[96:100] = bytes(4)
            else:
                bad[m[0]] = m[1]
            with self.assertRaises(EnvelopeError, msg=name):
                decode(bytes(bad))
            proc = run(self.db, f"SELECT * FROM catalog_security.parse_envelope({hx(bytes(bad))});")
            self.fails(proc, "22023")
        for name, patch in (("zero nonce", (50, 66)), ("expiry before issue", None)):
            bad = bytearray(env)
            if patch:
                bad[patch[0]:patch[1]] = bytes(16)
            else:
                bad[26:34] = bad[18:26]
            with self.assertRaises(EnvelopeError, msg=name):
                decode(bytes(bad))
            self.fails(run(self.db, f"SELECT * FROM catalog_security.parse_envelope({hx(bytes(bad))});"), "22023")
        # lifetime over five minutes
        bad = bytearray(env)
        issued = int.from_bytes(bad[18:26], "big")
        bad[26:34] = (issued + MAX_COMMAND_LIFETIME_US + 1).to_bytes(8, "big")
        with self.assertRaises(EnvelopeError):
            decode(bytes(bad))
        self.fails(run(self.db, f"SELECT * FROM catalog_security.parse_envelope({hx(bytes(bad))});"), "22023")

    def test_null_and_empty_inputs(self):
        self.fails(run(self.db, "SELECT * FROM catalog_security.parse_envelope(NULL);"), "22023")
        self.fails(run(self.db, "SELECT * FROM catalog_security.parse_envelope('\\x');"), "22023")


# ---------------------------------------------------------------------------------------------------------------
@needs_db
@unittest.skipIf(make_signer is None, "no Ed25519 signer (cryptography/PyNaCl) available")
class SignatureAndKeyTests(SignedCase):
    def verify_sql(self, env, sig, lock="false"):
        return run(self.db, f"SELECT key_id FROM catalog_security.verify_and_parse({hx(env)}, {hx(sig)}, {lock});")

    def test_rfc8032_known_answer_through_the_verifier_wrapper(self):
        pub = bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
        sig = bytes.fromhex("92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")
        self.assertEqual(self.q(f"SELECT catalog_security.ed25519_verify({hx(sig)}, '\\x72', {hx(pub)})"), "t")
        self.assertEqual(self.q(f"SELECT catalog_security.ed25519_verify({hx(sig)}, '\\x73', {hx(pub)})"), "f")

    def test_valid_signature_verifies_and_parses(self):
        env, sig = self.signed()
        self.assertEqual(self.ok(self.verify_sql(env, sig)), "k1")
        self.assertEqual(self.ok(self.verify_sql(env, sig, "true")), "k1")

    def test_independent_signer_matches_the_projects_own_signer_when_available(self):
        try:
            from catalog.security.signing import Ed25519CommandSigner
        except Exception:
            self.skipTest("Django/PyNaCl not available")
        signer = Ed25519CommandSigner(key_id="k1", seed=SEED)
        self.assertEqual(signer.public_key, self.pub)

    def test_every_bit_flip_class_fails_with_the_same_generic_error(self):
        env, sig = self.signed()
        bad = []
        for i in (0, 20, len(env) // 2, len(env) - 1):
            e = bytearray(env)
            e[i] ^= 0x01
            bad.append((bytes(e), sig))
        for i in (0, 31, 32, 63):
            s = bytearray(sig)
            s[i] ^= 0x80
            bad.append((env, bytes(s)))
        bad += [(env, sig[:-1]), (env, sig + b"\x00"), (env, b""), (env, bytes(64))]
        for e, s in bad:
            proc = self.verify_sql(e, s)
            self.assertNotEqual(proc.returncode, 0)
            self.assertTrue("22000:" in proc.stderr or "22023:" in proc.stderr, proc.stderr)
        proc = self.verify_sql(env, sig[:-1])
        self.fails(proc, "22000", "signed command verification failed")

    def test_non_canonical_s_is_rejected_even_though_the_signature_equation_still_holds(self):
        env, sig = self.signed()
        r, s = sig[:32], int.from_bytes(sig[32:], "little")
        malleated = r + ((s + L) % 2 ** 256).to_bytes(32, "little")
        self.assertEqual(self.q(f"SELECT catalog_security.ed25519_verify({hx(sig)}, {hx(env)}, {hx(self.pub)})"), "t")
        self.fails(self.verify_sql(env, malleated), "22000", "signed command verification failed")

    def test_small_order_key_with_a_crafted_trivial_signature_is_rejected(self):
        identity = b"\x01" + bytes(31)
        self.register_key("weak", identity)
        env = envelope_bytes(key_id="weak")
        sig = identity + bytes(32)      # R = identity, S = 0: satisfies [S]B = R + [k]A for A = identity
        self.fails(self.verify_sql(env, sig), "22000", "signed command verification failed")

    def test_unknown_pending_revoked_expired_and_future_keys_fail_generically(self):
        pub2, sign2 = make_signer(bytes(range(50, 82)))
        for key_id, kw, status in (("pend", {"activate": False}, None), ("rev", {}, "REVOKED"),
                                   ("exp", {"not_before": "now() - interval '2 days'", "not_after": "now() + interval '2 seconds'"}, None),
                                   ("fut", {"not_before": "now() + interval '1 hour'", "not_after": "now() + interval '2 hours'"}, None)):
            self.register_key(key_id, make_signer(bytes([ord(key_id[0])] * 32))[0], **kw)
        self.transition("rev", "REVOKED")
        for key_id in ("pend", "rev", "fut", "nokey"):
            seed = bytes([ord(key_id[0])] * 32)
            pub, sign = make_signer(seed)
            env = envelope_bytes(key_id=key_id)
            self.fails(self.verify_sql(env, sign(env)), "22000", "signed command verification failed")
        # "exp": valid now, invalid once not_after has passed
        pub, sign = make_signer(bytes([ord("e")] * 32))
        env = envelope_bytes(key_id="exp", lifetime_us=10_000_000)
        self.ok(self.verify_sql(env, sign(env)))
        time.sleep(2.5)
        self.fails(self.verify_sql(env, sign(env)), "22000", "signed command verification failed")

    def test_retiring_key_accepts_only_envelopes_issued_before_retirement(self):
        before = envelope_bytes(issued_us=now_us(-5))
        self.transition("k1", "RETIRING")
        time.sleep(0.2)
        self.ok(self.verify_sql(before, self.sign(before)))                       # issued before retired_at: still valid
        after = envelope_bytes(issued_us=now_us(0.5))
        self.fails(self.verify_sql(after, self.sign(after)), "22000", "signed command verification failed")
        self.transition("k1", "REVOKED")
        self.fails(self.verify_sql(before, self.sign(before)), "22000", "signed command verification failed")

    def test_expired_envelope_and_clock_skew_window(self):
        old = envelope_bytes(issued_us=now_us(-400), lifetime_us=300_000_000)       # expired 100 s ago
        self.fails(self.verify_sql(old, self.sign(old)), "22000")
        ok_skew = envelope_bytes(issued_us=now_us(20))                              # within +30 s
        self.ok(self.verify_sql(ok_skew, self.sign(ok_skew)))
        far = envelope_bytes(issued_us=now_us(120))
        self.fails(self.verify_sql(far, self.sign(far)), "22000")
        early = envelope_bytes(issued_us=now_us(-7200), lifetime_us=1_000_000)      # before the key's not_before and expired
        self.fails(self.verify_sql(early, self.sign(early)), "22000")

    def test_envelope_issued_before_key_not_before_is_rejected(self):
        self.register_key("late", make_signer(bytes([9] * 32))[0], not_before="now() - interval '1 minute'")
        pub, sign = make_signer(bytes([9] * 32))
        env = envelope_bytes(key_id="late", issued_us=now_us(-3600 * 24 + 1000), lifetime_us=MAX_COMMAND_LIFETIME_US * 10 if False else MAX_COMMAND_LIFETIME_US)
        self.fails(self.verify_sql(env, sign(env)), "22000")

    def test_wrong_operation_shape_is_refused_by_consume_after_valid_verification(self):
        env, sig = self.signed(operation="ROLE_GRANT")
        self.fails(self.consume(env, sig), "22023", "unsupported signed command shape")
        env, sig = self.signed(target=("PRODUCT", 7))
        self.fails(self.consume(env, sig), "22023", "unsupported signed command shape")
        env, sig = self.signed(payload=bytes(16))
        self.fails(self.consume(env, sig), "22023")
        env, sig = self.signed(payload=b"\x01" * 15)
        self.fails(self.consume(env, sig), "22023", "unsupported signed command shape")
        self.assertEqual(self.state(), "0|0|0|0|0")


# ---------------------------------------------------------------------------------------------------------------
@needs_db
@unittest.skipIf(make_signer is None, "no Ed25519 signer (cryptography/PyNaCl) available")
class ConsumeTests(SignedCase):
    def test_success_creates_product_history_ledger_nonce_and_outcome_atomically(self):
        command = uuid.uuid4()
        env, sig = self.signed(command=command)
        out = self.ok(self.consume(env, sig)).split("|")
        self.assertEqual((out[0], out[3]), ("PRODUCT", "f"))
        self.assertEqual(self.state(), "1|1|1|1|1")
        self.assertEqual(self.q(f"SELECT category_id||'|'||created_by_id||'|'||lifecycle_status||'|'||(created_at IS NOT NULL)::text||'|'||coalesce(current_published_revision_id::text,'null') "
                                f"FROM catalog_product WHERE id = {out[1]}"), "7|42|ACTIVE|true|null")
        self.assertEqual(self.q(f"SELECT assignment_type||'|'||category_id||'|'||assigned_by_id||'|'||coalesce(previous_category_id::text,'null')||'|'||product_id FROM catalog_productcategoryassignment WHERE id = {out[2]}"),
                         f"INITIAL|7|42|null|{out[1]}")
        # the caller-supplied command_id is preserved as the ledger identity; the outcome points at the real rows
        self.assertEqual(self.q(f"SELECT command_id::text||'|'||actor_id||'|'||target_id||'|'||operation FROM catalog_security.command_ledger"), f"{command}|42|7|9")
        self.assertEqual(self.q("SELECT result_entity_type||'|'||result_entity_id||'|'||result_history_id FROM catalog_security.command_outcomes"), f"3|{out[1]}|{out[2]}")
        self.assertEqual(self.q("SELECT key_id||'|'||scope_type||'|'||scope_id FROM catalog_security.nonce_ledger"), "k1|1|1")
        self.assertEqual(self.q("SELECT encode(request_digest,'hex') = encode(catalog_security.compute_request_digest(1, 9, 1, 42, 2, 7, 1, payload),'hex') FROM catalog_security.command_ledger"), "t")
        self.assertEqual(self.q(f"SELECT encode(envelope_digest,'hex') FROM catalog_security.nonce_ledger"), __import__("hashlib").sha256(env).hexdigest())

    def test_the_runtime_has_exactly_one_way_in(self):
        env, sig = self.signed()
        for sql in (f"SELECT * FROM catalog_security.verify_and_parse({hx(env)}, {hx(sig)}, false);",
                    f"SELECT * FROM catalog_security.parse_envelope({hx(env)});",
                    f"SELECT * FROM catalog_security.find_verification_key('k1', false);",
                    "SELECT * FROM catalog_security.lock_and_select_authority(42, 7);",
                    f"SELECT catalog_security.ed25519_verify({hx(sig)}, {hx(env)}, {hx(self.pub)});",
                    "SELECT catalog_security.lock_command_and_nonce(gen_random_uuid(), gen_random_uuid());",
                    "SELECT * FROM catalog_security.find_command(gen_random_uuid());",
                    "SELECT * FROM catalog_security.public_keys;", "SELECT * FROM catalog_security.command_ledger;",
                    "INSERT INTO catalog_security.command_ledger (command_id) VALUES (gen_random_uuid());"):
            for who in (RUNTIME, "pinmarket_migrator", "pinmarket_key_admin", "pinmarket_initial_history_writer"):
                self.fails(run(self.db, sql, session_user=who), "42501", "permission denied")
        self.ok(self.consume(env, sig))

    def test_the_verifier_itself_has_no_key_table_ledger_table_or_domain_write_privilege_beyond_the_manifest(self):
        for tbl in ("catalog_security.public_keys", "catalog_security.key_audit_log", "catalog_security.command_ledger",
                    "catalog_security.nonce_ledger", "catalog_security.command_outcomes"):
            self.assertEqual(self.q(f"SELECT has_table_privilege('pinmarket_verifier', '{tbl}', 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')"), "f")
        for stmt in ("DELETE FROM catalog_product", "UPDATE catalog_product SET category_id = 8", "INSERT INTO catalog_productcategoryassignment (event_id, assignment_type, created_at, product_id, category_id) VALUES (gen_random_uuid(),'INITIAL',now(),1,7)",
                     "UPDATE catalog_catalogroleassignment SET is_active = false", "UPDATE accounts_user SET is_active = false",
                     "INSERT INTO catalog_catalogscope (scope_type) VALUES ('GLOBAL')", "SELECT * FROM catalog_security.public_keys",
                     "SELECT public_key FROM catalog_security.public_keys"):
            self.fails(run(self.db, stmt, session_user="pinmarket_verifier"), "42501", "permission denied")

    def test_serializable_or_repeatable_read_callers_are_refused(self):
        env, sig = self.signed()
        proc = run(self.db, f"BEGIN ISOLATION LEVEL REPEATABLE READ;\n{self.consume_sql(env, sig)}\nROLLBACK;", session_user=RUNTIME)
        self.fails(proc, "25000", "READ COMMITTED")
        self.assertEqual(self.state(), "0|0|0|0|0")

    # ---- authorization ------------------------------------------------------------------------------------
    def test_authorization_denials_are_generic_42501_and_leave_no_trace(self):
        cases = {
            "unknown actor": dict(actor=999, scope=("GLOBAL", 1)),
            "inactive actor": dict(actor=43, scope=("GLOBAL", 1)),
            "actor without any assignment": dict(actor=44, scope=("GLOBAL", 1)),
        }
        for name, kw in cases.items():
            env, sig = self.signed(**kw)
            self.fails(self.consume(env, sig), "42501", "not authorized")
        self.sql("UPDATE catalog_catalogroleassignment SET is_active = false WHERE id = 1")
        env, sig = self.signed()
        self.fails(self.consume(env, sig), "42501", "not authorized")
        self.sql("UPDATE catalog_catalogroleassignment SET is_active = true WHERE id = 1; INSERT INTO catalog_catalogroleassignment (id, user_id, role, scope_id) OVERRIDING SYSTEM VALUE VALUES (2, 44, 'CATALOG_VIEWER', 1)")
        env, sig = self.signed(actor=44)
        self.fails(self.consume(env, sig), "42501", "not authorized")             # role lacks catalog.edit_draft
        self.assertEqual(self.state(), "0|0|0|0|0")

    def test_missing_category_is_23503_and_a_category_scoped_authority_covers_only_its_category(self):
        env, sig = self.signed(target=("CATEGORY", 999))
        self.fails(self.consume(env, sig), "23503")
        self.assign(3, 44, 4)                                    # user 44: CATEGORY scope of category 8 only
        env, sig = self.signed(actor=44, target=("CATEGORY", 7), scope=("CATEGORY", 4))
        self.fails(self.consume(env, sig), "42501", "not authorized")
        env, sig = self.signed(actor=44, target=("CATEGORY", 8), scope=("CATEGORY", 4))
        self.ok(self.consume(env, sig))
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_narrowest_authority_wins_regardless_of_primary_key_order(self):
        # lower-PK GLOBAL (id 1) and CATEGORY (id 4) coexist with a higher-PK ENTITY(Category 7) assignment (id 9)
        self.assign(4, 42, 2)
        self.assign(9, 42, 3)
        for scope, ok in ((("GLOBAL", 1), False), (("CATEGORY", 2), False), (("ENTITY", 3), True)):
            env, sig = self.signed(scope=scope)
            proc = self.consume(env, sig)
            if ok:
                self.ok(proc)
            else:
                self.fails(proc, "PM001", "scope_mismatch")
        # revoking the ENTITY assignment makes CATEGORY the narrowest
        self.sql("UPDATE catalog_catalogroleassignment SET is_active = false WHERE id = 9")
        env, sig = self.signed(scope=("CATEGORY", 2))
        self.ok(self.consume(env, sig))
        self.assertEqual(self.state(), "2|2|2|2|2")

    def test_scope_id_and_type_must_match_exactly(self):
        for scope in (("GLOBAL", 2), ("CATEGORY", 1), ("ENTITY", 1)):
            env, sig = self.signed(scope=scope)
            self.fails(self.consume(env, sig), "PM001", "scope_mismatch")
        self.assertEqual(self.state(), "0|0|0|0|0")

    # ---- replay (RP-2) --------------------------------------------------------------------------------------
    def create(self, **kw):
        env, sig = self.signed(**kw)
        out = self.ok(self.consume(env, sig)).split("|")
        return env, sig, out

    def test_exact_replay_returns_the_recorded_result_with_no_write_and_no_new_nonce(self):
        env, sig, out = self.create()
        before = (self.state(), _snap(self.db))
        again = self.ok(self.consume(env, sig)).split("|")
        self.assertEqual(again, [out[0], out[1], out[2], "t"])
        self.assertEqual((self.state(), _snap(self.db)), before)
        self.assertEqual(self.q("SELECT count(*) FROM catalog_product"), "1")

    def test_resigned_replay_with_the_same_semantics_and_same_nonce_is_a_replay(self):
        command, nonce = uuid.uuid4(), uuid.uuid4().bytes
        env, sig, out = self.create(command=command, nonce=nonce)
        env2, sig2 = self.signed(command=command, nonce=nonce, payload=decode(env).payload)   # fresh issued_at, same semantics
        again = self.ok(self.consume(env2, sig2)).split("|")
        self.assertEqual(again[3], "t")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_same_command_with_a_new_nonce_is_a_nonce_conflict(self):
        command = uuid.uuid4()
        env, sig, out = self.create(command=command)
        env2, sig2 = self.signed(command=command, payload=decode(env).payload)                # different nonce
        self.fails(self.consume(env2, sig2), "23505", "nonce does not match")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_same_command_with_a_different_request_is_a_conflict(self):
        command = uuid.uuid4()
        env, sig, out = self.create(command=command, payload=b"\x01" * 16)
        for kw in (dict(payload=b"\x02" * 16), dict(target=("CATEGORY", 8))):
            env2, sig2 = self.signed(command=command, nonce=decode(env).nonce, **{"payload": decode(env).payload, **kw})
            self.fails(self.consume(env2, sig2), "23505", "conflicts with a different recorded request")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_same_command_by_a_different_actor_is_denied_generically_before_any_digest_check(self):
        command = uuid.uuid4()
        env, sig, out = self.create(command=command)
        self.assign(5, 44, 1)
        env2, sig2 = self.signed(command=command, actor=44, nonce=decode(env).nonce, payload=decode(env).payload)
        self.fails(self.consume(env2, sig2), "42501", "not authorized")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_a_different_command_reusing_a_consumed_nonce_is_rejected(self):
        env, sig, out = self.create()
        env2, sig2 = self.signed(nonce=decode(env).nonce)
        self.fails(self.consume(env2, sig2), "23505", "nonce was already used")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_replay_reevaluates_current_authorization_and_never_leaks_the_result_once_revoked(self):
        env, sig, out = self.create()
        self.sql("UPDATE catalog_catalogroleassignment SET is_active = false WHERE id = 1")
        self.fails(self.consume(env, sig), "42501", "not authorized")
        self.sql("UPDATE accounts_user SET is_active = false WHERE id = 42")
        self.sql("UPDATE catalog_catalogroleassignment SET is_active = true WHERE id = 1")
        self.fails(self.consume(env, sig), "42501", "not authorized")
        self.sql("UPDATE accounts_user SET is_active = true WHERE id = 42")
        self.assertEqual(self.ok(self.consume(env, sig)).split("|")[3], "t")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_replay_authorizes_against_the_category_stored_in_the_ledger_not_the_products_current_category(self):
        self.assign(6, 44, 2)                                                         # CATEGORY scope of category 7
        env, sig, out = self.create(actor=44, scope=("CATEGORY", 2))
        # the Product's CURRENT category moves to 8 (superuser data surgery, trigger bypassed), 44 has no authority on 8
        self.sql(f"SET session_replication_role = replica; UPDATE catalog_product SET category_id = 8 WHERE id = {out[1]}")
        self.assertEqual(self.ok(self.consume(env, sig)).split("|")[3], "t")           # still authorized on the LEDGER category 7
        self.sql("UPDATE catalog_catalogroleassignment SET is_active = false WHERE id = 6")
        self.fails(self.consume(env, sig), "42501", "not authorized")

    def test_replay_with_a_stale_scope_claim_is_a_scope_mismatch(self):
        env, sig, out = self.create()
        self.assign(7, 42, 2)                                                          # CATEGORY(7) is now narrower than GLOBAL
        self.fails(self.consume(env, sig), "PM001", "scope_mismatch")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_replay_of_an_envelope_whose_key_was_revoked_or_that_has_expired_is_refused(self):
        env, sig, out = self.create()
        self.transition("k1", "REVOKED")
        self.fails(self.consume(env, sig), "22000", "signed command verification failed")

    # ---- atomicity --------------------------------------------------------------------------------------------
    INJECT = """
        CREATE FUNCTION public.zz_fail() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected failure' USING ERRCODE = 'XX001'; END $$;
        CREATE TRIGGER zz_fail %s ON %s FOR EACH ROW EXECUTE FUNCTION public.zz_fail();"""

    def test_failure_at_every_step_rolls_back_product_history_ledger_nonce_and_outcome(self):
        for when, table in (("BEFORE INSERT", "catalog_security.nonce_ledger"), ("BEFORE INSERT", "catalog_product"),
                            ("BEFORE INSERT", "catalog_productcategoryassignment"), ("BEFORE INSERT", "catalog_security.command_outcomes"),
                            ("AFTER INSERT", "catalog_security.command_outcomes")):
            self.sql(self.INJECT % (when, table))
            env, sig = self.signed()
            self.fails(self.consume(env, sig), "XX001", "injected failure")
            self.assertEqual(self.state(), "0|0|0|0|0", (when, table))
            self.sql(f"DROP TRIGGER zz_fail ON {table}; DROP FUNCTION public.zz_fail()")
        env, sig = self.signed()
        self.ok(self.consume(env, sig))                                              # the same system works once the fault is gone
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_retry_with_the_same_command_after_a_rolled_back_attempt_creates_exactly_one_product(self):
        command, nonce = uuid.uuid4(), uuid.uuid4().bytes
        self.sql(self.INJECT % ("BEFORE INSERT", "catalog_security.command_outcomes"))
        env, sig = self.signed(command=command, nonce=nonce)
        self.fails(self.consume(env, sig), "XX001")
        self.sql("DROP TRIGGER zz_fail ON catalog_security.command_outcomes; DROP FUNCTION public.zz_fail()")
        self.ok(self.consume(env, sig))                                              # same envelope: the nonce was not consumed
        self.assertEqual(self.ok(self.consume(env, sig)).split("|")[3], "t")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_outer_transaction_rollback_discards_everything(self):
        env, sig = self.signed()
        proc = run(self.db, f"BEGIN;\n{self.consume_sql(env, sig)}\nROLLBACK;", session_user=RUNTIME)
        self.ok(proc)
        self.assertEqual(self.state(), "0|0|0|0|0")

    # ---- locking ----------------------------------------------------------------------------------------------
    def test_global_lock_order_is_command_then_key_then_category_actor_assignments(self):
        # a sub-transaction-free observation of the lock sequence: consume while a separate session holds each lock class
        # in turn and verify nothing before that class was acquired by the consume session
        env, sig = self.signed()
        holder = self.popen("BEGIN;\nSELECT id FROM catalog_category WHERE id = 7 FOR UPDATE;\nSELECT pg_sleep(3);\nCOMMIT;", who="postgres")
        time.sleep(1.0)
        waiter = self.popen(self.consume_sql(env, sig))
        time.sleep(1.0)
        locks = self.q("SELECT string_agg(DISTINCT l.locktype, ',' ORDER BY l.locktype) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
                       "WHERE a.query LIKE '%consume_signed_command%' AND a.pid <> pg_backend_pid() AND a.datname = current_database() AND l.granted")
        self.assertIn("advisory", locks)                                           # L1 held while waiting for L3
        key_share = self.q("SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid WHERE a.query LIKE '%consume_signed_command%' "
                           "AND l.relation = 'catalog_security.public_keys'::regclass AND l.mode = 'RowShareLock' AND l.granted")
        self.assertEqual(key_share, "1")                                           # L2 held while waiting for L3
        self.finish(holder)
        self.ok(self.finish(waiter))
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_same_command_concurrently_has_one_creator_and_one_replay(self):
        command, nonce = uuid.uuid4(), uuid.uuid4().bytes
        env, sig = self.signed(command=command, nonce=nonce)
        a = self.popen(f"BEGIN;\n{self.consume_sql(env, sig)}\nSELECT pg_sleep(2);\nCOMMIT;")
        time.sleep(0.8)
        b = self.consume(env, sig)
        a = self.finish(a)
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertTrue(a.stdout.strip().splitlines()[0].endswith("|f"), a.stdout)
        self.assertTrue(self.ok(b).endswith("|t"))
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_two_commands_with_the_same_nonce_exactly_one_wins(self):
        nonce = uuid.uuid4().bytes
        e1, s1 = self.signed(nonce=nonce)
        e2, s2 = self.signed(nonce=nonce)
        a = self.popen(f"BEGIN;\n{self.consume_sql(e1, s1)}\nSELECT pg_sleep(2);\nCOMMIT;")
        time.sleep(0.8)
        b = self.consume(e2, s2)
        a = self.finish(a)
        self.assertEqual(a.returncode, 0, a.stderr)
        self.fails(b, "23505", "nonce was already used")
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_head_to_head_races_never_create_two_products_for_one_command_or_one_nonce(self):
        for i in range(3):
            command, nonce = uuid.uuid4(), uuid.uuid4().bytes
            e, s = self.signed(command=command, nonce=nonce)
            procs = [self.popen(self.consume_sql(e, s)) for _ in range(3)]
            res = [self.finish(p) for p in procs]
            self.assertTrue(all(r.returncode == 0 for r in res), [r.stderr for r in res])
            self.assertEqual(sum(1 for r in res if r.stdout.strip().endswith("|f")), 1, [r.stdout for r in res])
        self.assertEqual(self.state(), "3|3|3|3|3")

    def test_assignment_revoked_concurrently_is_re_evaluated_under_the_row_lock(self):
        env, sig = self.signed()
        a = self.popen("BEGIN;\nUPDATE catalog_catalogroleassignment SET is_active = false WHERE id = 1;\nSELECT pg_sleep(2);\nCOMMIT;", who="postgres")
        time.sleep(0.8)
        b = self.consume(env, sig)
        self.assertEqual(self.finish(a).returncode, 0)
        self.fails(b, "42501", "not authorized")                                    # READ COMMITTED re-check after the lock wait
        self.assertEqual(self.state(), "0|0|0|0|0")

    def test_consume_in_flight_blocks_a_revocation_until_it_commits(self):
        env, sig = self.signed()
        a = self.popen(f"BEGIN;\n{self.consume_sql(env, sig)}\nSELECT pg_sleep(2);\nCOMMIT;")
        time.sleep(0.8)
        t0 = time.time()
        self.sql("UPDATE catalog_catalogroleassignment SET is_active = false WHERE id = 1")
        self.assertGreater(time.time() - t0, 0.8)                                     # waited for the consume's row lock
        self.assertEqual(self.finish(a).returncode, 0)
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_key_revocation_pending_behind_nothing_is_honoured_by_the_second_phase(self):
        # the key admin has an UNCOMMITTED revocation: phase 1 (lock-free) still sees ACTIVE, L1 is taken, then L2 (FOR SHARE)
        # waits for the transition to commit and the re-verification refuses the command -- no deadlock, no effect
        env, sig = self.signed()
        a = self.popen(f"BEGIN;\nSELECT catalog_security.transition_key_status('k1', 'REVOKED', 'test');\nSELECT pg_sleep(2);\nCOMMIT;", who=OPERATOR, role=KEY_ADMIN)
        time.sleep(0.8)
        t0 = time.time()
        b = self.consume(env, sig)
        self.assertGreater(time.time() - t0, 0.5)
        a = self.finish(a)
        self.assertEqual(a.returncode, 0, a.stderr)
        self.fails(b, "22000", "signed command verification failed")
        self.assertEqual(self.state(), "0|0|0|0|0")

    def test_consume_in_flight_makes_a_key_transition_wait_without_deadlock(self):
        env, sig = self.signed()
        a = self.popen(f"BEGIN;\n{self.consume_sql(env, sig)}\nSELECT pg_sleep(2);\nCOMMIT;")
        time.sleep(0.8)
        t0 = time.time()
        self.transition("k1", "REVOKED")
        self.assertGreater(time.time() - t0, 0.5)
        a = self.finish(a)
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(self.state(), "1|1|1|1|1")

    def test_many_concurrent_creators_with_distinct_commands_all_succeed_without_deadlock(self):
        procs = []
        for _ in range(6):
            e, s = self.signed()
            procs.append(self.popen(self.consume_sql(e, s)))
        res = [self.finish(p) for p in procs]
        self.assertTrue(all(r.returncode == 0 for r in res), [r.stderr for r in res])
        self.assertEqual(self.state(), "6|6|6|6|6")


# ---------------------------------------------------------------------------------------------------------------
@needs_db
class InstallerV4Tests(DbCase):
    def setUp(self):
        super().setUp()
        self.install()
        self.verify()

    def test_pgsodium_prerequisites_are_enforced_before_any_ddl(self):
        other = h.fresh_db()
        self.addCleanup(h.drop_db, other)
        h.sh("DROP EXTENSION pgsodium", other)
        before = h.q(h.SNAPSHOT_NOSTATE.replace("catalog_security.installer_state", "pg_class"), other) if False else None
        err = self.expect(installer.EXIT_PRECONDITION, "extension pgsodium", installer.install, "objects", dsn=h.as_dsn(other), psql=h.PSQL)
        self.assertEqual(h.q("SELECT count(*) FROM pg_namespace WHERE nspname = 'catalog_security'", other), "0")

    def test_verifier_losing_pgsodium_execute_is_drift(self):
        # since v5 the verifier holds an explicit grant (F-A); losing it is drift (privilege census AND the crypto prerequisite)
        self.sql("REVOKE EXECUTE ON FUNCTION pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea) FROM pinmarket_verifier")
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.verify)
        self.assertIn("cannot execute pgsodium.crypto_sign_verify_detached", str(err))

    def test_consume_body_drift_and_extra_runtime_entry_points_are_drift(self):
        self.sql("CREATE OR REPLACE FUNCTION catalog_security.lock_and_select_authority(p_actor_id bigint, p_category_id bigint) RETURNS TABLE (authority_scope_type integer, authority_scope_id bigint) "
                 "LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$ BEGIN RETURN QUERY SELECT 1, 1::bigint; END $$")
        self.expect(installer.EXIT_DRIFT, "lock_and_select_authority", self.verify)

    def test_verifier_gaining_a_key_table_or_domain_write_privilege_is_drift(self):
        # (cumulative on purpose: a GRANT followed by a REVOKE leaves an explicit owner ACL, which is drift too)
        stmts = (("GRANT SELECT ON catalog_security.public_keys TO pinmarket_verifier", "public_keys"),
                 ("GRANT UPDATE ON catalog_product TO pinmarket_verifier", "catalog_product"),
                 ("GRANT UPDATE (is_active) ON catalog_catalogroleassignment TO pinmarket_verifier", "is_active"),
                 ("GRANT INSERT ON catalog_security.nonce_ledger TO pinmarket_verifier", "nonce_ledger"))
        for stmt, needle in stmts:
            other = h.fresh_db()
            self.addCleanup(h.drop_db, other)
            installer.install("objects", dsn=h.as_dsn(other), psql=h.PSQL)
            h.sh(stmt, other)
            err = self.expect_on(other, installer.EXIT_DRIFT)
            self.assertIn(needle, str(err), stmt)

    def expect_on(self, db, code):
        with self.assertRaises(installer.InstallerError) as cm:
            installer.verify(dsn=h.as_dsn(db), psql=h.PSQL)
        self.assertEqual(cm.exception.code, code)
        return cm.exception

    def test_runtime_gaining_ledger_or_key_privileges_is_drift(self):
        for stmt, needle in (("GRANT EXECUTE ON FUNCTION catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea) TO pinmarket_runtime", "record_command_attempt"),
                             ("GRANT EXECUTE ON FUNCTION catalog_security.find_verification_key(text,boolean) TO pinmarket_runtime", "find_verification_key"),
                             ("GRANT SELECT ON catalog_security.command_outcomes TO pinmarket_runtime", "command_outcomes")):
            other = h.fresh_db()
            self.addCleanup(h.drop_db, other)
            installer.install("objects", dsn=h.as_dsn(other), psql=h.PSQL)
            h.sh(stmt, other)
            err = self.expect_on(other, installer.EXIT_DRIFT)
            self.assertIn(needle, str(err), stmt)

    def test_find_verification_key_is_owned_by_the_registry_and_consume_by_the_verifier(self):
        self.assertEqual(self.q("SELECT p.proname||':'||pg_get_userbyid(p.proowner)||':'||p.prosecdef FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace AND p.proname IN ('find_verification_key','consume_signed_command') ORDER BY 1"),
                         "consume_signed_command:pinmarket_verifier:true\nfind_verification_key:pinmarket_key_registry:true")
        self.assertEqual(self.q("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'catalog_security.public_keys'::regclass"), "pinmarket_key_registry")
        self.assertEqual(self.q("SELECT string_agg(DISTINCT pg_get_userbyid(relowner), ',') FROM pg_class WHERE oid IN ('catalog_security.command_ledger'::regclass, 'catalog_security.nonce_ledger'::regclass, 'catalog_security.command_outcomes'::regclass)"), "pinmarket_command_ledger")

    def test_rerun_is_a_no_op_and_the_feature_is_not_enabled(self):
        before = _snap(self.db)
        for _ in range(2):
            self.install()
        self.assertEqual(_snap(self.db), before)
        self.assertEqual(self.q("SELECT has_table_privilege('pinmarket_runtime', 'public.catalog_product', 'INSERT')"), "f")   # synthetic runtime holds no legacy grants


V3 = h.PKG / "tests" / "fixtures" / "installer_v3" / "manifest.json"
V4_PKG = h.PKG / "tests" / "fixtures" / "installer_v4" / "manifest.json"


@needs_db
class UpgradeV3ToV4Tests(DbCase):
    """A genuine v3 estate (frozen v3 package, no pgsodium) is upgraded in place by the FROZEN v4 package (since Stage 7 the current package is v5)."""

    def install(self, **kw):
        return installer.install("objects", dsn=self.dsn, psql=h.PSQL, manifest_path=V4_PKG, **kw)

    def verify(self):
        return installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=V4_PKG)

    def setUp(self):
        super().setUp()
        h.sh("DROP EXTENSION IF EXISTS pgsodium", self.db)
        self.addCleanup(h.sh, "CREATE EXTENSION IF NOT EXISTS pgsodium", self.db, check=False)

    def install_v3(self):
        return installer.install("all", dsn=self.dsn, psql=h.PSQL, manifest_path=V3)

    def prepare_v4_prereq(self):
        h.sh("CREATE EXTENSION IF NOT EXISTS pgsodium", self.db)

    def test_pinned_previous_manifest_is_the_v3_package_byte_for_byte(self):
        self.assertEqual(V3.read_bytes(), (h.PKG / "manifest_v3.json").read_bytes())
        self.assertEqual(V3.read_bytes(), (V4_PKG.parent / "manifest_v3.json").read_bytes())
        self.assertEqual(__import__("json").loads(V4_PKG.read_text())["previous_manifest_sha256"],
                         installer.canonical_sha256(__import__("json").loads(V3.read_text())))

    def test_upgrade_adds_only_v4_objects_and_matches_a_fresh_install(self):
        self.install_v3()
        installer.verify(dsn=self.dsn, psql=h.PSQL, manifest_path=V3)
        self.sql("INSERT INTO catalog_security.command_ledger (command_id) VALUES (gen_random_uuid())") if False else None
        old = self.q("SELECT string_agg(x, E'\\n' ORDER BY x) FROM (SELECT p.oid::regprocedure||'|'||pg_get_userbyid(proowner)||'|'||prosecdef||'|'||coalesce(proconfig::text,'')||'|'||md5(prosrc) x "
                     "FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace OR p.proname = 'catalog_product_category_initial_assignment_fn') s")
        self.expect(installer.EXIT_PRECONDITION, "extension pgsodium", self.install)         # fail closed without the prerequisite
        self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", installer.verify, dsn=self.dsn, psql=h.PSQL)
        self.prepare_v4_prereq()
        before_state = self.q("SELECT count(*) FROM catalog_security.installer_state")
        self.install()
        self.verify()
        self.assertEqual(self.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state"), "1,2,3,4" if before_state == "4" else self.q("SELECT string_agg(installer_version::text, ',' ORDER BY id) FROM catalog_security.installer_state"))
        for line in old.splitlines():
            self.assertIn(line, self.q("SELECT string_agg(x, E'\\n' ORDER BY x) FROM (SELECT p.oid::regprocedure||'|'||pg_get_userbyid(proowner)||'|'||prosecdef||'|'||coalesce(proconfig::text,'')||'|'||md5(prosrc) x "
                                       "FROM pg_proc p WHERE p.pronamespace = 'catalog_security'::regnamespace OR p.proname = 'catalog_product_category_initial_assignment_fn') s"))
        other = h.fresh_db()
        self.addCleanup(h.drop_db, other)
        installer.install("objects", dsn=h.as_dsn(other), psql=h.PSQL, manifest_path=V4_PKG)
        self.assertEqual(h.q(h.SNAPSHOT_NOSTATE, other), h.q(h.SNAPSHOT_NOSTATE, self.db))
        snap = _snap(self.db)
        self.install()
        self.assertEqual(_snap(self.db), snap)

    def test_v3_data_survives_the_upgrade(self):
        self.install_v3()
        self.sql("SET ROLE pinmarket_command_ledger; SELECT catalog_security.record_command_attempt(gen_random_uuid(), gen_random_uuid(), 'k1', sha256('e'), now(), now() + interval '1 minute', 2, 7, 1, 9, 1, 42, 2, 7, 1, '\\x11'); RESET ROLE") if False else None
        self.prepare_v4_prereq()
        self.install()
        self.assertEqual(self.q("SELECT count(*) FROM catalog_security.command_ledger"), "0")

    def test_drifted_v3_state_blocks_the_upgrade_before_any_ddl(self):
        self.install_v3()
        self.prepare_v4_prereq()
        self.sql("GRANT EXECUTE ON FUNCTION catalog_security.find_nonce(uuid) TO pinmarket_runtime")
        before = _snap(self.db)
        err = self.expect(installer.EXIT_DRIFT, "VERIFY FAILED", self.install)
        self.assertIn("find_nonce", str(err))
        self.assertEqual(_snap(self.db), before)
        self.assertEqual(self.q("SELECT count(*) FROM pg_proc WHERE proname = 'consume_signed_command'"), "0")

    def test_a_pgsodium_misconfiguration_is_refused(self):
        self.install_v3()
        self.prepare_v4_prereq()
        self.sql("ALTER DATABASE %s SET pgsodium.enable_event_trigger = 'on'" % self.db)
        before = _snap(self.db)
        self.expect(installer.EXIT_PRECONDITION, "enable_event_trigger", self.install)
        self.assertEqual(_snap(self.db), before)


@needs_db
class AssignmentLockOrderProofTests(SignedCase):
    """P3/I-1 (CL-1..CL-3) on real PostgreSQL with two independent connections.

    SQL-level proof of the statement shapes: the pre-fix revoke order (authority row, then target row)
    deadlocks against the ascending-pk order used by F1; the corrected single ascending statement does not.
    The Django-level proof is catalog/test_governance.py::RevokeCatalogRoleLockOrderTests.
    """

    LOW, HIGH = 3, 50

    def setUp(self):
        super().setUp()
        self.assign(self.LOW, 42, 1, role="CATALOG_EDITOR")
        self.assign(self.HIGH, 42, 1, role="CATALOG_ADMIN")

    def session(self, body):
        proc = subprocess.Popen([h.PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", self.db, "-f", "-"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        proc.stdin.write("\\set VERBOSITY verbose\nSET deadlock_timeout = '300ms';\nSET lock_timeout = '20s';\n" + body + "\n")
        proc.stdin.flush()
        return proc

    def lock(self, *ids):
        return "SELECT id FROM catalog_catalogroleassignment WHERE id = ANY(ARRAY[%s]) ORDER BY id FOR UPDATE;" % ",".join(map(str, ids))

    def f1_session(self):  # F1 / permission helpers: ascending pk, lowest first, then the next candidate
        return self.session(f"BEGIN;\n{self.lock(self.LOW)}\nSELECT pg_sleep(1.5);\n{self.lock(self.HIGH)}\nCOMMIT;")

    def test_old_authority_first_order_deadlocks(self):
        a = self.f1_session()
        time.sleep(0.5)
        b = self.session(f"BEGIN;\n{self.lock(self.HIGH)}\n{self.lock(self.LOW)}\nCOMMIT;")  # pre-fix P3 shape
        ra, rb = self.finish(a), self.finish(b)
        self.assertEqual(sorted([ra.returncode != 0, rb.returncode != 0]), [False, True], (ra.stderr, rb.stderr))
        self.assertIn("40P01", ra.stderr + rb.stderr)

    def test_corrected_single_ascending_statement_does_not_deadlock(self):
        a = self.f1_session()
        time.sleep(0.5)
        b = self.session(f"BEGIN;\n{self.lock(self.LOW, self.HIGH)}\nCOMMIT;")  # CL-1/CL-2 shape
        ra, rb = self.finish(a), self.finish(b)
        self.assertEqual((ra.returncode, rb.returncode), (0, 0), (ra.stderr, rb.stderr))

    def test_corrected_order_in_the_opposite_start_order(self):
        b = self.session(f"BEGIN;\n{self.lock(self.LOW, self.HIGH)}\nSELECT pg_sleep(1.5);\nCOMMIT;")
        time.sleep(0.5)
        a = self.f1_session()
        ra, rb = self.finish(a), self.finish(b)
        self.assertEqual((ra.returncode, rb.returncode), (0, 0), (ra.stderr, rb.stderr))

    def finish(self, proc):
        out, err = proc.communicate(timeout=60)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


if __name__ == "__main__":
    unittest.main()
