import inspect
import re
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from django.test import TestCase, override_settings

from catalog.models import Product
from catalog.services.revisions import create_product
from catalog.services.signed_product_create import (
    SignedCommandRejected, create_product_signed, derived_correlation_id, derived_nonce,
)

AUTH = "catalog.services.authorization.resolve_product_create_authority"


class SignedProductCreateAdapterTests(TestCase):
    def setUp(self):
        self.actor = SimpleNamespace(pk=201, is_authenticated=True, is_active=True)

    def _connection(self, *, rows=None, error=None):
        connection = MagicMock()
        connection.in_atomic_block = True
        cursor_context = MagicMock()
        cursor = cursor_context.__enter__.return_value
        cursor.fetchone.return_value = rows
        if error is not None:
            cursor.execute.side_effect = error
        connection.cursor.return_value = cursor_context
        return connection, cursor

    @override_settings(CATALOG_SIGNING_KEY_ID="catalog-test-v1")
    def test_adapter_uses_isolated_signer_and_calls_only_consume_signed_command(self):
        connection, cursor = self._connection(rows=("PRODUCT", 234, 987))
        envelope = object()
        product = Product(pk=234)
        command_id = uuid.uuid4()
        with (
            patch("catalog.services.signed_product_create.connection", connection),
            patch(AUTH, return_value=(3, 40)),
            patch("catalog.services.signed_product_create.build_product_create_envelope", return_value=envelope) as build,
            patch("catalog.services.signed_product_create.encode", return_value=b"canonical-envelope"),
            patch("catalog.services.signed_product_create.request_signature", return_value=b"detached-signature") as signer,
            patch("catalog.services.signed_product_create.Product.objects.get", return_value=product) as get_product,
        ):
            result = create_product_signed(category_id=10, actor=self.actor, command_id=command_id)

        self.assertIs(result, product)
        self.assertEqual(cursor.execute.call_count, 1)
        sql, params = cursor.execute.call_args.args
        self.assertIn("catalog_security.consume_signed_command", sql)
        self.assertNotIn("lock_product_create_authority", sql)
        self.assertEqual(params, [b"canonical-envelope", b"detached-signature"])
        self.assertEqual(build.call_args.kwargs, {
            "key_id": "catalog-test-v1", "actor_id": 201, "category_id": 10,
            "authority_scope_type": 3, "authority_scope_id": 40,
            "command_id": command_id, "nonce": derived_nonce(command_id),
            "correlation_id": derived_correlation_id(command_id),
        })
        signer.assert_called_once_with(b"canonical-envelope")
        get_product.assert_called_once_with(pk=234)

    def test_command_id_is_mandatory_on_signed_adapter(self):
        connection, _ = self._connection()
        with patch("catalog.services.signed_product_create.connection", connection):
            with self.assertRaises(ValidationError):
                create_product_signed(category_id=10, actor=self.actor)
        connection.cursor.assert_not_called()

    def test_adapter_has_no_dependency_on_the_legacy_preflight(self):
        from catalog.services import revisions, signed_product_create
        for module in (signed_product_create, revisions):
            self.assertNotIn("lock_product_create_authority", inspect.getsource(module))
        source = inspect.getsource(signed_product_create)
        self.assertEqual(set(re.findall(r"FROM\\s+catalog_security\\.(\\w+)", source)), {"consume_signed_command"})

    def test_nonce_and_correlation_are_deterministic_per_command(self):
        a, b = uuid.uuid4(), uuid.uuid4()
        self.assertEqual(derived_nonce(a), derived_nonce(a))
        self.assertEqual(derived_correlation_id(a), derived_correlation_id(a))
        self.assertNotEqual(derived_nonce(a), derived_nonce(b))
        self.assertEqual(len(derived_nonce(a)), 16)
        self.assertTrue(any(derived_nonce(a)))

    def test_adapter_denies_without_authority_and_never_calls_signer_or_database(self):
        connection, _ = self._connection()
        with (
            patch("catalog.services.signed_product_create.connection", connection),
            patch(AUTH, return_value=None),
            patch("catalog.services.signed_product_create.request_signature") as signer,
        ):
            with self.assertRaises(PermissionDenied):
                create_product_signed(category_id=10, actor=self.actor, command_id=uuid.uuid4())
        connection.cursor.assert_not_called()
        signer.assert_not_called()

    def test_adapter_fails_closed_outside_outer_transaction(self):
        connection, _ = self._connection()
        connection.in_atomic_block = False
        with patch("catalog.services.signed_product_create.connection", connection):
            with self.assertRaises(RuntimeError):
                create_product_signed(category_id=10, actor=self.actor, command_id=uuid.uuid4())
        connection.cursor.assert_not_called()

    def test_adapter_rejects_anonymous_or_inactive_actor(self):
        connection, _ = self._connection()
        with patch("catalog.services.signed_product_create.connection", connection):
            for actor in (
                None,
                SimpleNamespace(pk=None, is_authenticated=False, is_active=False),
                SimpleNamespace(pk=201, is_authenticated=True, is_active=False),
            ):
                with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                    create_product_signed(category_id=10, actor=actor, command_id=uuid.uuid4())
        connection.cursor.assert_not_called()

    @override_settings(CATALOG_SIGNING_KEY_ID="catalog-test-v1")
    def test_database_errors_are_mapped_and_never_retried(self):
        states = (("42501", PermissionDenied), ("22000", SignedCommandRejected),
                  ("23505", SignedCommandRejected), ("PM001", SignedCommandRejected),
                  ("22023", SignedCommandRejected), ("25000", SignedCommandRejected))
        for state, expected in states:
            with self.subTest(state=state):
                error = DatabaseError("x")
                cause = Exception("driver error")
                cause.sqlstate = state
                error.__cause__ = cause
                connection, cursor = self._connection(error=error)
                with (
                    patch("catalog.services.signed_product_create.connection", connection),
                    patch(AUTH, return_value=(2, 5)),
                    patch("catalog.services.signed_product_create.build_product_create_envelope", return_value=object()),
                    patch("catalog.services.signed_product_create.encode", return_value=b"e"),
                    patch("catalog.services.signed_product_create.request_signature", return_value=b"s"),
                ):
                    with self.assertRaises(expected):
                        create_product_signed(category_id=10, actor=self.actor, command_id=uuid.uuid4())
                self.assertEqual(cursor.execute.call_count, 1)

    @override_settings(CATALOG_SIGNING_KEY_ID="catalog-test-v1")
    def test_adapter_rejects_untyped_or_missing_verifier_outcome(self):
        connection, _ = self._connection(rows=("", None, None))
        with (
            patch("catalog.services.signed_product_create.connection", connection),
            patch(AUTH, return_value=(2, 10)),
            patch("catalog.services.signed_product_create.build_product_create_envelope", return_value=object()),
            patch("catalog.services.signed_product_create.encode", return_value=b"e"),
            patch("catalog.services.signed_product_create.request_signature", return_value=b"s"),
            patch("catalog.services.signed_product_create.Product.objects.get") as get_product,
        ):
            with self.assertRaises(DatabaseError):
                create_product_signed(category_id=10, actor=self.actor, command_id=uuid.uuid4())
        get_product.assert_not_called()

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    @patch("catalog.services.signed_product_create.create_product_signed")
    def test_create_product_routes_to_signed_adapter_with_caller_id(self, mock_signed):
        sentinel, command_id = object(), uuid.uuid4()
        mock_signed.return_value = sentinel
        result = create_product(category_id=10, actor=self.actor, command_id=command_id)
        self.assertIs(result, sentinel)
        mock_signed.assert_called_once_with(category_id=10, actor=self.actor, command_id=command_id)

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    @patch("catalog.services.signed_product_create.create_product_signed")
    def test_create_product_rejects_missing_command_id_when_signed_path_is_enabled(self, mock_signed):
        with self.assertRaises(ValidationError):
            create_product(category_id=10, actor=self.actor)
        mock_signed.assert_not_called()

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=False)
    @patch("catalog.services.revisions.Product.objects.create")
    @patch("catalog.services.revisions.require_catalog_permission")
    @patch("catalog.services.revisions.Category.objects.select_for_update")
    def test_legacy_path_remains_unchanged_when_flag_is_off(self, category_query, permission, create):
        category = category_query.return_value.get.return_value
        permission.return_value = self.actor
        create.return_value = object()
        result = create_product(category_id=10, actor=self.actor, command_id=uuid.uuid4())
        self.assertIs(result, create.return_value)
        create.assert_called_once_with(category=category, created_by=self.actor)
