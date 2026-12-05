from django.contrib import admin

from .models import SaleUnit


@admin.register(SaleUnit)
class SaleUnitAdmin(admin.ModelAdmin):
    list_display = ("measurement_unit", "is_active")
    list_filter = ("is_active",)
    list_select_related = ("measurement_unit",)
