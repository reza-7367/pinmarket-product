from django.contrib import admin, messages

from .models import MeasurementDimension, MeasurementUnit, MeasurementUnitRevision, SaleUnit
from .services import create_measurement_unit_revision, publish_measurement_unit_revision


@admin.register(MeasurementDimension)
class MeasurementDimensionAdmin(admin.ModelAdmin):
    list_display = ("code", "name")
    search_fields = ("code", "name")
    readonly_fields = ("code",)


@admin.register(MeasurementUnit)
class MeasurementUnitAdmin(admin.ModelAdmin):
    list_display = ("code", "current_name", "current_symbol", "dimension", "current_factor", "is_base_unit", "is_active")
    list_filter = ("dimension", "is_base_unit", "is_active")
    search_fields = ("code", "current_published_revision__name", "current_published_revision__symbol")
    list_select_related = ("dimension", "current_published_revision")
    readonly_fields = (
        "dimension", "code", "is_base_unit", "current_published_revision",
        "current_name", "current_symbol", "current_factor",
    )

    def has_add_permission(self, request):
        return False

    @admin.display(description="نام جاری")
    def current_name(self, obj):
        return obj.current_published_revision.name if obj.current_published_revision_id else ""

    @admin.display(description="نماد جاری")
    def current_symbol(self, obj):
        return obj.current_published_revision.symbol if obj.current_published_revision_id else ""

    @admin.display(description="ضریب تبدیل جاری")
    def current_factor(self, obj):
        return obj.current_published_revision.to_base_factor if obj.current_published_revision_id else None


@admin.register(MeasurementUnitRevision)
class MeasurementUnitRevisionAdmin(admin.ModelAdmin):
    list_display = (
        "measurement_unit", "revision_number", "name", "symbol",
        "to_base_factor", "status", "published_at",
    )
    list_filter = ("status", "measurement_unit__dimension")
    search_fields = ("measurement_unit__code", "name", "symbol")
    list_select_related = ("measurement_unit", "measurement_unit__dimension")
    readonly_fields = ("measurement_unit", "revision_number", "created_at", "created_by", "published_at", "published_by")
    actions = ("publish_selected",)

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.status == MeasurementUnitRevision.Status.PUBLISHED:
            return tuple(field.name for field in self.model._meta.fields)
        if obj is None:
            return ("revision_number", "status", "created_at", "created_by", "published_at", "published_by")
        return self.readonly_fields

    def save_model(self, request, obj, form, change):
        if not change:
            revision = create_measurement_unit_revision(
                measurement_unit_id=obj.measurement_unit_id,
                name=obj.name,
                symbol=obj.symbol,
                to_base_factor=obj.to_base_factor,
                actor=request.user,
            )
            obj.pk = revision.pk
            obj.refresh_from_db()
            return
        super().save_model(request, obj, form, change)

    @admin.action(description="انتشار نسخه‌های پیش‌نویس انتخاب‌شده")
    def publish_selected(self, request, queryset):
        published = 0
        for revision_id in queryset.filter(status=MeasurementUnitRevision.Status.DRAFT).values_list("pk", flat=True):
            publish_measurement_unit_revision(revision_id=revision_id, actor=request.user)
            published += 1
        self.message_user(
            request,
            f"{published} نسخه منتشر شد.",
            level=messages.SUCCESS,
        )


@admin.register(SaleUnit)
class SaleUnitAdmin(admin.ModelAdmin):
    list_display = ("measurement_unit", "is_active")
    list_filter = ("is_active",)
    list_select_related = ("measurement_unit",)
