"""Step 2 (Amendment 001, A-007): contract tests against the REAL Django-migrated Catalog schema.

These tests need no signed-command code. They pin the facts the production `consume_signed_command` will depend on
(Product INSERT contract, trigger set, authority tables, FOR UPDATE/SHARE privilege needs) and document which
production objects are still MISSING. They run only in the CI job `real-migrated-database`
(PINMARKET_INSTALLER_FIXTURE=real); locally they are skipped, never silently passed.
"""
import json
import os
import subprocess
import sys
import unittest

from ops.catalog_security_installer.tests import harness as h
from ops.catalog_security_installer.tests.test_installer import DbCase, REPO, needs_db, real_only

PROBE = str(REPO / "ops" / "catalog_security_installer" / "tests" / "real_product_probe.py")
PRODUCT_INSERT = ("INSERT INTO public.catalog_product (category_id, created_at, created_by_id, current_published_revision_id, "
                  "lifecycle_status, lifecycle_changed_at, lifecycle_changed_by_id) "
                  "VALUES ({cat}, now(), {usr}, NULL, 'ACTIVE', NULL, NULL);")


def script(db, text):
    return subprocess.run([h.PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", db, "-f", "-"],
                          input=text, capture_output=True, text=True)


@needs_db
@real_only
class RealSchemaContractTests(DbCase):
    def probe_seed(self):
        env = dict(os.environ)
        env.update({"DB_NAME": self.db, "DB_USER": "postgres", "DB_PASSWORD": os.environ.get("PGPASSWORD", ""),
                    "DB_HOST": os.environ.get("PGHOST", "localhost"), "DB_PORT": os.environ.get("PGPORT", "5432"),
                    "CATALOG_SIGNED_PRODUCT_CREATE_ENABLED": "0"})
        proc = subprocess.run([sys.executable, PROBE, "seed"], capture_output=True, text=True, env=env, cwd=str(REPO))
        self.assertEqual(proc.returncode, 0, proc.stderr[-1500:])
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(out["ok"], out)
        return out["user_id"], out["category_id"]

    # ---- TRG-06 / TRG-06a: the INSERT trigger set on catalog_product (frozen 10.3, G-18) ----
    def test_product_trigger_set_matches_frozen_inventory(self):
        rows = self.q("SELECT tgname||'|'||tgenabled::text||'|'||p.prosecdef::int||'|'||pg_get_userbyid(p.proowner) "
                      "FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid "
                      "WHERE t.tgrelid = 'public.catalog_product'::regclass AND NOT t.tgisinternal ORDER BY tgname COLLATE \"C\"").splitlines()
        names = [r.split("|")[0] for r in rows]
        self.assertEqual(names, sorted([
            "catalog_product_category_immutable", "catalog_product_category_initial_assignment",
            "catalog_product_current_revision_context_guard", "catalog_product_current_revision_guard",
            "catalog_product_lifecycle_guard"]), rows)
        for r in rows:
            self.assertEqual(r.split("|")[1], "O", r)
            self.assertEqual(r.split("|")[2], "0", f"all migrated trigger functions are SECURITY INVOKER before the Installer: {r}")
            self.assertEqual(r.split("|")[3], "pinmarket_owner", r)

    def test_history_table_trigger_set(self):
        names = self.q("SELECT string_agg(tgname, ',' ORDER BY tgname COLLATE \"C\") FROM pg_trigger "
                       "WHERE tgrelid = 'public.catalog_productcategoryassignment'::regclass AND NOT tgisinternal")
        for expected in ("catalog_product_category_assignment_insert_guard",):
            self.assertIn(expected, names)

    # ---- G-25 / TRG-06d: NOT NULL columns without default on catalog_product ----
    def test_product_required_columns_without_default(self):
        rows = self.q("SELECT attname||'|'||attnotnull::int||'|'||(atthasdef OR attidentity <> '')::int FROM pg_attribute "
                      "WHERE attrelid = 'public.catalog_product'::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attname COLLATE \"C\"")
        cols = {r.split("|")[0]: (r.split("|")[1], r.split("|")[2]) for r in rows.splitlines()}
        required = sorted(c for c, (nn, dflt) in cols.items() if nn == "1" and dflt == "0")
        self.assertEqual(required, ["created_at", "lifecycle_status"], cols)
        self.assertEqual(sorted(cols), sorted([
            "category_id", "created_at", "created_by_id", "current_published_revision_id", "id",
            "lifecycle_changed_at", "lifecycle_changed_by_id", "lifecycle_status"]), cols)
        self.assertEqual(cols["id"][1], "1", "id must come from an identity/default")

    # ---- the explicit-column INSERT contract, after the Installer ----
    def test_explicit_column_product_insert_creates_exactly_one_initial_history_row(self):
        user_id, category_id = self.probe_seed()
        self.install()
        ins = PRODUCT_INSERT.format(cat=category_id, usr=user_id)
        proc = script(self.db, f"BEGIN;\n{ins}\nSELECT count(*) FROM public.catalog_productcategoryassignment "
                               "WHERE assignment_type = 'INITIAL' AND product_id = (SELECT max(id) FROM public.catalog_product);\nROLLBACK;\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "1")
        # nothing persisted
        self.assertEqual(self.q("SELECT count(*) FROM public.catalog_product"), "0")

    def test_omitting_required_columns_is_rejected_by_the_database(self):
        user_id, category_id = self.probe_seed()
        no_created = ("INSERT INTO public.catalog_product (category_id, created_by_id, lifecycle_status) "
                      f"VALUES ({category_id}, {user_id}, 'ACTIVE');")
        no_status = ("INSERT INTO public.catalog_product (category_id, created_by_id, created_at) "
                     f"VALUES ({category_id}, {user_id}, now());")
        retired_without_ts = ("INSERT INTO public.catalog_product (category_id, created_at, lifecycle_status) "
                              f"VALUES ({category_id}, now(), 'RETIRED');")
        no_category = "INSERT INTO public.catalog_product (created_at, lifecycle_status) VALUES (now(), 'ACTIVE');"
        for stmt, needle in ((no_created, "created_at"), (no_status, "lifecycle_status"),
                             # the BEFORE INSERT lifecycle guard (0029) fires before the CHECK constraint is evaluated
                             (retired_without_ts, "Catalog identities must be created ACTIVE without lifecycle metadata"),
                             (no_category, "catalog_product_category_required")):
            proc = script(self.db, f"BEGIN;\n{stmt}\nROLLBACK;\n")
            self.assertNotEqual(proc.returncode, 0, stmt)
            self.assertIn(needle, proc.stderr, stmt)
        self.assertEqual(self.q("SELECT count(*) FROM public.catalog_product"), "0")

    # ---- a least-privilege INSERT-only identity (what the future verifier owner needs; frozen 4.4) ----
    def test_insert_only_identity_needs_the_definer_trigger_and_nothing_else(self):
        user_id, category_id = self.probe_seed()
        self.sql("DROP ROLE IF EXISTS zz_contract_inserter")
        self.sql("CREATE ROLE zz_contract_inserter NOLOGIN")
        self.addCleanup(lambda: (h.sh(f'REASSIGN OWNED BY zz_contract_inserter TO postgres', self.db, check=False),
                                 h.sh("DROP OWNED BY zz_contract_inserter", self.db, check=False),
                                 h.sh("DROP ROLE IF EXISTS zz_contract_inserter", check=False)))
        self.sql("GRANT USAGE ON SCHEMA public TO zz_contract_inserter; "
                 "GRANT INSERT ON public.catalog_product TO zz_contract_inserter")
        seq = self.q("SELECT pg_get_serial_sequence('public.catalog_product', 'id')")
        self.assertTrue(seq, "catalog_product.id must be backed by a sequence")
        self.sql(f"GRANT USAGE ON SEQUENCE {seq} TO zz_contract_inserter")
        ins = PRODUCT_INSERT.format(cat=category_id, usr=user_id)
        body = (f"BEGIN;\nSET LOCAL ROLE zz_contract_inserter;\n{ins}\nRESET ROLE;\n"
                "SELECT count(*) FROM public.catalog_productcategoryassignment WHERE assignment_type = 'INITIAL';\nROLLBACK;\n")
        before = script(self.db, body)
        self.assertNotEqual(before.returncode, 0, "before installation the INVOKER trigger must fail at the history boundary")
        self.assertIn("catalogproductcategoryassignment", before.stderr.replace("_", ""))
        self.install()
        after = script(self.db, body)
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertEqual(after.stdout.strip(), "1")
        # still no direct right on the history table
        self.assertEqual(self.q("SELECT has_table_privilege('zz_contract_inserter', 'public.catalog_productcategoryassignment', 'INSERT')"), "f")

    # ---- G-11 / ROLE-10: FOR UPDATE / FOR SHARE need a column UPDATE grant ----
    def test_row_locks_on_authority_tables_need_column_update_privilege(self):
        self.sql("DROP ROLE IF EXISTS zz_contract_locker")
        self.sql("CREATE ROLE zz_contract_locker NOLOGIN")
        self.addCleanup(lambda: (h.sh("DROP OWNED BY zz_contract_locker", self.db, check=False),
                                 h.sh("DROP ROLE IF EXISTS zz_contract_locker", check=False)))
        self.sql("GRANT USAGE ON SCHEMA public TO zz_contract_locker; "
                 "GRANT SELECT ON public.catalog_catalogroleassignment TO zz_contract_locker")
        lock = ("BEGIN; SET LOCAL ROLE zz_contract_locker; "
                "SELECT id FROM public.catalog_catalogroleassignment ORDER BY id FOR {mode}; ROLLBACK;")
        for mode in ("SHARE", "UPDATE"):
            proc = script(self.db, lock.format(mode=mode))
            self.assertNotEqual(proc.returncode, 0, mode)
            self.assertIn("permission denied", proc.stderr)
        self.sql("GRANT UPDATE (is_active) ON public.catalog_catalogroleassignment TO zz_contract_locker")
        for mode in ("SHARE", "UPDATE"):
            proc = script(self.db, lock.format(mode=mode))
            self.assertEqual(proc.returncode, 0, proc.stderr)

    # ---- authority schema the consume function will read (frozen 2/4.4) ----
    def test_authority_schema_contract(self):
        def cols(table):
            return set(self.q(f"SELECT attname FROM pg_attribute WHERE attrelid = 'public.{table}'::regclass "
                              "AND attnum > 0 AND NOT attisdropped").splitlines())
        self.assertLessEqual({"id", "scope_type", "category_id", "product_id"}, cols("catalog_catalogscope"))
        self.assertLessEqual({"id", "user_id", "role", "scope_id", "is_active", "revoked_at", "revoked_by_id"},
                             cols("catalog_catalogroleassignment"))
        self.assertLessEqual({"id", "role", "permission_id"}, cols("catalog_catalogrolepermission"))
        self.assertLessEqual({"id", "code"}, cols("catalog_catalogpermission"))
        self.assertLessEqual({"id", "is_active"}, cols("accounts_user"))
        names = set(self.q("SELECT conname FROM pg_constraint WHERE conrelid IN ('public.catalog_catalogscope'::regclass, "
                           "'public.catalog_catalogroleassignment'::regclass, 'public.catalog_catalogrolepermission'::regclass)").splitlines())
        for expected in ("catalog_scope_shape_valid", "catalog_role_assignment_revocation_consistent", "catalog_role_permission_uniq"):
            self.assertIn(expected, names)
        self.assertEqual(self.q("SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' AND indexname IN "
                                "('catalog_user_role_scope_uniq', 'catalog_global_scope_uniq', 'catalog_category_scope_uniq')"), "3")
        self.assertEqual(self.q("SELECT count(*) FROM public.catalog_catalogpermission WHERE code = 'catalog.edit_draft'"), "1")
        self.assertGreaterEqual(int(self.q(
            "SELECT count(*) FROM public.catalog_catalogrolepermission rp JOIN public.catalog_catalogpermission p ON p.id = rp.permission_id "
            "WHERE p.code = 'catalog.edit_draft'")), 1)

    # ---- explicit statement of what is still MISSING (must be updated by the step that adds each object) ----
    def test_signed_command_objects_exist_after_stage_5(self):
        self.install()
        tables = self.q("SELECT string_agg(relname, ',' ORDER BY relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'catalog_security' AND c.relkind IN ('r','p','v','m','f')")
        self.assertEqual(tables, "command_ledger,command_outcomes,installer_state,key_audit_log,nonce_ledger,public_keys")
        funcs = self.q("SELECT string_agg(proname, ',' ORDER BY proname) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                       "WHERE n.nspname = 'catalog_security'")
        self.assertEqual(funcs, "append_only_guard_fn,command_ledger_complete_fn,command_ledger_insert_guard_fn,compute_request_digest,consume_signed_command,ed25519_verify,"
                         "find_command,find_nonce,find_verification_key,installer_state_guard_fn,key_is_eligible,key_registry_insert_guard_fn,lock_and_select_authority,"
                         "lock_command_and_nonce,parse_envelope,public_keys_audit_pairing_fn,public_keys_guard_fn,record_command_attempt,record_command_outcome,"
                         "register_public_key,transition_key_status,verify_and_parse")
        self.assertEqual(self.q("SELECT count(*) FROM pg_extension WHERE extname = 'pgsodium'"), "1")
        # the Runtime reaches the schema only to execute the single entry point
        self.assertEqual(self.q("SELECT has_schema_privilege('pinmarket_runtime', 'catalog_security', 'USAGE')"), "t")


if __name__ == "__main__":
    unittest.main()
