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
OPERATOR = "pinmarket_key_operator"
SEARCH_PATH = "search_path=pg_catalog, public, pg_temp"
HIST_FN = "catalog_product_category_initial_assignment_fn"
HIST_SIG = f"public.{HIST_FN}()"
SEQ = "catalog_productcategoryassignment_id_seq"


def legacy_fn(name):
    return {"schema": "public", "name": name, "args": "", "returns": "trigger", "language": "plpgsql",
            "owner": OWNER, "security_definer": False, "config": [], "acl": [],
            "body_sha256": body_sha256(name)}


def guard_body_sha():
    text = (HERE / "sql" / "020_objects.sql").read_text(encoding="utf-8")
    m = re.search(r"\$g\$(.*?)\$g\$", text, re.S)
    return hashlib.sha256(m.group(1).encode("utf-8")).hexdigest()


def trig(name, fn, ttype, columns=()):
    return {"name": name, "function": fn, "type": ttype, "enabled": "O", "columns": list(columns), "args": 0}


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
    ]
    deny_state = {"kind": "table", "object": "catalog_security.installer_state", "privilege": "SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"}
    deny_hist_fn = {"kind": "function", "object": HIST_SIG, "privilege": "EXECUTE"}
    deny_sec_use = {"kind": "schema", "object": "catalog_security", "privilege": "USAGE"}
    deny_sec_create = {"kind": "schema", "object": "catalog_security", "privilege": "CREATE"}
    deny_pub_create = {"kind": "schema", "object": "public", "privilege": "CREATE"}
    manifest = {
        "installer_version": 1,
        "description": "F1 catalog_security Installer v1: roles, closed memberships, installer_state, history trigger-function conversion. Does NOT enable Product Create.",
        "names": {"owner": OWNER, "migrator": MIGRATOR, "runtime": RUNTIME, "verifier": VERIFIER,
                  "writer": WRITER, "key_admin": KEY_ADMIN},
        "roles": [
            {"name": OWNER, "login": False, "config": []}, {"name": MIGRATOR, "login": True, "config": []},
            {"name": RUNTIME, "login": True, "config": []}, {"name": VERIFIER, "login": False, "config": []},
            {"name": WRITER, "login": False, "config": []}, {"name": KEY_ADMIN, "login": False, "config": []},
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
            "acl": [f"{VERIFIER}=U/{VERIFIER}"],
            "relations": ["installer_state", "installer_state_id_seq", "installer_state_pkey"],
            "table_acls": [{"name": "catalog_security.installer_state", "acl": []}],
        },
        "functions": functions,
        "triggers": triggers,
        "role_state": [
            {"role": MIGRATOR, "owned": [], "privileges": [],
             "denied": [deny_sec_use, deny_sec_create, deny_state, deny_hist_fn, deny_pub_create]},
            {"role": RUNTIME, "owned": [],
             "denied": [deny_sec_use, deny_sec_create, deny_state, deny_hist_fn, deny_pub_create]},
            {"role": VERIFIER, "privileges": [], "owned": [
                "function catalog_security.installer_state_guard_fn()",
                "schema catalog_security",
                "sequence catalog_security.installer_state_id_seq",
                "table catalog_security.installer_state"],
             "denied": [deny_sec_create, deny_hist_fn, deny_pub_create]},
            {"role": WRITER, "owned": [f"function {HIST_SIG}"],
             "privileges": ["schema public:USAGE", f"sequence public.{SEQ}:USAGE",
                            "table public.catalog_product:SELECT",
                            "table public.catalog_productcategoryassignment:INSERT"],
             "denied": [deny_sec_use, deny_sec_create, deny_state, deny_pub_create,
                        {"kind": "table", "object": "public.catalog_product", "privilege": "INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"},
                        {"kind": "table", "object": "public.catalog_productcategoryassignment", "privilege": "SELECT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER"}]},
            {"role": KEY_ADMIN, "owned": [], "privileges": [], "denied": [deny_sec_use, deny_sec_create, deny_state, deny_hist_fn, deny_pub_create]},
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
