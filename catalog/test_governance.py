from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, close_old_connections, connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from queue import Queue
from threading import Barrier, Event, Thread
from unittest.mock import patch
import time

from catalog.models import (
    AttributeDefinition, AttributeDefinitionRevision, CategoryAttribute,
    CategoryRevision, CatalogPermission, CatalogRole, CatalogRoleAssignment,
    CatalogRolePermission, CatalogScope, Category, Product,
)
from catalog.models.governance import catalog_assignment_write, catalog_scope_write
from catalog.services.authorization import (
    _select_narrowest_permission_assignment,
    get_or_create_catalog_scope,
    grant_catalog_role,
    has_catalog_permission,
    require_catalog_permissions,
    revoke_catalog_role,
)
from catalog.test_helpers import ensure_test_catalog_permissions, publish_revision_for_test
from catalog.services.revisions import (
    create_attribute_definition,
    create_attribute_definition_revision,
    create_category_attribute,
)


User = get_user_model()


class CatalogPermissionScopeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.viewer = User.objects.create_user("09120000901", password="test-only")
        cls.editor = User.objects.create_user("09120000902", password="test-only")
        cls.other = User.objects.create_user("09120000903", password="test-only")
        cls.admin = User.objects.create_superuser("09120000904", password="test-only")
        cls.entity_admin = User.objects.create_user("09120000905", password="test-only")
        cls.category_a = Category.objects.create()
        cls.category_b = Category.objects.create()
        with catalog_scope_write():
            cls.global_scope = CatalogScope.objects.create(scope_type="GLOBAL")
            cls.category_scope = CatalogScope.objects.create(
                scope_type="CATEGORY", category=cls.category_a
            )
            cls.entity_scope = CatalogScope.objects.create(
                scope_type="ENTITY", category=cls.category_b
            )
        view = CatalogPermission.objects.get(code="catalog.view")
        edit = CatalogPermission.objects.get(code="catalog.edit_draft")
        with catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=cls.admin, role=CatalogRole.ADMIN, scope=cls.global_scope,
                created_by=cls.admin,
            )
            CatalogRoleAssignment.objects.create(
                user=cls.viewer, role=CatalogRole.VIEWER, scope=cls.global_scope
            )
            CatalogRoleAssignment.objects.create(
                user=cls.editor, role=CatalogRole.EDITOR, scope=cls.category_scope
            )
            CatalogRoleAssignment.objects.create(
                user=cls.other, role=CatalogRole.VIEWER, scope=cls.entity_scope
            )
        cls.entity_admin_assignment = grant_catalog_role(
            actor=cls.admin, user=cls.entity_admin, role=CatalogRole.ADMIN,
            scope=cls.entity_scope,
        )
        cls.view_permission = view
        cls.edit_permission = edit

    def test_role_bundle_is_permission_data_not_role_shortcut(self):
        self.assertTrue(CatalogRolePermission.objects.filter(
            role=CatalogRole.VIEWER, permission=self.view_permission
        ).exists())
        self.assertFalse(CatalogRolePermission.objects.filter(
            role=CatalogRole.VIEWER, permission=self.edit_permission
        ).exists())
        self.assertTrue(CatalogRolePermission.objects.filter(
            role=CatalogRole.EDITOR, permission=self.edit_permission
        ).exists())

    def test_global_scope_grants_only_permissions_in_role_bundle(self):
        self.assertTrue(has_catalog_permission(
            self.viewer, "catalog.view", obj=self.category_b
        ))
        self.assertFalse(has_catalog_permission(
            self.viewer, "catalog.edit_draft", obj=self.category_b
        ))

    def test_category_scope_is_exact_and_does_not_expand_to_other_categories(self):
        self.assertTrue(has_catalog_permission(
            self.editor, "catalog.edit_draft", obj=self.category_a
        ))
        self.assertFalse(has_catalog_permission(
            self.editor, "catalog.edit_draft", obj=self.category_b
        ))

    def test_entity_scope_is_exact_and_does_not_grant_category_scope(self):
        self.assertTrue(has_catalog_permission(
            self.other, "catalog.view", obj=self.category_b
        ))
        self.assertFalse(has_catalog_permission(
            self.other, "catalog.view", obj=self.category_a
        ))

    def test_permission_selection_prefers_narrowest_scope_then_assignment_pk(self):
        with catalog_scope_write():
            entity_scope = CatalogScope.objects.create(
                scope_type="ENTITY", category=self.category_a
            )
        with catalog_assignment_write():
            global_assignment = CatalogRoleAssignment.objects.create(
                user=self.editor, role=CatalogRole.EDITOR, scope=self.global_scope
            )
            entity_editor_assignment = CatalogRoleAssignment.objects.create(
                user=self.editor, role=CatalogRole.EDITOR, scope=entity_scope
            )
            CatalogRoleAssignment.objects.create(
                user=self.editor, role=CatalogRole.ADMIN, scope=entity_scope
            )

        permission_roles = {
            "catalog.edit_draft": {CatalogRole.EDITOR, CatalogRole.ADMIN}
        }
        candidates = list(
            CatalogRoleAssignment.objects.filter(
                user=self.editor, role__in=permission_roles["catalog.edit_draft"]
            ).select_related("scope").order_by("pk")
        )
        selected = _select_narrowest_permission_assignment(
            candidates, "catalog.edit_draft", self.category_a, permission_roles
        )
        self.assertIsNotNone(selected)
        self.assertEqual(selected.scope_id, entity_scope.pk)
        self.assertEqual(selected.role, CatalogRole.EDITOR)
        self.assertLess(global_assignment.pk, entity_editor_assignment.pk)
        self.assertTrue(has_catalog_permission(
            self.editor, "catalog.edit_draft", obj=self.category_a, lock=True
        ))

    def test_inactive_assignment_and_unknown_permission_fail_closed(self):
        assignment = CatalogRoleAssignment.objects.get(user=self.viewer)
        revoke_catalog_role(actor=self.admin, assignment=assignment)
        self.assertFalse(has_catalog_permission(
            self.viewer, "catalog.view", obj=self.category_a
        ))
        self.assertFalse(has_catalog_permission(
            self.editor, "catalog.not_registered", obj=self.category_a
        ))

    def test_anonymous_and_unknown_object_fail_closed(self):
        from django.contrib.auth.models import AnonymousUser
        self.assertFalse(has_catalog_permission(
            AnonymousUser(), "catalog.view", obj=self.category_a
        ))
        self.assertFalse(has_catalog_permission(
            self.viewer, "catalog.view", obj=object()
        ))

    def test_global_permission_without_object_requires_global_scope(self):
        self.assertTrue(has_catalog_permission(
            self.viewer, "catalog.view"
        ))
        self.assertFalse(has_catalog_permission(
            self.editor, "catalog.view"
        ))

    def test_scope_model_rejects_missing_or_multiple_targets(self):
        with catalog_scope_write():
            with self.assertRaises(ValidationError):
                CatalogScope.objects.create(scope_type="ENTITY")
            with self.assertRaises(ValidationError):
                CatalogScope.objects.create(
                    scope_type="ENTITY", category=self.category_a, product_id=999999
                )

    def test_database_rejects_malformed_scope_insert(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CatalogScope.objects.bulk_create([
                    CatalogScope(scope_type="ENTITY")
                ])
    def test_database_rejects_scope_mutation(self):
        from django.db import DatabaseError, connection
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogscope SET scope_type = %s WHERE id = %s",
                        ["ENTITY", self.global_scope.pk],
                    )

    def test_database_rejects_role_assignment_identity_mutation_and_delete(self):
        from django.db import DatabaseError, connection
        assignment = CatalogRoleAssignment.objects.get(user=self.viewer)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogroleassignment SET role = %s WHERE id = %s",
                        [CatalogRole.ADMIN, assignment.pk],
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM catalog_catalogroleassignment WHERE id = %s",
                        [assignment.pk],
                    )
    def test_database_rejects_role_assignment_insert_outside_governed_boundary(self):
        from django.db import DatabaseError, connection
        if connection.vendor != "postgresql":
            self.skipTest("The insert guard is PostgreSQL-specific.")
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                CatalogRoleAssignment.objects.bulk_create([
                    CatalogRoleAssignment(
                        user=self.other,
                        role=CatalogRole.EDITOR,
                        scope=self.entity_scope,
                        created_by=self.admin,
                    )
                ])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO catalog_catalogroleassignment "
                        "(user_id, role, scope_id, is_active, created_at, created_by_id, revoked_at, revoked_by_id) "
                        "VALUES (%s, %s, %s, TRUE, NOW(), %s, NULL, NULL)",
                        [self.other.pk, CatalogRole.EDITOR, self.entity_scope.pk, self.admin.pk],
                    )

    def test_database_freezes_permission_registry_and_role_bundles(self):
        from django.db import DatabaseError, connection
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_catalogpermission SET label = %s WHERE code = %s",
                        ["tampered", "catalog.view"],
                    )
        binding = CatalogRolePermission.objects.get(
            role=CatalogRole.VIEWER, permission=self.view_permission
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM catalog_catalogrolepermission WHERE id = %s",
                        [binding.pk],
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO catalog_catalogpermission (code, label, description) "
                        "VALUES (%s, %s, %s)",
                        ["catalog.forbidden_insert", "forbidden", ""],
                    )
        publish_permission = CatalogPermission.objects.get(code="catalog.publish")
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO catalog_catalogrolepermission (role, permission_id) "
                        "VALUES (%s, %s)",
                        [CatalogRole.EDITOR, publish_permission.pk],
                    )
    def test_role_grant_and_regrant_preserve_revoked_assignment_history(self):
        first = grant_catalog_role(
            actor=self.admin, user=self.other, role=CatalogRole.EDITOR,
            scope=self.entity_scope,
        )
        self.assertTrue(first.is_active)
        self.assertTrue(revoke_catalog_role(actor=self.admin, assignment=first))
        second = grant_catalog_role(
            actor=self.admin, user=self.other, role=CatalogRole.EDITOR,
            scope=self.entity_scope,
        )
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(
            CatalogRoleAssignment.objects.filter(
                user=self.other, role=CatalogRole.EDITOR, scope=self.entity_scope
            ).count(),
            2,
        )
        self.assertEqual(
            CatalogRoleAssignment.objects.filter(
                user=self.other, role=CatalogRole.EDITOR, scope=self.entity_scope,
                is_active=True,
            ).count(),
            1,
        )
        from catalog.models import CatalogAuditEvent, CatalogOutboxEvent
        self.assertEqual(CatalogAuditEvent.objects.filter(action="CATALOG_ROLE_GRANTED").count(), 3)
        self.assertEqual(CatalogAuditEvent.objects.filter(action="CATALOG_ROLE_REVOKED").count(), 1)
        self.assertEqual(CatalogOutboxEvent.objects.count(), 4)

    def test_role_grant_cannot_be_used_for_self_escalation(self):
        before_count = CatalogRoleAssignment.objects.filter(
            user=self.admin, role=CatalogRole.ADMIN, scope=self.global_scope,
            is_active=True,
        ).count()
        with self.assertRaises(PermissionDenied):
            grant_catalog_role(
                actor=self.admin, user=self.admin, role=CatalogRole.ADMIN,
                scope=self.global_scope,
            )
        self.assertEqual(
            CatalogRoleAssignment.objects.filter(
                user=self.admin, role=CatalogRole.ADMIN, scope=self.global_scope,
                is_active=True,
            ).count(),
            before_count,
        )

    def test_role_grant_rolls_back_assignment_when_audit_outbox_fails(self):
        from catalog.models import CatalogAuditEvent, CatalogOutboxEvent

        before_audit = CatalogAuditEvent.objects.count()
        before_outbox = CatalogOutboxEvent.objects.count()
        with patch(
            "catalog.services.audit.record_catalog_event",
            side_effect=RuntimeError("simulated audit/outbox failure"),
        ):
            with self.assertRaises(RuntimeError):
                grant_catalog_role(
                    actor=self.admin, user=self.other, role=CatalogRole.EDITOR,
                    scope=self.entity_scope,
                )
        self.assertFalse(CatalogRoleAssignment.objects.filter(
            user=self.other, role=CatalogRole.EDITOR, scope=self.entity_scope,
            is_active=True,
        ).exists())
        self.assertEqual(CatalogAuditEvent.objects.count(), before_audit)
        self.assertEqual(CatalogOutboxEvent.objects.count(), before_outbox)

    def test_role_revoke_rolls_back_assignment_when_audit_outbox_fails(self):
        from catalog.models import CatalogAuditEvent, CatalogOutboxEvent

        assignment = CatalogRoleAssignment.objects.get(user=self.viewer)
        before_audit = CatalogAuditEvent.objects.count()
        before_outbox = CatalogOutboxEvent.objects.count()
        with patch(
            "catalog.services.audit.record_catalog_event",
            side_effect=RuntimeError("simulated audit/outbox failure"),
        ):
            with self.assertRaises(RuntimeError):
                revoke_catalog_role(actor=self.admin, assignment=assignment)
        assignment.refresh_from_db()
        self.assertTrue(assignment.is_active)
        self.assertIsNone(assignment.revoked_at)
        self.assertIsNone(assignment.revoked_by_id)
        self.assertEqual(CatalogAuditEvent.objects.count(), before_audit)
        self.assertEqual(CatalogOutboxEvent.objects.count(), before_outbox)

    def test_role_grant_cannot_exceed_authority_permission_bundle(self):
        from catalog.services.authorization import _catalog_role_permission_codes

        def adversarial_permissions(role):
            actual = _catalog_role_permission_codes(role)
            if role == CatalogRole.ADMIN:
                return frozenset({"catalog.permission_manage"})
            if role == CatalogRole.VIEWER:
                return actual | {"catalog.sensitive"}
            return actual

        with patch(
            "catalog.services.authorization._catalog_role_permission_codes",
            side_effect=adversarial_permissions,
        ):
            with self.assertRaises(PermissionDenied):
                grant_catalog_role(
                    actor=self.admin, user=self.editor, role=CatalogRole.VIEWER,
                    scope=self.category_scope,
                )
        self.assertFalse(CatalogRoleAssignment.objects.filter(
            user=self.editor, role=CatalogRole.VIEWER, scope=self.category_scope,
            is_active=True,
        ).exists())

    def test_role_grant_requires_permission_management_in_scope(self):
        with self.assertRaises(PermissionDenied):
            grant_catalog_role(
                actor=self.viewer, user=self.other, role=CatalogRole.EDITOR,
                scope=self.entity_scope,
            )

    def test_last_global_catalog_admin_cannot_revoke_themselves(self):
        assignment = CatalogRoleAssignment.objects.get(
            user=self.admin, role=CatalogRole.ADMIN, scope=self.global_scope
        )
        with self.assertRaises(ValidationError):
            revoke_catalog_role(actor=self.admin, assignment=assignment)
    def test_scope_creation_requires_permission_management(self):
        scope, created = get_or_create_catalog_scope(
            actor=self.admin, scope_type="CATEGORY", target=self.category_b
        )
        self.assertTrue(created)
        self.assertEqual(scope.category_id, self.category_b.pk)
        from catalog.models import CatalogAuditEvent, CatalogOutboxEvent
        self.assertTrue(CatalogAuditEvent.objects.filter(action="CATALOG_SCOPE_CREATED").exists())
        self.assertTrue(CatalogOutboxEvent.objects.filter(event_type="catalog.governance.scope_created.v1").exists())
        with self.assertRaises(PermissionDenied):
            get_or_create_catalog_scope(
                actor=self.editor, scope_type="CATEGORY", target=self.category_b
            )
    def test_entity_scoped_admin_cannot_escalate_to_category_scope(self):
        with self.assertRaises(PermissionDenied):
            get_or_create_catalog_scope(
                actor=self.entity_admin, scope_type="CATEGORY", target=self.category_b
            )
        category_scope_b, _ = get_or_create_catalog_scope(
            actor=self.admin, scope_type="CATEGORY", target=self.category_b
        )
        with self.assertRaises(PermissionDenied):
            grant_catalog_role(
                actor=self.entity_admin, user=self.editor, role=CatalogRole.VIEWER,
                scope=category_scope_b,
            )


