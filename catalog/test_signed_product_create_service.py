import inspect
import re
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import PermissionDenied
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

    def _cursor(self, mock_connection, rows=None, error=None):
        mock_connection.in_atomic_block = True
        cursor_context = MagicMock()
        cursor = cursor_context.__enter__.return_value
        if rows is not None:
            cursor.fetchone.side_effect = rows
        if error is not None:
            cursor.execute.side_effect = error
        mock_connection.cursor.return_value = cursor_context
        return cursor

    @patch(AUTH)
    @patch("catalog.services.signed_product_create.Product.objects.get")
    @patch("catalog.services.signed_product_create.sign_product_create_command")
    @patch("catalog.services.signed_product_create.Ed25519CommandSigner.from_settings")
    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_signs_and_calls_only_consume_signed_command_with_stable_command_id(
        self, mock_connection, mock_signer_factory, mock_sign, mock_product_get, mock_authority
    ):
        cursor = self._cursor(mock_connection, rows=[("PRODUCT", 234, 987)])
        signer = object()
        mock_signer_factory.return_value = signer
        mock_sign.return_value = (b"signed-envelope", b"detached-signature")
        mock_authority.return_value = (3, 40)
        product = Product(pk=234)
        mock_product_get.return_value = product
        command_id = uuid.uuid4()

        result = create_product_signed(category_id=10, actor=self.actor, command_id=command_id)

        self.assertIs(result, product)
        self.assertEqual(cursor.execute.call_count, 1)
        sql, params = cursor.execute.call_args.args
        self.assertIn("catalog_security.consume_signed_command", sql)
        self.assertNotIn("lock_product_create_authority", sql)
        self.assertEqual(params, [b"signed-envelope", b"detached-signature"])
        kwargs = mock_sign.call_args.kwargs
        self.assertIs(kwargs["signer"], signer)
        self.assertEqual(kwargs["actor_id"], 201)
        self.assertEqual(kwargs["category_id"], 10)
        self.assertEqual(kwargs["command_id"], command_id)
        self.assertEqual(kwargs["nonce"], derived_nonce(command_id))
        self.assertEqual(kwargs["correlation_id"], derived_correlation_id(command_id))
        self.assertEqual((kwargs["authority_scope_type"], kwargs["authority_scope_id"]), (3, 40))
        mock_product_get.assert_called_once_with(pk=234)

    def test_adapter_has_no_dependency_on_the_legacy_preflight(self):
        from catalog.services import revisions, signed_product_create

        for module in (signed_product_create, revisions):
            self.assertNotIn("lock_product_create_authority", inspect.getsource(module))
        source = inspect.getsource(signed_product_create)
        self.assertEqual(set(re.findall(r"FROM\s+catalog_security\.(\w+)", source)), {"consume_signed_command"})

    def test_nonce_and_correlation_are_deterministic_per_command_and_distinct_across_commands(self):
        a, b = uuid.uuid4(), uuid.uuid4()
        self.assertEqual(derived_nonce(a), derived_nonce(a))
        self.assertEqual(derived_correlation_id(a), derived_correlation_id(a))
        self.assertNotEqual(derived_nonce(a), derived_nonce(b))
        self.assertEqual(len(derived_nonce(a)), 16)
        self.assertTrue(any(derived_nonce(a)))

    @patch(AUTH, return_value=None)
    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_denies_without_authority_and_never_calls_the_database(self, mock_connection, _auth):
        mock_connection.in_atomic_block = True
        with self.assertRaises(PermissionDenied):
            create_product_signed(category_id=10, actor=self.actor)
        mock_connection.cursor.assert_not_called()

    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_fails_closed_outside_outer_transaction(self, mock_connection):
        mock_connection.in_atomic_block = False
        with self.assertRaises(RuntimeError):
            create_product_signed(category_id=10, actor=self.actor)
        mock_connection.cursor.assert_not_called()

    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_rejects_anonymous_or_inactive_actor(self, mock_connection):
        mock_connection.in_atomic_block = True
        for actor in (
            None,
            SimpleNamespace(pk=None, is_authenticated=False, is_active=False),
            SimpleNamespace(pk=201, is_authenticated=True, is_active=False),
        ):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                create_product_signed(category_id=10, actor=actor)
        mock_connection.cursor.assert_not_called()

    @patch(AUTH, return_value=(2, 5))
    @patch("catalog.services.signed_product_create.sign_product_create_command", return_value=(b"e", b"s"))
    @patch("catalog.services.signed_product_create.Ed25519CommandSigner.from_settings")
    @patch("catalog.services.signed_product_create.connection")
    def test_database_errors_are_mapped_and_never_retried(self, mock_connection, _signer, _sign, _auth):
        for state, expected in (("42501", PermissionDenied), ("22000", SignedCommandRejected),
                                ("23505", SignedCommandRejected), ("PM001", SignedCommandRejected),
                                ("22023", SignedCommandRejected), ("25000", SignedCommandRejected)):
            with self.subTest(state=state):
                error = DatabaseError("x")
                cause = Exception("driver error")
                cause.sqlstate = state
                error.__cause__ = cause
                cursor = self._cursor(mock_connection, error=error)
                with self.assertRaises(expected):
                    create_product_signed(category_id=10, actor=self.actor)
                self.assertEqual(cursor.execute.call_count, 1)

    @patch(AUTH, return_value=(2, 10))
    @patch("catalog.services.signed_product_create.Product.objects.get")
    @patch("catalog.services.signed_product_create.sign_product_create_command")
    @patch("catalog.services.signed_product_create.Ed25519CommandSigner.from_settings")
    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_rejects_untyped_or_missing_verifier_outcome(
        self, mock_connection, mock_signer_factory, mock_sign, mock_product_get, _auth
    ):
        self._cursor(mock_connection, rows=[("", None, None)])
        mock_signer_factory.return_value = object()
        mock_sign.return_value = (b"envelope", b"signature")

        with self.assertRaises(DatabaseError):
            create_product_signed(category_id=10, actor=self.actor)
        mock_product_get.assert_not_called()

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    @patch("catalog.services.signed_product_create.create_product_signed")
    def test_create_product_routes_to_signed_adapter_when_enabled(self, mock_signed):
        sentinel = object()
        mock_signed.return_value = sentinel

        result = create_product(category_id=10, actor=self.actor)

        self.assertIs(result, sentinel)
        mock_signed.assert_called_once_with(category_id=10, actor=self.actor)

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    @patch("catalog.services.signed_product_create.create_product_signed")
    def test_create_product_forwards_a_caller_supplied_command_id(self, mock_signed):
        command_id = uuid.uuid4()
        create_product(category_id=10, actor=self.actor, command_id=command_id)
        mock_signed.assert_called_once_with(category_id=10, actor=self.actor, command_id=command_id)
