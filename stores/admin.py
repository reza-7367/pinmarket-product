from django.contrib import admin
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.html import format_html

from .models import (
    Store, StoreCategory, Product, Category,
    MAX_STORE_CATEGORIES,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "unit", "slug")
    list_editable = ("unit",)
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(StoreCategory)
class StoreCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "sort_order")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    list_editable = ("is_active", "sort_order")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("sort_order", "name")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "store", "category", "price", "stock", "is_active")
    list_filter = ("is_active", "category", "store")
    search_fields = ("name", "store__name")


class StoreAdminForm(forms.ModelForm):
    class Meta:
        model = Store
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["categories"].widget = forms.CheckboxSelectMultiple()

        store = self.instance

        if store and store.pk:
            assigned_ids = store.categories.values_list("pk", flat=True)
            allowed_categories = StoreCategory.objects.filter(
                Q(is_active=True) | Q(pk__in=assigned_ids)
            )
        else:
            allowed_categories = StoreCategory.objects.filter(is_active=True)

        self.fields["categories"].queryset = allowed_categories
        self.fields["primary_category"].queryset = allowed_categories

        if store and store.pk and store.vendor_id:
            owner = store.vendor.user
            owner_name = owner.get_full_name() or owner.mobile

            self.fields["name"].help_text = ""
            self.fields["name"].label = format_html(
                '<span style="display:block; font-size:20px; '
                'font-weight:bold; margin-bottom:12px;">'
                'مالک فروشگاه: {}</span>'
                '<span>نام فروشگاه</span>',
                owner_name,
            )

    def clean(self):
        cleaned_data = super().clean()

        categories = cleaned_data.get("categories")
        primary_category = cleaned_data.get("primary_category")

        if categories is None:
            return cleaned_data

        category_ids = {category.pk for category in categories}

        if len(category_ids) > MAX_STORE_CATEGORIES:
            self.add_error(
                'categories',
                f'هر فروشگاه حداکثر می‌تواند {MAX_STORE_CATEGORIES} صنف داشته باشد.',
            )

        if category_ids and not primary_category:
            self.add_error(
                "primary_category",
                "برای فروشگاه دارای صنف، انتخاب صنف اصلی الزامی است.",
            )
        elif primary_category and primary_category.pk not in category_ids:
            self.add_error(
                "primary_category",
                "صنف اصلی باید یکی از صنف‌های انتخاب‌شده باشد.",
            )

        return cleaned_data


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    form = StoreAdminForm

    list_display = (
        "name",
        "owner_display",
        "neighborhood",
        "is_active",
        "is_open",
        "opening_time",
        "closing_time",
        "min_order_amount",
    )

    list_editable = ("is_active",)
    list_filter = ("is_active", "is_open", "neighborhood")

    search_fields = (
        "name",
        "neighborhood",
        "phone_number",
        "vendor__user__first_name",
        "vendor__user__last_name",
        "vendor__user__mobile",
    )

    prepopulated_fields = {"slug": ("name",)}

    @admin.display(description="مالک فروشگاه")
    def owner_display(self, obj):
        if not obj or not obj.vendor_id:
            return "—"

        owner = obj.vendor.user
        return owner.get_full_name() or owner.mobile

    def get_fields(self, request, obj=None):
        fields = list(super().get_fields(request, obj))

        if obj and "vendor" in fields:
            fields.remove("vendor")

        for field in ("categories", "primary_category"):
            if field in fields:
                fields.remove(field)

        if "name" in fields:
            position = fields.index("name") + 1
            fields[position:position] = [
                "categories",
                "primary_category",
            ]

        return fields

    def changeform_view(
        self, request, object_id=None, form_url="", extra_context=None
    ):
        extra_context = extra_context or {}

        if object_id:
            extra_context["title"] = "فرم ویرایش فروشگاه"

        return super().changeform_view(
            request,
            object_id,
            form_url,
            extra_context=extra_context,
        )


# Store edit request review workflow
from django.contrib import admin as django_admin
from django.contrib import messages as admin_messages
from django.core.exceptions import PermissionDenied, ValidationError
import mimetypes
from pathlib import Path

from django.http import FileResponse, Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html

from .models import StoreEditRequest
from .review_services import review_store_edit_request


