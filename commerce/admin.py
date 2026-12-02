from django.contrib import admin

from .models import CommercialPackage, Inventory, InventoryMovement, StoreOffer, StoreProduct


@admin.register(StoreProduct)
class StoreProductAdmin(admin.ModelAdmin):
    list_display = ("id", "store", "product_variant", "title", "is_active")
    list_filter = ("is_active",)
    search_fields = ("title", "sku")


@admin.register(StoreOffer)
class StoreOfferAdmin(admin.ModelAdmin):
    list_display = ("id", "store_product", "price_toman", "availability")
    list_filter = ("availability",)


@admin.register(CommercialPackage)
class CommercialPackageAdmin(admin.ModelAdmin):
    list_display = ("id", "store_offer", "name", "conversion_factor", "is_active")
    list_filter = ("is_active",)


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display = ("id", "store_product", "quantity", "updated_at")


@admin.register(InventoryMovement)
class InventoryMovementAdmin(admin.ModelAdmin):
    list_display = ("id", "inventory", "movement_type", "quantity_delta", "idempotency_key", "created_at")
    readonly_fields = ("inventory", "movement_type", "quantity_delta", "source_type", "source_id", "idempotency_key", "created_at")
