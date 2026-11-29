"""Developer tool: regenerate manifest.json (never run by the Installer itself).

The manifest is the single source of truth for `install` and `verify`.  Body
hashes of migration-defined functions come from the migration *source text*;
SQL file hashes from the files in sql/.  `tests` assert that the committed
manifest equals this tool's output, so a stale manifest fails CI.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from ops.catalog_security_installer.migration_bodies import body_sha256  # noqa: E402

OWNER, MIGRATOR, RUNTIME = "pinmarket_owner", "pinmarket_migrator", "pinmarket_runtime"
VERIFIER, WRITER, KEY_ADMIN = "pinmarket_verifier", "pinmarket_initial_history_writer", "pinmarket_key_admin"
KEY_REGISTRY = "pinmarket_key_registry"
LEDGER = "pinmarket_command_ledger"
OPERATOR = "pinmarket_key_operator"
SEARCH_PATH = "search_path=pg_catalog, public, pg_temp"
HIST_FN = "catalog_product_category_initial_assignment_fn"
HIST_SIG = f"public.{HIST_FN}()"
SEQ = "catalog_productcategoryassignment_id_seq"
SP_KEYS = "search_path=pg_catalog, catalog_security, pg_temp"
REG_SIG = "catalog_security.register_public_key(text,bytea,timestamp with time zone,timestamp with time zone,text)"
PARSED = ("TABLE(key_id text, operation_code integer, issued_at_us bigint, expires_at_us bigint, command_id uuid, nonce uuid, "
          "actor_type integer, actor_id bigint, target_present boolean, target_type integer, target_id bigint, scope_type integer, "
          "scope_id bigint, payload_schema_version integer, payload bytea)")
TRN_SIG = "catalog_security.transition_key_status(text,text,text)"


def legacy_fn(name):
    return {"schema": "public", "name": name, "args": "", "returns": "trigger", "language": "plpgsql",
            "owner": OWNER, "security_definer": False, "config": [], "acl": [],
            "body_sha256": body_sha256(name)}


def guard_body_sha():
    text = (HERE / "sql" / "020_objects.sql").read_text(encoding="utf-8")
    m = re.search(r"\$g\$(.*?)\$g\$", text, re.S)
    return hashlib.sha256(m.group(1).encode("utf-8")).hexdigest()


def body_sha(name):
    text = (HERE / "sql" / "020_objects.sql").read_text(encoding="utf-8")
    m = re.search(r"\$b_%s\$(.*?)\$b_%s\$" % (name, name), text, re.S)
    return hashlib.sha256(m.group(1).encode("utf-8")).hexdigest()


def ledger_acl():
    return sorted([f"{LEDGER}=X/{LEDGER}", f"{VERIFIER}=X/{LEDGER}"])


def sec_fn(name, args, returns, secdef, acl, search_path="search_path=pg_catalog, pg_temp", owner=VERIFIER, **extra):
    return {**extra, "schema": "catalog_security", "name": name, "args": args, "returns": returns, "language": "plpgsql",
            "owner": owner, "security_definer": secdef, "config": [search_path], "acl": acl,
            "body_sha256": body_sha(name)}


def trig(name, fn, ttype, columns=(), deferred=None):
    t = {"name": name, "function": fn, "type": ttype, "enabled": "O", "columns": list(columns), "args": 0}
    if deferred is not None:
        t.update({"deferrable": deferred, "initdeferred": deferred})
    return t

# F-B: pg_restore re-parses CHECK expressions and flattens nested ANDs (pure associativity).  These are the ONLY accepted alternative
# deparsings, each paired with the exact canonical definition and nothing else; they were extracted from a real pg_dump/pg_restore round trip
# (PostgreSQL 16) and are reviewed literals - never produced by a normaliser.  tests/test_installer_v5.py proves each pair differs only by AND associativity.
RESTORE_EQUIVALENTS = [
    {'table': 'catalog_security.command_ledger', 'name': 'command_ledger_payload_check', 'def': 'CHECK ((((payload_schema_version >= 1) AND (payload_schema_version <= 65535)) AND ((octet_length(payload) >= 1) AND (octet_length(payload) <= 1048576))))', 'equivalent_defs': ['CHECK (((payload_schema_version >= 1) AND (payload_schema_version <= 65535) AND ((octet_length(payload) >= 1) AND (octet_length(payload) <= 1048576))))']},
    {'table': 'catalog_security.command_ledger', 'name': 'command_ledger_target_check', 'def': 'CHECK ((((target_type IS NULL) AND (target_id IS NULL)) OR (((target_type >= 1) AND (target_type <= 255)) AND (target_id >= 1))))', 'equivalent_defs': ['CHECK ((((target_type IS NULL) AND (target_id IS NULL)) OR ((target_type >= 1) AND (target_type <= 255) AND (target_id >= 1))))']},
    {'table': 'catalog_security.command_outcomes', 'name': 'command_outcomes_result_check', 'def': 'CHECK ((((result_entity_type >= 1) AND (result_entity_type <= 255)) AND (result_entity_id >= 1) AND (result_history_id >= 1)))', 'equivalent_defs': ['CHECK (((result_entity_type >= 1) AND (result_entity_type <= 255) AND (result_entity_id >= 1) AND (result_history_id >= 1)))']},
    {'table': 'catalog_security.key_audit_log', 'name': 'key_audit_log_reason_check', 'def': "CHECK ((((char_length(reason) >= 1) AND (char_length(reason) <= 500)) AND (btrim(reason) <> ''::text)))", 'equivalent_defs': ["CHECK (((char_length(reason) >= 1) AND (char_length(reason) <= 500) AND (btrim(reason) <> ''::text)))"]},
    {'table': 'catalog_security.nonce_ledger', 'name': 'nonce_ledger_scope_check', 'def': 'CHECK ((((scope_type >= 1) AND (scope_type <= 3)) AND (scope_id >= 0)))', 'equivalent_defs': ['CHECK (((scope_type >= 1) AND (scope_type <= 3) AND (scope_id >= 0)))']},
]
PGSODIUM_FN = "pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)"
PGSODIUM_FN_ID = "pgsodium.crypto_sign_verify_detached(bytea, bytea, bytea)"   # TYPE-ONLY rendering (oidvectortypes): argument names are NOT part of the identity (O-7.2)
# Security contract of the single pgsodium function the verifier may use (O-7.2).  Identity = schema + name + argument types in order; argument NAMES are ignored.
CRYPTO_FUNCTION_CONTRACT = {
    "schema": "pgsodium", "name": "crypto_sign_verify_detached", "arg_types": ["bytea", "bytea", "bytea"],
    "return_type": "boolean", "returns_set": False, "kind": "f", "language": "c",
    "security_definer": False, "config": [],            # invoker rights, no function-level search_path/GUC override
    "owner_must_be_superuser": True, "extension": "pgsodium",   # owned by a superuser and a member of the extension (not a look-alike)
}
EXTENSION_ACL = {
    "extension": "pgsodium",
    "schema": "pgsodium",
    "public_schema_privileges": [],                       # PUBLIC: no USAGE, no CREATE
    "public_function_execute": [],                        # PUBLIC: EXECUTE on NO pgsodium function (dynamic scan: also catches functions added by an update)
    "public_relation_privileges": [],                     # PUBLIC: nothing on tables / views / sequences
    "schema_grants": [{"role": VERIFIER, "privilege": "USAGE"}],
    "function_grants": [{"role": VERIFIER, "function": PGSODIUM_FN, "privilege": "EXECUTE"}],
    "extension_roles": ["pgsodium_keyholder", "pgsodium_keyiduser", "pgsodium_keymaker"],   # keep the grants the extension itself gave them; never touched
}


def previous_sha():
    sys.path.insert(0, str(HERE.parents[1]))
    from ops.catalog_security_installer.installer import canonical_sha256
    return canonical_sha256(json.loads((HERE / "manifest_v4.json").read_text(encoding="utf-8")))


# Catalog structure of the managed tables as deparsed by PostgreSQL (columns, constraints, non-constraint indexes).
# Reviewed data, captured from a real install; the CI jobs run on PostgreSQL 18 and fail on any deparse difference.
TABLE_DEFS = json.loads((HERE / "table_defs.json").read_text(encoding="utf-8"))


def build():
    hist = legacy_fn(HIST_FN)
    hist.update({"owner": WRITER, "security_definer": True, "config": [SEARCH_PATH],
                 "acl": [f"{WRITER}=X/{WRITER}"]})
    guard = {"schema": "catalog_security", "name": "installer_state_guard_fn", "args": "", "returns": "trigger",
             "language": "plpgsql", "owner": VERIFIER, "security_definer": False,
             "config": ["search_path=pg_catalog, pg_temp"], "acl": [f"{VERIFIER}=X/{VERIFIER}"],
             "body_sha256": guard_body_sha()}
    functions = [
        legacy_fn("catalog_check_current_revision_pointer"),
        legacy_fn("catalog_identity_current_revision_context_guard_fn"),
        legacy_fn("catalog_identity_lifecycle_guard_fn"),
        legacy_fn("catalog_product_category_immutable_fn"),
        legacy_fn("catalog_product_category_assignment_insert_guard_fn"),
        legacy_fn("catalog_product_category_assignment_immutable_fn"),
        hist, guard,
        sec_fn("append_only_guard_fn", "", "trigger", False, [f"{VERIFIER}=X/{VERIFIER}"]),
        sec_fn("key_registry_insert_guard_fn", "", "trigger", False, [f"{VERIFIER}=X/{VERIFIER}"]),
        sec_fn("public_keys_guard_fn", "", "trigger", False, [f"{VERIFIER}=X/{VERIFIER}"]),
        sec_fn("public_keys_audit_pairing_fn", "", "trigger", True, [f"{KEY_REGISTRY}=X/{KEY_REGISTRY}"], owner=KEY_REGISTRY),
        sec_fn("register_public_key",
               "p_key_id text, p_public_key bytea, p_not_before timestamp with time zone, p_not_after timestamp with time zone, p_reason text",
               "bigint", True, sorted([f"{KEY_REGISTRY}=X/{KEY_REGISTRY}", f"{KEY_ADMIN}=X/{KEY_REGISTRY}"]), SP_KEYS, owner=KEY_REGISTRY),
        sec_fn("transition_key_status", "p_key_id text, p_new_status text, p_reason text",
               "bigint", True, sorted([f"{KEY_REGISTRY}=X/{KEY_REGISTRY}", f"{KEY_ADMIN}=X/{KEY_REGISTRY}"]), SP_KEYS, owner=KEY_REGISTRY),
        sec_fn("compute_request_digest",
               "p_digest_version integer, p_operation integer, p_actor_type integer, p_actor_id bigint, p_target_type integer, p_target_id bigint, p_payload_schema_version integer, p_payload bytea",
               "bytea", False, ledger_acl(), owner=LEDGER, volatility="i", strict=False),
        sec_fn("command_ledger_insert_guard_fn", "", "trigger", False, [f"{LEDGER}=X/{LEDGER}"], owner=LEDGER),
        sec_fn("command_ledger_complete_fn", "", "trigger", True, [f"{LEDGER}=X/{LEDGER}"], SP_KEYS, owner=LEDGER),
        sec_fn("lock_command_and_nonce", "p_command_id uuid, p_nonce uuid", "void", False, ledger_acl(), owner=LEDGER),
        sec_fn("record_command_attempt",
               "p_command_id uuid, p_nonce uuid, p_key_id text, p_envelope_digest bytea, p_issued_at timestamp with time zone, p_expires_at timestamp with time zone, p_scope_type integer, p_scope_id bigint, p_digest_version integer, p_operation integer, p_actor_type integer, p_actor_id bigint, p_target_type integer, p_target_id bigint, p_payload_schema_version integer, p_payload bytea",
               "bytea", True, ledger_acl(), SP_KEYS, owner=LEDGER, volatility="v", strict=False),
        sec_fn("record_command_outcome",
               "p_command_id uuid, p_request_digest bytea, p_nonce uuid, p_result_entity_type integer, p_result_entity_id bigint, p_result_history_id bigint",
               "void", True, ledger_acl(), SP_KEYS, owner=LEDGER, volatility="v", strict=False),
        sec_fn("find_command", "p_command_id uuid",
               "TABLE(request_digest bytea, digest_version smallint, operation smallint, actor_type smallint, actor_id bigint, target_type smallint, target_id bigint, nonce uuid, outcome_status text, result_entity_type smallint, result_entity_id bigint, result_history_id bigint)",
               True, ledger_acl(), SP_KEYS, owner=LEDGER, volatility="s", strict=False),
        sec_fn("find_nonce", "p_nonce uuid", "uuid", True, ledger_acl(), SP_KEYS, owner=LEDGER, volatility="s", strict=False),
        sec_fn("find_verification_key", "p_key_id text, p_lock boolean",
               "TABLE(public_key bytea, status text, not_before timestamp with time zone, not_after timestamp with time zone, retired_at timestamp with time zone, revoked_at timestamp with time zone)",
               True, sorted([f"{KEY_REGISTRY}=X/{KEY_REGISTRY}", f"{VERIFIER}=X/{KEY_REGISTRY}"]), SP_KEYS, owner=KEY_REGISTRY,
               volatility="v", strict=False),
        sec_fn("parse_envelope", "p_data bytea", PARSED, False, [f"{VERIFIER}=X/{VERIFIER}"], volatility="i", strict=False),
        sec_fn("ed25519_verify", "p_signature bytea, p_message bytea, p_public_key bytea", "boolean", False,
               [f"{VERIFIER}=X/{VERIFIER}"], volatility="s", strict=False),
        sec_fn("key_is_eligible",
               "p_status text, p_not_before timestamp with time zone, p_not_after timestamp with time zone, p_retired_at timestamp with time zone, p_revoked_at timestamp with time zone, p_issued_at_us bigint, p_expires_at_us bigint",
               "boolean", False, [f"{VERIFIER}=X/{VERIFIER}"], volatility="v", strict=False),
        sec_fn("verify_and_parse", "p_envelope bytea, p_signature bytea, p_lock_key boolean", PARSED, False,
               [f"{VERIFIER}=X/{VERIFIER}"], volatility="v", strict=False),
        sec_fn("lock_and_select_authority", "p_actor_id bigint, p_category_id bigint",
               "TABLE(authority_scope_type integer, authority_scope_id bigint)", False, [f"{VERIFIER}=X/{VERIFIER}"],
               volatility="v", strict=False),
        sec_fn("consume_signed_command", "p_envelope bytea, p_signature bytea",
               "TABLE(result_entity_type text, result_entity_id bigint, result_history_id bigint, was_replay boolean)",
               True, sorted([f"{VERIFIER}=X/{VERIFIER}", f"{RUNTIME}=X/{VERIFIER}"]), volatility="v", strict=False),
    ]
    P = "public."
    triggers = [
        {"table": "public.catalog_product", "expected": [
            trig("catalog_product_current_revision_guard", P + "catalog_check_current_revision_pointer", 23, ["current_published_revision_id"]),
            trig("catalog_product_current_revision_context_guard", P + "catalog_identity_current_revision_context_guard_fn", 23, ["current_published_revision_id"]),
            trig("catalog_product_lifecycle_guard", P + "catalog_identity_lifecycle_guard_fn", 31),
            trig("catalog_product_category_immutable", P + "catalog_product_category_immutable_fn", 19, ["category_id"]),
            trig("catalog_product_category_initial_assignment", P + HIST_FN, 5),
        ]},
        {"table": "public.catalog_productcategoryassignment", "expected": [
            trig("catalog_product_category_assignment_insert_guard", P + "catalog_product_category_assignment_insert_guard_fn", 7),
            trig("catalog_product_category_assignment_immutable", P + "catalog_product_category_assignment_immutable_fn", 27),
        ]},
        {"table": "catalog_security.installer_state", "expected": [
            trig("installer_state_no_update_delete", "catalog_security.installer_state_guard_fn", 27),
            trig("installer_state_no_truncate", "catalog_security.installer_state_guard_fn", 34),
        ]},
        {"table": "catalog_security.public_keys", "expected": [
            trig("public_keys_guard", "catalog_security.public_keys_guard_fn", 27, deferred=False),
            trig("public_keys_insert_guard", "catalog_security.key_registry_insert_guard_fn", 7, deferred=False),
            trig("public_keys_no_truncate", "catalog_security.append_only_guard_fn", 34, deferred=False),
            trig("public_keys_audit_pairing", "catalog_security.public_keys_audit_pairing_fn", 21, deferred=True),
        ]},
        {"table": "catalog_security.key_audit_log", "expected": [
            trig("key_audit_log_no_update_delete", "catalog_security.append_only_guard_fn", 27, deferred=False),
            trig("key_audit_log_insert_guard", "catalog_security.key_registry_insert_guard_fn", 7, deferred=False),
            trig("key_audit_log_no_truncate", "catalog_security.append_only_guard_fn", 34, deferred=False),
        ]},
        {"table": "catalog_security.command_ledger", "expected": [
            trig("command_ledger_no_update_delete", "catalog_security.append_only_guard_fn", 27, deferred=False),
            trig("command_ledger_insert_guard", "catalog_security.command_ledger_insert_guard_fn", 7, deferred=False),
            trig("command_ledger_no_truncate", "catalog_security.append_only_guard_fn", 34, deferred=False),
            trig("command_ledger_complete", "catalog_security.command_ledger_complete_fn", 5, deferred=True),
        ]},
        {"table": "catalog_security.nonce_ledger", "expected": [
            trig("nonce_ledger_no_update_delete", "catalog_security.append_only_guard_fn", 27, deferred=False),
            trig("nonce_ledger_insert_guard", "catalog_security.command_ledger_insert_guard_fn", 7, deferred=False),
            trig("nonce_ledger_no_truncate", "catalog_security.append_only_guard_fn", 34, deferred=False),
        ]},
        {"table": "catalog_security.command_outcomes", "expected": [
            trig("command_outcomes_no_update_delete", "catalog_security.append_only_guard_fn", 27, deferred=False),
            trig("command_outcomes_insert_guard", "catalog_security.command_ledger_insert_guard_fn", 7, deferred=False),
            trig("command_outcomes_no_truncate", "catalog_security.append_only_guard_fn", 34, deferred=False),
        ]},
    ]
    deny_state = {"kind": "table", "object": "catalog_security.installer_state", "privilege": "SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"}
    deny_hist_fn = {"kind": "function", "object": HIST_SIG, "privilege": "EXECUTE"}
    deny_sec_use = {"kind": "schema", "object": "catalog_security", "privilege": "USAGE"}
    deny_sec_create = {"kind": "schema", "object": "catalog_security", "privilege": "CREATE"}
    deny_pub_create = {"kind": "schema", "object": "public", "privilege": "CREATE"}
    deny_keys = [{"kind": "table", "object": f"catalog_security.{t}", "privilege": "SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"}
                 for t in ("public_keys", "key_audit_log")]
    LEDGER_TABLES = ("command_ledger", "nonce_ledger", "command_outcomes")
    LEDGER_FNS = [
        "catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea)",
        "catalog_security.lock_command_and_nonce(uuid,uuid)",
        "catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamp with time zone,timestamp with time zone,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea)",
        "catalog_security.record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint)",
        "catalog_security.find_command(uuid)", "catalog_security.find_nonce(uuid)"]
    deny_ledger = [{"kind": "table", "object": f"catalog_security.{t}", "privilege": "SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"}
                   for t in LEDGER_TABLES]
    deny_ledger_fns = [{"kind": "function", "object": f, "privilege": "EXECUTE"} for f in LEDGER_FNS]
    OWN = lambda n: next(f for f in functions if f["name"] == n)
    def tsig(n):
        return f"catalog_security.{n}({TYPES[n]})"
    TYPES = {"find_verification_key": "text,boolean", "parse_envelope": "bytea", "ed25519_verify": "bytea,bytea,bytea",
             "key_is_eligible": "text,timestamp with time zone,timestamp with time zone,timestamp with time zone,timestamp with time zone,bigint,bigint",
             "verify_and_parse": "bytea,bytea,boolean", "lock_and_select_authority": "bigint,bigint",
             "consume_signed_command": "bytea,bytea"}
    INTERNAL = ["find_verification_key", "parse_envelope", "ed25519_verify", "key_is_eligible", "verify_and_parse", "lock_and_select_authority"]
    deny_internal = [{"kind": "function", "object": tsig(n), "privilege": "EXECUTE"} for n in INTERNAL]
    deny_consume = [{"kind": "function", "object": tsig("consume_signed_command"), "privilege": "EXECUTE"}]
    deny_internal_but_key = [d for d in deny_internal if "find_verification_key" not in d["object"]]
    def exec_priv(n):
        return f"function catalog_security.{n}({OWN(n)['args']}):EXECUTE"
    ledger_priv = [f"function catalog_security.{n}({OWN(n)['args']}):EXECUTE" for n in
                   ("compute_request_digest", "lock_command_and_nonce", "record_command_attempt", "record_command_outcome", "find_command", "find_nonce")]
    VERIFIER_PRIVS = sorted([
        "schema catalog_security:USAGE", "schema public:USAGE",
        *[f"column public.catalog_product.{c}:INSERT" for c in ("created_at", "created_by_id", "category_id", "lifecycle_status")],
        "column public.catalog_product.id:SELECT",
        *[f"column public.catalog_productcategoryassignment.{c}:SELECT" for c in ("id", "product_id", "assignment_type")],
        "column public.catalog_category.id:SELECT", "column public.catalog_category.id:UPDATE",
        "column public.accounts_user.id:SELECT", "column public.accounts_user.is_active:SELECT", "column public.accounts_user.id:UPDATE",
        *[f"column public.catalog_catalogroleassignment.{c}:SELECT" for c in ("id", "user_id", "role", "scope_id", "is_active")],
        "column public.catalog_catalogroleassignment.id:UPDATE",
        *[f"column public.catalog_catalogscope.{c}:SELECT" for c in ("id", "scope_type", "category_id")],
        *[f"column public.catalog_catalogrolepermission.{c}:SELECT" for c in ("role", "permission_id")],
        *[f"column public.catalog_catalogpermission.{c}:SELECT" for c in ("id", "code")],
        exec_priv("find_verification_key"), *ledger_priv,
        "schema pgsodium:USAGE", f"function {PGSODIUM_FN_ID}:EXECUTE"])
    deny_keys = deny_keys
    deny_pgsodium = [{"kind": "schema", "object": "pgsodium", "privilege": "USAGE"}, {"kind": "function", "object": PGSODIUM_FN, "privilege": "EXECUTE"}]
    deny_key_fns = [{"kind": "function", "object": REG_SIG, "privilege": "EXECUTE"},
                    {"kind": "function", "object": TRN_SIG, "privilege": "EXECUTE"}]
    manifest = {
        "installer_version": 5,
        "previous_manifest_sha256": previous_sha(),
        "description": "F1 catalog_security Installer v5: v4 (roles, key registry, ledgers, signed-command verification and execution; Feature Flag stays OFF, D4 not executed) plus (F-A) the pgsodium hardening as part of the contract: PUBLIC has no USAGE on schema pgsodium and no EXECUTE on any pgsodium function, the verifier alone holds USAGE on the schema and EXECUTE on crypto_sign_verify_detached(bytea,bytea,bytea), the Runtime has no pgsodium access, and any other ACL (including one re-issued by ALTER EXTENSION pgsodium UPDATE) is drift; and (F-B) an exact, versioned allow-list of the only five CHECK definitions that pg_restore re-parenthesises (associativity of AND), every other constraint difference stays drift.",
        "names": {"owner": OWNER, "migrator": MIGRATOR, "runtime": RUNTIME, "verifier": VERIFIER,
                  "writer": WRITER, "key_admin": KEY_ADMIN, "key_registry": KEY_REGISTRY, "command_ledger": LEDGER},
        "roles": [
            {"name": OWNER, "login": False, "config": []}, {"name": MIGRATOR, "login": True, "config": []},
            {"name": RUNTIME, "login": True, "config": []}, {"name": VERIFIER, "login": False, "config": []},
            {"name": WRITER, "login": False, "config": []}, {"name": KEY_ADMIN, "login": False, "config": []},
            {"name": KEY_REGISTRY, "login": False, "config": []},
            {"name": LEDGER, "login": False, "config": []},
            {"name": OPERATOR, "login": True, "optional": True, "config": []},
        ],
        "event_triggers": ["pgsodium_trg_mask_update"],
        "extension_acl": EXTENSION_ACL,
        "restore_equivalent_constraints": RESTORE_EQUIVALENTS,
        "memberships": [
            {"role": OWNER, "member": MIGRATOR, "admin": False, "inherit": False, "set": True, "required": True},
            {"role": KEY_ADMIN, "member": OPERATOR, "admin": False, "inherit": False, "set": True, "required": False},
        ],
        "required_migrations": [{"app": "catalog", "name": "0044_legacy_attribute_value_trigger_table_safe_guards"}],
        "domain_tables": [
            {"name": "catalog_product", "columns": ["id", "created_at", "created_by_id", "category_id", "lifecycle_status"]},
            {"name": "catalog_productcategoryassignment", "columns": ["id", "product_id", "assignment_type"]},
            {"name": "catalog_category", "columns": ["id"]},
            {"name": "accounts_user", "columns": ["id", "is_active"]},
            {"name": "catalog_catalogroleassignment", "columns": ["id", "user_id", "role", "scope_id", "is_active"], "no_owner_check": True},
            {"name": "catalog_catalogscope", "columns": ["id", "scope_type", "category_id"], "no_owner_check": True},
            {"name": "catalog_catalogrolepermission", "columns": ["role", "permission_id"], "no_owner_check": True},
            {"name": "catalog_catalogpermission", "columns": ["id", "code"], "no_owner_check": True},
        ],
        "crypto": {"extension": "pgsodium", "function": "pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)",
                   "guc": "pgsodium.enable_event_trigger", "guc_value": "off", "function_contract": CRYPTO_FUNCTION_CONTRACT},
        "managed_trigger_function": {"schema": "public", "name": HIST_FN, "args": "", "body_sha256": hist["body_sha256"]},
        "schema": {
            "owner": KEY_REGISTRY,
            "acl": sorted([f"{KEY_REGISTRY}=U/{KEY_REGISTRY}", f"{KEY_ADMIN}=U/{KEY_REGISTRY}", f"{VERIFIER}=U/{KEY_REGISTRY}", f"{LEDGER}=U/{KEY_REGISTRY}", f"{RUNTIME}=U/{KEY_REGISTRY}"]),
            "relations": sorted(["installer_state", "installer_state_id_seq", "installer_state_pkey",
                                 "public_keys", "public_keys_pkey", "public_keys_public_key_key",
                                 "key_audit_log", "key_audit_log_audit_id_seq", "key_audit_log_pkey", "key_audit_log_key_id_idx",
                                 "command_ledger", "command_ledger_pkey", "command_ledger_command_digest_key",
                                 "nonce_ledger", "nonce_ledger_pkey", "nonce_ledger_command_id_key", "nonce_ledger_nonce_command_key",
                                 "command_outcomes", "command_outcomes_pkey", "command_outcomes_nonce_key"]),
            "table_acls": [{"name": "catalog_security.installer_state", "acl": []},
                           {"name": "catalog_security.public_keys", "acl": [], "owner": KEY_REGISTRY},
                           {"name": "catalog_security.key_audit_log", "acl": [], "owner": KEY_REGISTRY}] + [
                {"name": f"catalog_security.{t}", "acl": [], "owner": LEDGER} for t in ("command_ledger", "nonce_ledger", "command_outcomes")],
        },
        "functions": functions,
        "table_defs": TABLE_DEFS,
        "triggers": triggers,
        "role_state": [
            {"role": MIGRATOR, "owned": [], "privileges": [],
             "denied": deny_pgsodium + [deny_sec_use, deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger + deny_ledger_fns + deny_internal + deny_consume},
            {"role": RUNTIME, "owned": [],
             "required": ["schema catalog_security:USAGE", exec_priv("consume_signed_command")],
             "denied": deny_pgsodium + [deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger + deny_ledger_fns + deny_internal},
            {"role": VERIFIER, "owned": [
                "function catalog_security.installer_state_guard_fn()",
                "function catalog_security.append_only_guard_fn()",
                "function catalog_security.public_keys_guard_fn()",
                "function catalog_security.key_registry_insert_guard_fn()",
                *[f"function {tsig(n)}" for n in INTERNAL if n != "find_verification_key"],
                f"function {tsig('consume_signed_command')}",
                "sequence catalog_security.installer_state_id_seq",
                "table catalog_security.installer_state"],
             "privileges": VERIFIER_PRIVS,
             "denied": [deny_sec_create, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger},
            {"role": KEY_REGISTRY, "owned": [
                "schema catalog_security",
                "function catalog_security.public_keys_audit_pairing_fn()",
                f"function {REG_SIG}",
                f"function {TRN_SIG}",
                f"function {tsig('find_verification_key')}",
                "sequence catalog_security.key_audit_log_audit_id_seq",
                "table catalog_security.public_keys",
                "table catalog_security.key_audit_log"],
             "privileges": [],   # schema USAGE is the owner's own
             "denied": deny_pgsodium + [deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_ledger + deny_ledger_fns},
            {"role": LEDGER, "owned": [
                *[f"function {f}" for f in LEDGER_FNS],
                "function catalog_security.command_ledger_insert_guard_fn()",
                "function catalog_security.command_ledger_complete_fn()",
                "table catalog_security.command_ledger", "table catalog_security.nonce_ledger", "table catalog_security.command_outcomes"],
             "privileges": ["schema catalog_security:USAGE"],
             "denied": deny_pgsodium + [deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns},
            {"role": WRITER, "owned": [f"function {HIST_SIG}"],
             "privileges": ["schema public:USAGE", f"sequence public.{SEQ}:USAGE",
                            "table public.catalog_product:SELECT",
                            "table public.catalog_productcategoryassignment:INSERT"],
             "denied": deny_pgsodium + [deny_sec_use, deny_sec_create, deny_state, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger + deny_ledger_fns + deny_internal + deny_consume + [
                        {"kind": "table", "object": "public.catalog_product", "privilege": "INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"},
                        {"kind": "table", "object": "public.catalog_productcategoryassignment", "privilege": "SELECT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"}]},
            {"role": KEY_ADMIN, "owned": [],
             "privileges": sorted(["schema catalog_security:USAGE",
                                   "function catalog_security.register_public_key(p_key_id text, p_public_key bytea, p_not_before timestamp with time zone, p_not_after timestamp with time zone, p_reason text):EXECUTE",
                                   "function catalog_security.transition_key_status(p_key_id text, p_new_status text, p_reason text):EXECUTE"]),
             "denied": deny_pgsodium + [deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_ledger + deny_ledger_fns + deny_internal + deny_consume},
        ],
    }
    for eq in RESTORE_EQUIVALENTS:   # each allow-list entry must pair with the exact canonical definition recorded for that constraint
        td = next(t for t in manifest["table_defs"] if t["name"] == eq["table"])
        canon = next(c for c in td["constraints"] if c["name"] == eq["name"])
        assert canon["type"] == "c" and canon["def"] == eq["def"], (eq["table"], eq["name"])
    manifest["files"] = {
        f"sql/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((HERE / "sql").glob("*.sql"))
    }
    return manifest


def dump(manifest):
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    (HERE / "manifest.json").write_text(dump(build()), encoding="utf-8")
    print("manifest.json written")