class StoreEditRequestAdmin(django_admin.ModelAdmin):
    list_display = (
        "id", "store", "submitted_by", "status",
        "submitted_at", "reviewed_at", "review_link",
    )
    list_filter = ("status", "submitted_at", "reviewed_at")
    search_fields = (
        "store__name", "submitted_by__mobile",
        "submitted_by__first_name", "submitted_by__last_name",
    )
    readonly_fields = (
        "store", "submitted_by", "status", "changes",
        "pending_logo", "submitted_at", "reviewed_at",
        "reviewed_by", "rejection_reason",
    )
    ordering = ("-submitted_at",)
    actions = None

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return bool(
            request.user.is_active
            and request.user.is_staff
            and (
                request.user.has_perm("stores.view_storeeditrequest")
                or request.user.has_perm("stores.change_storeeditrequest")
            )
        )

    def has_change_permission(self, request, obj=None):
        return bool(
            request.user.is_active
            and request.user.is_staff
            and request.user.has_perm("stores.change_storeeditrequest")
        )

    @admin.display(description="Review")
    def review_link(self, obj):
        if obj.status != StoreEditRequest.Status.PENDING:
            return "Reviewed"
        url = reverse(
            "admin:stores_storeeditrequest_review",
            args=[obj.pk],
        )
        return format_html('<a href="{}">Review request</a>', url)

    def get_urls(self):
        custom_urls = [
            path(
                "<path:object_id>/preview-logo/",
                self.admin_site.admin_view(self.preview_logo_view),
                name="stores_storeeditrequest_preview_logo",
            ),
            path(
                "<path:object_id>/review/",
                self.admin_site.admin_view(self.review_view),
                name="stores_storeeditrequest_review",
            ),
        ]
        return custom_urls + super().get_urls()


    def preview_logo_view(self, request, object_id):
        if request.method != "GET":
            return HttpResponseNotAllowed(["GET"])

        if not self.has_view_permission(request):
            raise PermissionDenied

        edit_request = get_object_or_404(
            StoreEditRequest,
            pk=object_id,
        )

        if not edit_request.pending_logo:
            raise Http404("No pending logo exists.")

        filename = Path(edit_request.pending_logo.name).name
        content_type, _ = mimetypes.guess_type(filename)

        if not content_type or not content_type.startswith("image/"):
            raise Http404("Unsupported image type.")

        pending_file = edit_request.pending_logo.open("rb")
        response = FileResponse(
            pending_file,
            content_type=content_type,
            as_attachment=False,
            filename=filename,
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Pragma"] = "no-cache"
        return response

    def review_view(self, request, object_id):
        if request.method not in ("GET", "POST"):
            return HttpResponseNotAllowed(["GET", "POST"])

        edit_request = get_object_or_404(
            StoreEditRequest.objects.select_related(
                "store", "submitted_by", "reviewed_by"
            ),
            pk=object_id,
        )

        if request.method == "POST":
            if not self.has_change_permission(request, edit_request):
                raise PermissionDenied

            decision = request.POST.get("decision", "")
            reason = request.POST.get("rejection_reason", "")

            try:
                review_store_edit_request(
                    actor=request.user,
                    request_id=edit_request.pk,
                    decision=decision,
                    rejection_reason=reason,
                )
            except ValidationError as exc:
                if hasattr(exc, "message_dict"):
                    for field_errors in exc.message_dict.values():
                        for error in field_errors:
                            admin_messages.error(request, error)
                else:
                    for error in exc.messages:
                        admin_messages.error(request, error)
            else:
                admin_messages.success(
                    request,
                    "The store edit request has been reviewed.",
                )
                return redirect("admin:stores_storeeditrequest_changelist")

            edit_request.refresh_from_db()

        if not self.has_view_permission(request, edit_request):
            raise PermissionDenied

        labels = {
            "name": "Store name",
            "neighborhood": "Neighborhood",
            "address": "Address",
            "latitude": "Latitude",
            "longitude": "Longitude",
            "phone_number": "Phone number",
            "min_order_amount": "Minimum order amount",
            "delivery_mode": "Delivery mode",
            "delivery_radius_km": "Delivery radius",
            "delivery_base_fee": "Base delivery fee",
            "delivery_fee_per_km": "Delivery fee per km",
            "free_delivery_threshold": "Free delivery threshold",
            "categories": "Categories",
            "primary_category": "Primary category",
            "remove_logo": "Remove logo",
        }

        rows = []
        changes = edit_request.changes or {}
        for key, value in changes.items():
            rows.append({
                "label": labels.get(key, key),
                "value": value,
            })

        context = {
            **self.admin_site.each_context(request),
            "title": f"Review store edit request #{edit_request.pk}",
            "opts": self.model._meta,
            "original": edit_request,
            "pending_logo_preview_url": (
                reverse("admin:stores_storeeditrequest_preview_logo", args=[edit_request.pk])
                if edit_request.pending_logo else None
            ),
            "rows": rows,
            "has_change_permission": self.has_change_permission(
                request, edit_request
            ),
        }
        return render(
            request,
            "admin/stores/storeeditrequest/review.html",
            context,
        )


django_admin.site.register(StoreEditRequest, StoreEditRequestAdmin)