class CatalogBatchPermissionAssignmentLockOrderTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This lock-order regression requires PostgreSQL.")
        ensure_test_catalog_permissions()
        self.actor = User.objects.create_user("09120000931", password="test-only")
        self.category_a = Category.objects.create()
        self.category_b = Category.objects.create()
        with catalog_scope_write():
            self.scope_a = CatalogScope.objects.create(
                scope_type="CATEGORY", category=self.category_a
            )
            self.scope_b = CatalogScope.objects.create(
                scope_type="CATEGORY", category=self.category_b
            )
        with transaction.atomic(), catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.actor, role=CatalogRole.EDITOR, scope=self.scope_a
            )
            CatalogRoleAssignment.objects.create(
                user=self.actor, role=CatalogRole.EDITOR, scope=self.scope_b
            )

    def test_reversed_object_orders_lock_all_assignments_without_deadlock(self):
        barrier = Event()
        outcomes = Queue()
        actor_id = self.actor.pk
        category_ids = (self.category_a.pk, self.category_b.pk)

        def worker(order, name):
            close_old_connections()
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                actor = User.objects.get(pk=actor_id)
                categories = {
                    category.pk: category
                    for category in Category.objects.filter(pk__in=category_ids)
                }
                barrier.wait(timeout=10)
                with transaction.atomic():
                    require_catalog_permissions(
                        actor,
                        [
                            ("catalog.edit_draft", categories[order[0]]),
                            ("catalog.edit_draft", categories[order[1]]),
                        ],
                    )
                outcomes.put((name, "ok", None))
            except BaseException as exc:
                outcomes.put((name, "error", exc))
            finally:
                close_old_connections()

        first = Thread(
            target=worker,
            args=((self.category_a.pk, self.category_b.pk), "forward"),
            daemon=True,
        )
        second = Thread(
            target=worker,
            args=((self.category_b.pk, self.category_a.pk), "reverse"),
            daemon=True,
        )
        first.start()
        second.start()
        first.join(timeout=20)
        second.join(timeout=20)

        self.assertFalse(first.is_alive(), "Forward permission worker deadlocked.")
        self.assertFalse(second.is_alive(), "Reverse permission worker deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertEqual([item[1] for item in results].count("ok"), 2, results)



    def test_inactive_assignment_is_locked_and_re_resolved_after_concurrent_revocation(self):
        assignment = CatalogRoleAssignment.objects.get(
            user=self.actor, role=CatalogRole.EDITOR, scope=self.scope_a,
        )
        with catalog_scope_write():
            global_scope = CatalogScope.objects.create(scope_type="GLOBAL")
        with transaction.atomic(), catalog_assignment_write():
            global_assignment = CatalogRoleAssignment.objects.create(
                user=self.actor, role=CatalogRole.EDITOR, scope=global_scope,
            )

        assignment_locked = Event()
        allow_revocation_commit = Event()
        outcomes = Queue()
        worker_pid = Queue()
        observed_ranks = Queue()
        actor_id = self.actor.pk
        category_id = self.category_a.pk
        assignment_id = assignment.pk
        global_assignment_id = global_assignment.pk

        def revocation_worker():
            close_old_connections()
            try:
                with transaction.atomic(), catalog_assignment_write():
                    row = CatalogRoleAssignment.objects.select_for_update().get(
                        pk=assignment_id
                    )
                    row.revoke(actor=User.objects.get(pk=actor_id))
                    assignment_locked.set()
                    if not allow_revocation_commit.wait(timeout=15):
                        raise TimeoutError("Timed out committing Assignment revocation.")
                outcomes.put(("revoked", None))
            except BaseException as exc:
                outcomes.put(("revocation_error", exc))
            finally:
                close_old_connections()

        def authorization_worker():
            close_old_connections()
            try:
                worker_connection = connection
                with worker_connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    worker_pid.put(cursor.fetchone()[0])
                actor = User.objects.get(pk=actor_id)
                category = Category.objects.get(pk=category_id)
                from catalog.services import authorization as authorization_service
                original_rank = authorization_service._permission_assignment_rank

                def observe_rank(locked_assignment, permission_code, obj, permission_roles):
                    rank = original_rank(
                        locked_assignment, permission_code, obj, permission_roles
                    )
                    observed_ranks.put(
                        (locked_assignment.pk, locked_assignment.is_active, rank)
                    )
                    return rank

                with patch(
                    "catalog.services.authorization._permission_assignment_rank",
                    side_effect=observe_rank,
                ):
                    with transaction.atomic():
                        require_catalog_permissions(
                            actor, [("catalog.edit_draft", category)]
                        )
                outcomes.put(("authorized", None))
            except BaseException as exc:
                outcomes.put(("authorization_error", exc))
            finally:
                close_old_connections()

        revocation_thread = Thread(target=revocation_worker, daemon=True)
        authorization_thread = Thread(target=authorization_worker, daemon=True)
        revocation_thread.start()
        try:
            self.assertTrue(
                assignment_locked.wait(timeout=10),
                "Revocation worker did not lock the active Assignment.",
            )
            authorization_thread.start()
            pid = worker_pid.get(timeout=10)
            waiting_on_assignment = False
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT wait_event_type, query
                          FROM pg_stat_activity
                         WHERE pid = %s
                        """,
                        [pid],
                    )
                    row = cursor.fetchone()
                if (
                    row
                    and row[0] == "Lock"
                    and "catalog_catalogroleassignment" in row[1]
                ):
                    waiting_on_assignment = True
                    break
                time.sleep(0.05)
            self.assertTrue(
                waiting_on_assignment,
                "Authorization did not wait for the locked Assignment candidate.",
            )
        finally:
            allow_revocation_commit.set()

        revocation_thread.join(timeout=20)
        authorization_thread.join(timeout=20)
        self.assertFalse(revocation_thread.is_alive(), "Revocation worker did not finish.")
        self.assertFalse(authorization_thread.is_alive(), "Authorization worker did not finish.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "revoked" for kind, _ in results), results)
        self.assertTrue(any(kind == "authorized" for kind, _ in results), results)
        rank_rows = []
        while not observed_ranks.empty():
            rank_rows.append(observed_ranks.get_nowait())
        self.assertIn(
            (assignment_id, False, None),
            rank_rows,
            f"The locked Assignment was not re-resolved after revocation: {rank_rows}",
        )
        self.assertIn(
            (global_assignment_id, True, 3),
            rank_rows,
            f"The active global fallback was not evaluated: {rank_rows}",
        )


class CatalogScopeAssignmentLockOrderTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This lock-order regression requires PostgreSQL.")
        ensure_test_catalog_permissions()
        self.admin = User.objects.create_user("09120000911", password="test-only")
        self.target_user = User.objects.create_user("09120000912", password="test-only")
        self.category = Category.objects.create()
        with catalog_scope_write():
            self.global_scope = CatalogScope.objects.create(scope_type="GLOBAL")
            self.category_scope = CatalogScope.objects.create(
                scope_type="CATEGORY", category=self.category
            )
        with transaction.atomic(), catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.admin, role=CatalogRole.ADMIN, scope=self.global_scope
            )

    def _assert_unique_index_wait(self, *, table_name, insert, count_rows):
        first_inserted = Event()
        release_first = Event()
        second_pid = Queue()
        outcomes = Queue()

        def first_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    insert()
                    first_inserted.set()
                    if not release_first.wait(timeout=15):
                        raise TimeoutError("Timed out releasing the first unique-index insert.")
                outcomes.put(("first_committed", None))
            except BaseException as exc:
                outcomes.put(("first_error", exc))
            finally:
                close_old_connections()

        def second_worker():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    second_pid.put(cursor.fetchone()[0])
                if not first_inserted.wait(timeout=10):
                    raise TimeoutError("The first unique-index insert did not start.")
                try:
                    with transaction.atomic():
                        insert()
                except IntegrityError:
                    outcomes.put(("second_rejected", None))
                else:
                    outcomes.put(("second_created", None))
            except BaseException as exc:
                outcomes.put(("second_error", exc))
            finally:
                close_old_connections()

        first_thread = Thread(target=first_worker, daemon=True)
        second_thread = Thread(target=second_worker, daemon=True)
        first_thread.start()
        try:
            self.assertTrue(first_inserted.wait(timeout=10), "First unique-index insert did not start.")
            second_thread.start()
            pid = second_pid.get(timeout=5)
            deadline = time.monotonic() + 8
            waiting_on_unique_index = False
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT wait_event_type, query
                          FROM pg_stat_activity
                         WHERE pid = %s
                        """,
                        [pid],
                    )
                    row = cursor.fetchone()
                if row and row[0] == "Lock" and table_name in row[1]:
                    waiting_on_unique_index = True
                    break
                time.sleep(0.05)
            self.assertTrue(
                waiting_on_unique_index,
                f"Second insert did not wait on the conflicting unique-index entry for {table_name}.",
            )
        finally:
            release_first.set()

        first_thread.join(timeout=20)
        second_thread.join(timeout=20)
        self.assertFalse(first_thread.is_alive(), "First unique-index transaction did not finish.")
        self.assertFalse(second_thread.is_alive(), "Second unique-index transaction did not finish.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertIn(("first_committed", None), results)
        self.assertIn(("second_rejected", None), results)
        self.assertEqual(count_rows(), 1)

    def test_existing_scope_lookup_locks_scope_before_actor_assignment(self):
        scope_locked = Event()
        scope_lookup_started = Event()
        allow_grant = Event()
        worker_pid = Queue()
        outcomes = Queue()
        admin_id = self.admin.pk
        target_user_id = self.target_user.pk
        category_id = self.category.pk
        scope_id = self.category_scope.pk

        def grant_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=admin_id)
                target = User.objects.get(pk=target_user_id)
                scope = CatalogScope.objects.get(pk=scope_id)
                with transaction.atomic():
                    CatalogScope.objects.select_for_update().get(pk=scope_id)
                    scope_locked.set()
                    if not scope_lookup_started.wait(timeout=15):
                        raise TimeoutError("Scope lookup worker did not start.")
                    if not allow_grant.wait(timeout=15):
                        raise TimeoutError("Timed out waiting to continue the grant.")
                    assignment = grant_catalog_role(
                        actor=actor, user=target, role=CatalogRole.EDITOR, scope=scope
                    )
                outcomes.put(("grant", assignment.pk))
            except BaseException as exc:
                outcomes.put(("grant_error", exc))
            finally:
                close_old_connections()

        def scope_lookup_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=admin_id)
                worker_connection = connections["default"]
                worker_connection.ensure_connection()
                with worker_connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    worker_pid.put(cursor.fetchone()[0])
                scope_lookup_started.set()
                result = get_or_create_catalog_scope(
                    actor=actor,
                    scope_type="CATEGORY",
                    target=Category.objects.get(pk=category_id),
                )
                outcomes.put(("scope", result[1]))
            except BaseException as exc:
                outcomes.put(("scope_error", exc))
                scope_lookup_started.set()
            finally:
                close_old_connections()

        grant_thread = Thread(target=grant_worker, daemon=True)
        scope_thread = Thread(target=scope_lookup_worker, daemon=True)
        grant_thread.start()
        try:
            self.assertTrue(scope_locked.wait(timeout=10), "Grant worker did not lock the scope.")
            scope_thread.start()
            self.assertTrue(scope_lookup_started.wait(timeout=10), "Scope lookup did not start.")
            pid = worker_pid.get(timeout=5)
            deadline = time.monotonic() + 10
            waiting_on_lock = False
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [pid]
                    )
                    row = cursor.fetchone()
                if row and row[0] == "Lock":
                    waiting_on_lock = True
                    break
                time.sleep(0.05)
            self.assertTrue(
                waiting_on_lock,
                "Scope lookup did not block on the scope row held by the grant transaction.",
            )
        finally:
            allow_grant.set()

        grant_thread.join(timeout=20)
        scope_thread.join(timeout=20)
        self.assertFalse(grant_thread.is_alive(), "Grant worker did not finish.")
        self.assertFalse(scope_thread.is_alive(), "Scope lookup worker did not finish.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "grant" for kind, _ in results), results)
        self.assertTrue(any(kind == "scope" for kind, _ in results), results)
        self.assertEqual(
            CatalogRoleAssignment.objects.filter(
                user=self.target_user, role=CatalogRole.EDITOR,
                scope=self.category_scope, is_active=True,
            ).count(),
            1,
        )


    def test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup(self):
        from catalog.models import CatalogAuditEvent, CatalogOutboxEvent
        lookup_actor = User.objects.create_user("09120000914", password="test-only")
        with transaction.atomic(), catalog_assignment_write():
            authority_assignment = CatalogRoleAssignment.objects.create(
                user=lookup_actor,
                role=CatalogRole.ADMIN,
                scope=self.category_scope,
            )

        category_id = self.category.pk
        scope_id = self.category_scope.pk
        assignment_id = authority_assignment.pk
        revoker_id = self.admin.pk
        lookup_actor_id = lookup_actor.pk
        scope_lock_acquired = Event()
        allow_revocation_to_commit = Event()
        lookup_started = Event()
        lookup_pid = Queue()
        outcomes = Queue()
        from catalog.services import authorization as authorization_service
        original_lock_authority = authorization_service._lock_authority_and_target_assignments

        def pause_after_scope_lock(actor, scope, target_assignment_id):
            scope_lock_acquired.set()
            if not allow_revocation_to_commit.wait(timeout=15):
                raise TimeoutError("Timed out releasing the Scope lock held by revocation.")
            return original_lock_authority(actor, scope, target_assignment_id)

        def revocation_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=revoker_id)
                assignment = CatalogRoleAssignment.objects.get(pk=assignment_id)
                with patch(
                    "catalog.services.authorization._lock_authority_and_target_assignments",
                    side_effect=pause_after_scope_lock,
                ):
                    revoked = revoke_catalog_role(actor=actor, assignment=assignment)
                outcomes.put(("revoked", revoked))
            except BaseException as exc:
                outcomes.put(("revoke_error", exc))
            finally:
                close_old_connections()

        def existing_scope_lookup_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=lookup_actor_id)
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    lookup_pid.put(cursor.fetchone()[0])
                lookup_started.set()
                scope, created = get_or_create_catalog_scope(
                    actor=actor,
                    scope_type="CATEGORY",
                    target=Category.objects.get(pk=category_id),
                )
                outcomes.put(("lookup_returned", (scope.pk, created)))
            except PermissionDenied:
                outcomes.put(("lookup_denied", None))
            except BaseException as exc:
                outcomes.put(("lookup_error", exc))
            finally:
                close_old_connections()

        audit_scope_events_before = CatalogAuditEvent.objects.filter(
            action="CATALOG_SCOPE_CREATED"
        ).count()
        outbox_scope_events_before = CatalogOutboxEvent.objects.filter(
            event_type="catalog.governance.scope_created.v1"
        ).count()
        revoke_thread = Thread(target=revocation_worker, daemon=True)
        lookup_thread = Thread(target=existing_scope_lookup_worker, daemon=True)
        revoke_thread.start()
        try:
            self.assertTrue(
                scope_lock_acquired.wait(timeout=10),
                "Revocation did not acquire the existing Scope lock.",
            )
            lookup_thread.start()
            self.assertTrue(lookup_started.wait(timeout=10), "Existing Scope lookup did not start.")
            pid = lookup_pid.get(timeout=5)
            deadline = time.monotonic() + 8
            waiting_on_scope = False
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT wait_event_type, query
                          FROM pg_stat_activity
                         WHERE pid = %s
                        """,
                        [pid],
                    )
                    row = cursor.fetchone()
                if (
                    row
                    and row[0] == "Lock"
                    and "catalog_catalogscope" in row[1]
                ):
                    waiting_on_scope = True
                    break
                time.sleep(0.05)
            self.assertTrue(
                waiting_on_scope,
                "Existing Scope lookup did not wait on the Scope row held by revocation.",
            )
        finally:
            allow_revocation_to_commit.set()

        revoke_thread.join(timeout=20)
        if lookup_thread.ident is not None:
            lookup_thread.join(timeout=20)
        self.assertFalse(revoke_thread.is_alive(), "Scope authority revocation did not finish.")
        self.assertFalse(lookup_thread.is_alive(), "Existing Scope lookup deadlocked.")

        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertIn(("revoked", True), results)
        self.assertIn(("lookup_denied", None), results)
        self.assertFalse(
            CatalogRoleAssignment.objects.get(pk=assignment_id).is_active,
            "The lookup actor's catalog.permission_manage Assignment remained active.",
        )
        self.assertEqual(
            CatalogScope.objects.filter(pk=scope_id, scope_type="CATEGORY").count(),
            1,
        )
        self.assertEqual(
            CatalogAuditEvent.objects.filter(action="CATALOG_SCOPE_CREATED").count(),
            audit_scope_events_before,
        )
        self.assertEqual(
            CatalogOutboxEvent.objects.filter(
                event_type="catalog.governance.scope_created.v1"
            ).count(),
            outbox_scope_events_before,
        )

    def test_scope_creation_waits_for_category_identity_before_authority(self):
        target_category = Category.objects.create()
        target_product = Product.objects.create(
            category=target_category, created_by=self.admin
        )
        category_id = target_category.pk
        product_id = target_product.pk
        actor_id = self.admin.pk
        category_locked = Event()
        allow_category_commit = Event()
        create_started = Event()
        worker_pid = Queue()
        outcomes = Queue()

        def category_lock_worker():
            close_old_connections()
            try:
                with transaction.atomic():
                    Category.objects.select_for_update().get(pk=category_id)
                    category_locked.set()
                    if not allow_category_commit.wait(timeout=15):
                        raise TimeoutError("Timed out releasing the target Category lock.")
                outcomes.put(("category_lock", None))
            except BaseException as exc:
                outcomes.put(("category_lock_error", exc))
            finally:
                close_old_connections()

        def scope_create_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=actor_id)
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    worker_pid.put(cursor.fetchone()[0])
                create_started.set()
                scope, created = get_or_create_catalog_scope(
                    actor=actor,
                    scope_type="ENTITY",
                    target=Product.objects.get(pk=product_id),
                )
                outcomes.put(("scope_created" if created else "scope_existing", scope.pk))
            except BaseException as exc:
                outcomes.put(("scope_error", exc))
            finally:
                close_old_connections()

        lock_thread = Thread(target=category_lock_worker, daemon=True)
        create_thread = Thread(target=scope_create_worker, daemon=True)
        lock_thread.start()
        try:
            self.assertTrue(
                category_locked.wait(timeout=10),
                "The Category lock worker did not acquire the target identity.",
            )
            create_thread.start()
            self.assertTrue(create_started.wait(timeout=10), "Scope creator did not start.")
            pid = worker_pid.get(timeout=5)
            deadline = time.monotonic() + 8
            waiting_on_category = False
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT wait_event_type, query
                          FROM pg_stat_activity
                         WHERE pid = %s
                        """,
                        [pid],
                    )
                    row = cursor.fetchone()
                if (
                    row
                    and row[0] == "Lock"
                    and "catalog_category" in row[1]
                ):
                    waiting_on_category = True
                    break
                time.sleep(0.05)
            self.assertTrue(
                waiting_on_category,
                "Scope creation did not acquire the target Category before authority/Scope work.",
            )
        finally:
            allow_category_commit.set()

        lock_thread.join(timeout=20)
        create_thread.join(timeout=20)
        self.assertFalse(lock_thread.is_alive(), "Category lock worker did not finish.")
        self.assertFalse(create_thread.is_alive(), "Scope creator deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(any(kind == "category_lock" for kind, _ in results), results)
        self.assertTrue(any(kind == "scope_created" for kind, _ in results), results)
        self.assertEqual(
            CatalogScope.objects.filter(
                scope_type="ENTITY", product_id=product_id
            ).count(),
            1,
        )


    def test_scope_creation_loser_is_denied_after_authority_revocation(self):
        from catalog.models import CatalogAuditEvent, CatalogOutboxEvent

        winner = User.objects.create_user("09120000915", password="test-only")
        loser = User.objects.create_user("09120000916", password="test-only")
        with transaction.atomic(), catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=winner, role=CatalogRole.ADMIN, scope=self.global_scope
            )
            loser_assignment = CatalogRoleAssignment.objects.create(
                user=loser, role=CatalogRole.ADMIN, scope=self.global_scope
            )

        target_category = Category.objects.create()
        category_id = target_category.pk
        winner_id = winner.pk
        loser_id = loser.pk
        loser_assignment_id = loser_assignment.pk
        revoker_id = self.admin.pk
        winner_category_locked = Event()
        allow_winner_commit = Event()
        loser_lookup_started = Event()
        loser_pid = Queue()
        revocation_finished = Event()
        outcomes = Queue()

        def winner_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=winner_id)
                target = Category.objects.get(pk=category_id)
                with transaction.atomic():
                    Category.objects.select_for_update().get(pk=category_id)
                    winner_category_locked.set()
                    scope, created = get_or_create_catalog_scope(
                        actor=actor,
                        scope_type="CATEGORY",
                        target=target,
                    )
                    outcomes.put(("winner_created", (scope.pk, created)))
                    if not allow_winner_commit.wait(timeout=20):
                        raise TimeoutError("Timed out releasing the winning Scope transaction.")
                outcomes.put(("winner_committed", scope.pk))
            except BaseException as exc:
                outcomes.put(("winner_error", exc))
            finally:
                close_old_connections()

        def loser_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=loser_id)
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '12s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    loser_pid.put(cursor.fetchone()[0])
                loser_lookup_started.set()
                scope, created = get_or_create_catalog_scope(
                    actor=actor,
                    scope_type="CATEGORY",
                    target=Category.objects.get(pk=category_id),
                )
                outcomes.put(("loser_returned", (scope.pk, created)))
            except PermissionDenied:
                outcomes.put(("loser_denied", None))
            except BaseException as exc:
                outcomes.put(("loser_error", exc))
            finally:
                close_old_connections()

        def revoke_loser_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=revoker_id)
                assignment = CatalogRoleAssignment.objects.get(pk=loser_assignment_id)
                revoked = revoke_catalog_role(actor=actor, assignment=assignment)
                outcomes.put(("loser_authority_revoked", revoked))
            except BaseException as exc:
                outcomes.put(("revocation_error", exc))
            finally:
                revocation_finished.set()
                close_old_connections()

        audit_scope_events_before = CatalogAuditEvent.objects.filter(
            action="CATALOG_SCOPE_CREATED"
        ).count()
        outbox_scope_events_before = CatalogOutboxEvent.objects.filter(
            event_type="catalog.governance.scope_created.v1"
        ).count()
        winner_thread = Thread(target=winner_worker, daemon=True)
        loser_thread = Thread(target=loser_worker, daemon=True)
        revoke_thread = Thread(target=revoke_loser_worker, daemon=True)

        winner_thread.start()
        try:
            self.assertTrue(
                winner_category_locked.wait(timeout=10),
                "Winning Scope creator did not lock the target Category.",
            )
            loser_thread.start()
            self.assertTrue(loser_lookup_started.wait(timeout=10), "Losing Scope lookup did not start.")
            pid = loser_pid.get(timeout=5)
            deadline = time.monotonic() + 10
            waiting_on_category = False
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT wait_event_type, query
                          FROM pg_stat_activity
                         WHERE pid = %s
                        """,
                        [pid],
                    )
                    row = cursor.fetchone()
                if (
                    row
                    and row[0] == "Lock"
                    and "catalog_category" in row[1]
                ):
                    waiting_on_category = True
                    break
                time.sleep(0.05)
            self.assertTrue(
                waiting_on_category,
                "Losing Scope creator did not wait on the target Category identity.",
            )

            revoke_thread.start()
            self.assertTrue(
                revocation_finished.wait(timeout=10),
                "Revocation of the losing actor's management Assignment did not finish.",
            )
        finally:
            allow_winner_commit.set()

        winner_thread.join(timeout=25)
        if loser_thread.ident is not None:
            loser_thread.join(timeout=25)
        if revoke_thread.ident is not None:
            revoke_thread.join(timeout=25)
        self.assertFalse(winner_thread.is_alive(), "Winning Scope creator did not finish.")
        self.assertFalse(loser_thread.is_alive(), "Losing Scope creator deadlocked.")
        self.assertFalse(revoke_thread.is_alive(), "Loser authority revocation did not finish.")

        results = []
        while not outcomes.empty():
            results.append(outcomes.get_nowait())
        self.assertIn(("winner_created", (CatalogScope.objects.get(
            scope_type="CATEGORY", category_id=category_id
        ).pk, True)), results)
        self.assertIn(("winner_committed", CatalogScope.objects.get(
            scope_type="CATEGORY", category_id=category_id
        ).pk), results)
        self.assertIn(("loser_authority_revoked", True), results)
        self.assertIn(("loser_denied", None), results)
        self.assertFalse(
            CatalogRoleAssignment.objects.get(pk=loser_assignment_id).is_active,
            "The losing actor's GLOBAL catalog.permission_manage Assignment remained active.",
        )
        self.assertEqual(
            CatalogScope.objects.filter(
                scope_type="CATEGORY", category_id=category_id
            ).count(),
            1,
        )
        self.assertEqual(
            CatalogAuditEvent.objects.filter(action="CATALOG_SCOPE_CREATED").count(),
            audit_scope_events_before + 1,
        )
        self.assertEqual(
            CatalogOutboxEvent.objects.filter(
                event_type="catalog.governance.scope_created.v1"
            ).count(),
            outbox_scope_events_before + 1,
        )

    def test_concurrent_same_category_scope_creation_is_idempotent(self):
        second_admin = User.objects.create_user("09120000913", password="test-only")
        with transaction.atomic(), catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=second_admin, role=CatalogRole.ADMIN, scope=self.global_scope
            )

        target_category = Category.objects.create()
        category_id = target_category.pk
        actor_ids = (self.admin.pk, second_admin.pk)
        barrier = Barrier(2)
        outcomes = Queue()

        def create_scope(actor_id):
            close_old_connections()
            try:
                actor = User.objects.get(pk=actor_id)
                target = Category.objects.get(pk=category_id)
                barrier.wait(timeout=10)
                scope, created = get_or_create_catalog_scope(
                    actor=actor, scope_type="CATEGORY", target=target
                )
                outcomes.put(("scope", created, scope.pk))
            except BaseException as exc:
                outcomes.put(("scope_error", exc, None))
            finally:
                close_old_connections()

        threads = [
            Thread(target=create_scope, args=(actor_id,), daemon=True)
            for actor_id in actor_ids
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)

        self.assertFalse(any(thread.is_alive() for thread in threads), "Concurrent Scope creation deadlocked.")
        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertFalse(any(kind == "scope_error" for kind, _, _ in results), results)
        self.assertEqual(sorted(created for _, created, _ in results), [False, True])
        self.assertEqual(len({scope_id for _, _, scope_id in results}), 1)
        self.assertEqual(
            CatalogScope.objects.filter(
                scope_type="CATEGORY", category_id=category_id
            ).count(),
            1,
        )


    def test_concurrent_category_scope_inserts_wait_then_unique_index_rejects_duplicate(self):
        target = Category.objects.create()

        def insert_scope():
            with catalog_scope_write():
                CatalogScope.objects.bulk_create([
                    CatalogScope(scope_type="CATEGORY", category_id=target.pk)
                ])

        self._assert_unique_index_wait(
            table_name="catalog_catalogscope",
            insert=insert_scope,
            count_rows=lambda: CatalogScope.objects.filter(
                scope_type="CATEGORY", category_id=target.pk
            ).count(),
        )

    def test_concurrent_active_assignment_inserts_wait_then_unique_index_rejects_duplicate(self):
        def insert_assignment():
            with catalog_assignment_write():
                # Keep the GUC context usable when the unique-index violation
                # rolls back this savepoint; the context manager must reset it
                # before the outer transaction handles the IntegrityError.
                with transaction.atomic():
                    CatalogRoleAssignment.objects.bulk_create([
                        CatalogRoleAssignment(
                            user_id=self.target_user.pk,
                            role=CatalogRole.EDITOR,
                            scope_id=self.category_scope.pk,
                            created_by_id=self.admin.pk,
                            is_active=True,
                        )
                    ])

        self._assert_unique_index_wait(
            table_name="catalog_catalogroleassignment",
            insert=insert_assignment,
            count_rows=lambda: CatalogRoleAssignment.objects.filter(
                user=self.target_user,
                role=CatalogRole.EDITOR,
                scope=self.category_scope,
                is_active=True,
            ).count(),
        )



class CatalogAttributeScopeLockOrderTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This lock-order regression requires PostgreSQL.")
        ensure_test_catalog_permissions()
        self.admin = User.objects.create_user("09120000941", password="test-only")
        self.category = Category.objects.create()
        self.category_revision = CategoryRevision.objects.create(
            category=self.category, revision_number=1, name="ویژگی‌های دسته"
        )
        with catalog_scope_write():
            self.global_scope = CatalogScope.objects.create(scope_type="GLOBAL")
        with transaction.atomic(), catalog_assignment_write():
            CatalogRoleAssignment.objects.create(
                user=self.admin, role=CatalogRole.ADMIN, scope=self.global_scope
            )

        self.definition = create_attribute_definition(
            code="lock-order-shared-definition",
            scope="PRODUCT",
            data_type="TEXT",
            actor=self.admin,
        )
        self.definition_revision = create_attribute_definition_revision(
            attribute_definition_id=self.definition.pk,
            label="ویژگی آزمون قفل",
            actor=self.admin,
        )
        publish_revision_for_test(self.definition_revision)
        self.definition.refresh_from_db()

    def test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity(self):
        definition_locked = Event()
        release_definition = Event()
        scope_create_started = Event()
        worker_pid = Queue()
        outcomes = Queue()

        admin_id = self.admin.pk
        category_revision_id = self.category_revision.pk
        definition_id = self.definition.pk

        from catalog.services import revisions as revision_service
        original_permission_check = revision_service.require_catalog_permission

        def pause_after_definition_lock(actor, permission_code, **kwargs):
            obj = kwargs.get("obj")
            if (
                getattr(actor, "pk", None) == admin_id
                and getattr(obj, "pk", None) == category_revision_id
                and not definition_locked.is_set()
            ):
                # create_category_attribute() has already locked CategoryRevision
                # and AttributeDefinition before it reaches this final permission
                # check. Hold both locks so the competing Scope path must wait
                # on the shared AttributeDefinition identity.
                definition_locked.set()
                if not release_definition.wait(timeout=15):
                    raise TimeoutError("Timed out releasing CategoryAttribute identity locks.")
            return original_permission_check(actor, permission_code, **kwargs)

        def category_attribute_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=admin_id)
                create_category_attribute(
                    category_revision_id=category_revision_id,
                    attribute_definition_id=definition_id,
                    actor=actor,
                )
                outcomes.put(("category_attribute", None))
            except BaseException as exc:
                outcomes.put(("category_attribute_error", exc))
            finally:
                close_old_connections()

        def entity_scope_worker():
            close_old_connections()
            try:
                actor = User.objects.get(pk=admin_id)
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    worker_pid.put(cursor.fetchone()[0])
                target = AttributeDefinition.objects.get(pk=definition_id)
                scope_create_started.set()
                get_or_create_catalog_scope(
                    actor=actor,
                    scope_type="ENTITY",
                    target=target,
                )
                outcomes.put(("entity_scope", None))
            except BaseException as exc:
                outcomes.put(("entity_scope_error", exc))
                scope_create_started.set()
            finally:
                close_old_connections()

        first = Thread(target=category_attribute_worker, daemon=True)
        second = Thread(target=entity_scope_worker, daemon=True)

        with patch(
            "catalog.services.revisions.require_catalog_permission",
            side_effect=pause_after_definition_lock,
        ):
            first.start()
            try:
                self.assertTrue(
                    definition_locked.wait(timeout=10),
                    "CategoryAttribute worker did not reach the post-identity-lock permission check.",
                )
                second.start()
                self.assertTrue(
                    scope_create_started.wait(timeout=10),
                    "ENTITY Scope worker did not start.",
                )
                pid = worker_pid.get(timeout=5)
                deadline = time.monotonic() + 8
                waiting_on_definition = False
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            SELECT wait_event_type, query
                              FROM pg_stat_activity
                             WHERE pid = %s
                            """,
                            [pid],
                        )
                        row = cursor.fetchone()
                    if (
                        row
                        and row[0] == "Lock"
                        and "catalog_attributedefinition" in row[1].lower()
                    ):
                        waiting_on_definition = True
                        break
                    time.sleep(0.05)
                self.assertTrue(
                    waiting_on_definition,
                    "ENTITY Scope creation did not wait on the AttributeDefinition identity lock.",
                )
            finally:
                release_definition.set()

        first.join(timeout=20)
        if second.ident is not None:
            second.join(timeout=20)
        self.assertFalse(first.is_alive(), "CategoryAttribute worker did not finish.")
        self.assertFalse(second.is_alive(), "ENTITY Scope worker did not finish.")

        results = [outcomes.get_nowait(), outcomes.get_nowait()]
        self.assertTrue(
            any(kind == "category_attribute" and error is None for kind, error in results),
            results,
        )
        self.assertTrue(
            any(kind == "entity_scope" and error is None for kind, error in results),
            results,
        )
        self.assertEqual(
            CategoryAttribute.objects.filter(
                category_revision_id=category_revision_id,
                attribute_definition_id=definition_id,
            ).count(),
            1,
        )
        self.assertEqual(
            CatalogScope.objects.filter(
                scope_type="ENTITY",
                attribute_definition_id=definition_id,
            ).count(),
            1,
        )


