"""User-facing form for the Catalog identity Product-create workflow.

This is intentionally separate from stores.Product, which represents a
store-owned sellable/inventory item.
"""
import uuid

from django import forms

from catalog.models import Category


class CatalogProductCreateForm(forms.Form):
    category = forms.ModelChoiceField(
        queryset=Category.objects.order_by("id"),
        label="دسته‌بندی مرجع",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    command_id = forms.UUIDField(widget=forms.HiddenInput)
