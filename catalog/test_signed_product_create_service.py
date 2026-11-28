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


class SignedProductCreateAdapterTests(TestCase):
    def setUp(self):
        self.actor = SimpleNamespace(pk=201, is_authenticated=True, is_active=True)

    @patch("catalog.services.authorization.resolve_product_create_authority")
    @patch("catalog.services.authorization.resolve_product_create_authority", return_value=(2, 10))
    @patch("catalog.services.signed_product_create.Product.objects.get")
    @patch("catalog.services.signed_product_create.sign_product_create_command")
    @patch("catalog.services.signed_product_create.Ed25519CommandSigner.from_settings")
    @patch("catalog.services.signed_product_create.connection")
    def test_adapter_rejects_untyped_or_missing_verifier_outcome(
        self, mock_connection, mock_signer_factory, mock_sign, mock_product_get, _auth
    ):
        mock_connection.in_atomic_block = True
        cursor_context = MagicMock()
        cursor = cursor_context.__enter__.return_value
        cursor.fetchone.side_effect = [("", None, None)]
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
