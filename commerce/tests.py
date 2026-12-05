from decimal import Decimal

from django.test import TestCase

from catalog.models import SaleUnit

from .models import CommercialPackage, Inventory, InventoryMovement, StoreOffer, StoreProduct


class CommerceModelContractTests(TestCase):
    def test_models_expose_required_ownership_contracts(self):
        self.assertEqual(SaleUnit._meta.get_field("measurement_unit").remote_field.model._meta.label, "measurement.MeasurementUnit")
        self.assertEqual(StoreProduct._meta.get_field("product_variant").remote_field.model._meta.label, "catalog.ProductVariant")
        self.assertEqual(StoreProduct._meta.get_field("store").remote_field.model._meta.label, "stores.Store")
        self.assertEqual(StoreOffer._meta.get_field("store_product").remote_field.model, StoreProduct)
        self.assertEqual(CommercialPackage._meta.get_field("store_offer").remote_field.model, StoreOffer)
        self.assertEqual(Inventory._meta.get_field("store_product").remote_field.model, StoreProduct)
        self.assertEqual(InventoryMovement._meta.get_field("inventory").remote_field.model, Inventory)
        self.assertEqual(Inventory._meta.get_field("quantity").decimal_places, 6)
        self.assertEqual(Inventory._meta.get_field("quantity").max_digits, 18)
        self.assertEqual(CommercialPackage._meta.get_field("conversion_factor").decimal_places, 6)
        self.assertEqual(CommercialPackage._meta.get_field("conversion_factor").max_digits, 18)
