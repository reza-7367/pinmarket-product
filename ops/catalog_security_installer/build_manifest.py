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


def sec_fn(name, args, returns, secdef, acl, search_path="search_path=pg_catalog, pg_temp", owner=VERIFIER, **extra):
    return {**extra, "schema": "catalog_security", "name": name, "args": args, "returns": returns, "language": "plpgsql",
            "owner": owner, "security_definer": secdef, "config": [search_path], "acl": acl,
            "body_sha256": body_sha(name)}


def trig(name, fn, ttype, columns=(), deferred=None):
    t = {"name": name, "function": fn, "type": ttype, "enabled": "O", "columns": list(columns), "args": 0}
    if deferred is not None:
        t.update({"deferrable": deferred, "initdeferred": deferred})
    return t


def previous_sha():
    sys.path.insert(0, str(HERE.parents[1]))
    from ops.catalog_security_installer.installer import canonical_sha256
    return canonical_sha256(json.loads((HERE / "manifest_v2.json").read_text(encoding="utf-8")))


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
               "bytea", False, [f"{LEDGER}=X/{LEDGER}"], owner=LEDGER, volatility="i", strict=False),
        sec_fn("command_ledger_insert_guard_fn", "", "trigger", False, [f"{LEDGER}=X/{LEDGER}"], owner=LEDGER),
        sec_fn("command_ledger_complete_fn", "", "trigger", True, [f"{LEDGER}=X/{LEDGER}"], SP_KEYS, owner=LEDGER),
        sec_fn("lock_command_and_nonce", "p_command_id uuid, p_nonce uuid", "void", False, [f"{LEDGER}=X/{LEDGER}"], owner=LEDGER),
        sec_fn("record_command_attempt",
               "p_command_id uuid, p_nonce uuid, p_key_id text, p_envelope_digest bytea, p_issued_at timestamp with time zone, p_expires_at timestamp with time zone, p_scope_type integer, p_scope_id bigint, p_digest_version integer, p_operation integer, p_actor_type integer, p_actor_id bigint, p_target_type integer, p_target_id bigint, p_payload_schema_version integer, p_payload bytea",
               "bytea", True, [f"{LEDGER}=X/{LEDGER}"], SP_KEYS, owner=LEDGER, volatility="v", strict=False),
        sec_fn("record_command_outcome",
               "p_command_id uuid, p_request_digest bytea, p_nonce uuid, p_result_entity_type integer, p_result_entity_id bigint, p_result_history_id bigint",
               "void", True, [f"{LEDGER}=X/{LEDGER}"], SP_KEYS, owner=LEDGER, volatility="v", strict=False),
        sec_fn("find_command", "p_command_id uuid",
               "TABLE(request_digest bytea, digest_version smallint, operation smallint, actor_type smallint, actor_id bigint, target_type smallint, target_id bigint, nonce uuid, outcome_status text, result_entity_type smallint, result_entity_id bigint, result_history_id bigint)",
               True, [f"{LEDGER}=X/{LEDGER}"], SP_KEYS, owner=LEDGER, volatility="s", strict=False),
        sec_fn("find_nonce", "p_nonce uuid", "uuid", True, [f"{LEDGER}=X/{LEDGER}"], SP_KEYS, owner=LEDGER, volatility="s", strict=False),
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
    deny_keys = deny_keys
    deny_key_fns = [{"kind": "function", "object": REG_SIG, "privilege": "EXECUTE"},
                    {"kind": "function", "object": TRN_SIG, "privilege": "EXECUTE"}]
    manifest = {
        "installer_version": 3,
        "previous_manifest_sha256": previous_sha(),
        "description": "F1 catalog_security Installer v3: v2 (roles, installer_state, history trigger-function conversion, signing-key registry owned by NOLOGIN pinmarket_key_registry) plus the semantic command / nonce / outcome ledgers (sole owner and writer = NOLOGIN role pinmarket_command_ledger; internal API with EXECUTE granted to nobody). No cryptographic verification, no verify/consume, no Runtime EXECUTE. Does NOT enable Product Create.",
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
        "event_triggers": [],
        "memberships": [
            {"role": OWNER, "member": MIGRATOR, "admin": False, "inherit": False, "set": True, "required": True},
            {"role": KEY_ADMIN, "member": OPERATOR, "admin": False, "inherit": False, "set": True, "required": False},
        ],
        "required_migrations": [{"app": "catalog", "name": "0044_legacy_attribute_value_trigger_table_safe_guards"}],
        "domain_tables": [{"name": "catalog_product"}, {"name": "catalog_productcategoryassignment"}],
        "managed_trigger_function": {"schema": "public", "name": HIST_FN, "args": "", "body_sha256": hist["body_sha256"]},
        "schema": {
            "owner": KEY_REGISTRY,
            "acl": sorted([f"{KEY_REGISTRY}=U/{KEY_REGISTRY}", f"{KEY_ADMIN}=U/{KEY_REGISTRY}", f"{VERIFIER}=U/{KEY_REGISTRY}", f"{LEDGER}=U/{KEY_REGISTRY}"]),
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
             "denied": [deny_sec_use, deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger + deny_ledger_fns},
            {"role": RUNTIME, "owned": [],
             "denied": [deny_sec_use, deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger + deny_ledger_fns},
            {"role": VERIFIER, "owned": [
                "function catalog_security.installer_state_guard_fn()",
                "function catalog_security.append_only_guard_fn()",
                "function catalog_security.public_keys_guard_fn()",
                "function catalog_security.key_registry_insert_guard_fn()",
                "sequence catalog_security.installer_state_id_seq",
                "table catalog_security.installer_state"],
             "privileges": ["schema catalog_security:USAGE"],
             "denied": [deny_sec_create, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger + deny_ledger_fns},
            {"role": KEY_REGISTRY, "owned": [
                "schema catalog_security",
                "function catalog_security.public_keys_audit_pairing_fn()",
                f"function {REG_SIG}",
                f"function {TRN_SIG}",
                "sequence catalog_security.key_audit_log_audit_id_seq",
                "table catalog_security.public_keys",
                "table catalog_security.key_audit_log"],
             "privileges": [],   # schema USAGE is the owner's own
             "denied": [deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_ledger + deny_ledger_fns},
            {"role": LEDGER, "owned": [
                *[f"function {f}" for f in LEDGER_FNS],
                "function catalog_security.command_ledger_insert_guard_fn()",
                "function catalog_security.command_ledger_complete_fn()",
                "table catalog_security.command_ledger", "table catalog_security.nonce_ledger", "table catalog_security.command_outcomes"],
             "privileges": ["schema catalog_security:USAGE"],
             "denied": [deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_key_fns},
            {"role": WRITER, "owned": [f"function {HIST_SIG}"],
             "privileges": ["schema public:USAGE", f"sequence public.{SEQ}:USAGE",
                            "table public.catalog_product:SELECT",
                            "table public.catalog_productcategoryassignment:INSERT"],
             "denied": [deny_sec_use, deny_sec_create, deny_state, deny_pub_create] + deny_keys + deny_key_fns + deny_ledger + deny_ledger_fns + [
                        {"kind": "table", "object": "public.catalog_product", "privilege": "INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"},
                        {"kind": "table", "object": "public.catalog_productcategoryassignment", "privilege": "SELECT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"}]},
            {"role": KEY_ADMIN, "owned": [],
             "privileges": sorted(["schema catalog_security:USAGE",
                                   "function catalog_security.register_public_key(p_key_id text, p_public_key bytea, p_not_before timestamp with time zone, p_not_after timestamp with time zone, p_reason text):EXECUTE",
                                   "function catalog_security.transition_key_status(p_key_id text, p_new_status text, p_reason text):EXECUTE"]),
             "denied": [deny_sec_create, deny_state, deny_hist_fn, deny_pub_create] + deny_keys + deny_ledger + deny_ledger_fns},
        ],
    }
    manifest["files"] = {
        f"sql/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((HERE / "sql").glob("*.sql"))
    }
    return manifest


def dump(manifest):
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    (HERE / "manifest.json").write_text(dump(build()), encoding="utf-8")
    print("manifest.json written")