class CatalogAdminBootstrapCommandTests(TestCase):
    def setUp(self):
        self.first_admin = User.objects.create_superuser(
            "09120000991", password="test-only"
        )
        self.second_admin = User.objects.create_superuser(
            "09120000992", password="test-only"
        )

    def test_bootstrap_is_one_time_and_rejects_a_second_admin(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        call_command("bootstrap_catalog_admin", user_id=self.first_admin.pk)
        global_scope = CatalogScope.objects.get(scope_type="GLOBAL")

        self.assertEqual(
            CatalogRoleAssignment.objects.filter(
                role=CatalogRole.ADMIN, scope=global_scope, is_active=True
            ).count(),
            1,
        )

        with self.assertRaises(CommandError):
            call_command("bootstrap_catalog_admin", user_id=self.second_admin.pk)

        self.assertEqual(
            CatalogRoleAssignment.objects.filter(
                role=CatalogRole.ADMIN, scope=global_scope, is_active=True
            ).count(),
            1,
        )


class RevokeCatalogRoleLockOrderTests(TransactionTestCase):
    """I-1 / G-17b (CL-1..CL-4): revoke_catalog_role locks assignments in ascending pk order.

    The actor holds an EDITOR assignment with the LOWER pk (the revoke target) and a GLOBAL
    ADMIN assignment with the HIGHER pk (the authority). A concurrent transaction that locks the
    actor's assignments in ascending pk order (the order F1 and every permission helper use)
    used to deadlock with the old revoke, which locked the authority first.
    """

    reset_sequences = True

    def setUp(self):
        if connection.vendor != "postgresql":
            self.skipTest("This lock-order regression requires PostgreSQL.")
        ensure_test_catalog_permissions()
        self.actor = User.objects.create_user("09120000941", password="test-only")
        self.other = User.objects.create_user("09120000942", password="test-only")
        self.category = Category.objects.create()
        with catalog_scope_write():
            self.global_scope = CatalogScope.objects.create(scope_type="GLOBAL")
            self.category_scope = CatalogScope.objects.create(
                scope_type="CATEGORY", category=self.category
            )
        with transaction.atomic(), catalog_assignment_write():
            # target first => lower pk than the authority
            self.target = CatalogRoleAssignment.objects.create(
                user=self.actor, role=CatalogRole.EDITOR, scope=self.category_scope
            )
            self.other_target = CatalogRoleAssignment.objects.create(
                user=self.other, role=CatalogRole.EDITOR, scope=self.category_scope
            )
            self.authority = CatalogRoleAssignment.objects.create(
                user=self.actor, role=CatalogRole.ADMIN, scope=self.global_scope
            )
        self.assertLess(self.target.pk, self.authority.pk)

    def _run(self, target_pk):
        """T1 holds the lowest pk, T2 revokes, then T1 takes the authority row (the old cycle)."""
        t1_has_low = Event()
        t2_started = Event()
        t2_pid = Queue()
        outcomes = Queue()
        actor_id, low_pk, high_pk = self.actor.pk, self.target.pk, self.authority.pk

        def t1():
            close_old_connections()
            try:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout = '12s'")
                    CatalogRoleAssignment.objects.select_for_update().get(pk=low_pk)
                    t1_has_low.set()
                    if not t2_started.wait(timeout=15):
                        raise TimeoutError("revoke worker did not start")
                    # wait until T2 is blocked on a row lock
                    deadline = time.monotonic() + 8
                    pid = t2_pid.get(timeout=5)
                    while time.monotonic() < deadline:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                "SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s", [pid]
                            )
                            row = cursor.fetchone()
                        if row and row[0] == "Lock":
                            break
                        time.sleep(0.05)
                    # the old order made T2 hold high_pk here => deadlock on this statement
                    CatalogRoleAssignment.objects.select_for_update().get(pk=high_pk)
                outcomes.put(("t1", "ok", None))
            except BaseException as exc:
                outcomes.put(("t1", "error", exc))
            finally:
                close_old_connections()

        def t2():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '12s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    t2_pid.put(cursor.fetchone()[0])
                actor = User.objects.get(pk=actor_id)
                assignment = CatalogRoleAssignment.objects.get(pk=target_pk)
                if not t1_has_low.wait(timeout=10):
                    raise TimeoutError("T1 did not lock")
                t2_started.set()
                revoke_catalog_role(actor=actor, assignment=assignment)
                outcomes.put(("t2", "ok", None))
            except BaseException as exc:
                outcomes.put(("t2", "error", exc))
            finally:
                close_old_connections()

        threads = [Thread(target=t1, daemon=True), Thread(target=t2, daemon=True)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=40)
            self.assertFalse(thread.is_alive())
        return {name: (state, exc) for name, state, exc in (outcomes.get_nowait(), outcomes.get_nowait())}

    def test_self_revoke_of_lower_pk_assignment_does_not_deadlock(self):
        result = self._run(self.target.pk)
        self.assertEqual(result["t1"], ("ok", None), result)
        self.assertEqual(result["t2"], ("ok", None), result)
        self.target.refresh_from_db()
        self.assertFalse(self.target.is_active)

    def test_revoking_another_users_assignment_does_not_deadlock(self):
        result = self._run(self.other_target.pk)
        self.assertEqual(result["t1"], ("ok", None), result)
        self.assertEqual(result["t2"], ("ok", None), result)
        self.other_target.refresh_from_db()
        self.assertFalse(self.other_target.is_active)

    def test_self_revoke_is_still_allowed_and_authority_is_preserved(self):
        revoke_catalog_role(actor=User.objects.get(pk=self.actor.pk), assignment=self.target)
        self.target.refresh_from_db()
        self.authority.refresh_from_db()
        self.assertFalse(self.target.is_active)
        self.assertTrue(self.authority.is_active)

    def test_revoke_without_authority_is_denied(self):
        outsider = User.objects.create_user("09120000943", password="test-only")
        with self.assertRaises(PermissionDenied):
            revoke_catalog_role(actor=outsider, assignment=self.target)
        self.target.refresh_from_db()
        self.assertTrue(self.target.is_active)
