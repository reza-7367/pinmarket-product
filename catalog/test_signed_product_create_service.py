import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.test import TestCase, override_settings

from catalog.models import Product
from catalog.services.revisions import create_product
from catalog.services.signed_product_create import create_product_signed


class SignedProductCreateAdapterTests(TestCase):
    def setUp(self):
        self.actor = SimpleNamespace(pk=201, is_authenticated=True, is_active=True)

    @patch("catalog.services.signed_product_create.Product.objects.get")
    @patch("catalog.services.signed_product_create.sign_product_create_command")
    @patch("catalog.services.signed_product_create.Ed25519CommandSigner.from_settings")
    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_locks_authority_signs_and_consumes_in_one_outer_transaction(
        self, mock_connection, mock_signer_factory, mock_sign, mock_product_get
    ):
        mock_connection.in_atomic_block = True
        cursor_context = MagicMock()
        cursor = cursor_context.__enter__.return_value
        cursor.fetchone.side_effect = [
            (3, 40),
            ("PRODUCT", 234, 987),
        ]
        mock_connection.cursor.return_value = cursor_context
        signer = object()
        mock_signer_factory.return_value = signer
        mock_sign.return_value = (b"signed-envelope", b"detached-signature")
        product = Product(pk=234)
        mock_product_get.return_value = product

        result = create_product_signed(category_id=10, actor=self.actor)

        self.assertIs(result, product)
        self.assertEqual(cursor.execute.call_count, 2)
        first_sql, first_params = cursor.execute.call_args_list[0].args
        second_sql, second_params = cursor.execute.call_args_list[1].args
        self.assertIn("catalog_security.lock_product_create_authority", first_sql)
        self.assertEqual(first_params[:2], [201, 10])
        self.assertEqual(len(first_params), 4)
        self.assertIsInstance(first_params[2], uuid.UUID)
        self.assertIsInstance(first_params[3], bytes)
        self.assertEqual(len(first_params[3]), 16)
        self.assertTrue(any(first_params[3]))
        self.assertIn("catalog_security.consume_signed_command", second_sql)
        self.assertEqual(second_params, [b"signed-envelope", b"detached-signature"])
        mock_signer_factory.assert_called_once_with()
        mock_sign.assert_called_once_with(
            signer=signer,
            actor_id=201,
            category_id=10,
            authority_scope_type=3,
            authority_scope_id=40,
            command_id=first_params[2],
            nonce=first_params[3],
        )
        mock_product_get.assert_called_once_with(pk=234)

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

    @patch("catalog.services.signed_product_create.Product.objects.get")
    @patch("catalog.services.signed_product_create.sign_product_create_command")
    @patch("catalog.services.signed_product_create.Ed25519CommandSigner.from_settings")
    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_rejects_untyped_or_missing_verifier_outcome(
        self, mock_connection, mock_signer_factory, mock_sign, mock_product_get
    ):
        mock_connection.in_atomic_block = True
        cursor_context = MagicMock()
        cursor = cursor_context.__enter__.return_value
        cursor.fetchone.side_effect = [(2, 10), ("", None, None)]
        mock_connection.cursor.return_value = cursor_context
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
