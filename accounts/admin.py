from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from .models import User, UserAddress
from .validators import normalize_mobile_e164


class _MobileFieldMixin(forms.ModelForm):
    # فیلد صریح، تا ادمین بتواند 0912… بنویسد؛ در clean_mobile به E.164 تبدیل می‌شود
    mobile = forms.CharField(label='شماره موبایل', max_length=20)

    def clean_mobile(self):
        return normalize_mobile_e164(self.cleaned_data['mobile'])


class UserAdminCreationForm(_MobileFieldMixin, UserCreationForm):
    class Meta:
        model = User
        fields = ('mobile',)


class UserAdminChangeForm(_MobileFieldMixin, UserChangeForm):
    class Meta:
        model = User
        fields = '__all__'


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """
    مدیریت کاربران. جلوگیری از اشتباه: ادمین نمی‌تواند وضعیت فعال/کارمند/ابرکاربر حساب خودش را
    از همین پنل بردارد، و کاربر غیرابرکاربر نمی‌تواند ابرکاربر بسازد.
    """
    form = UserAdminChangeForm
    add_form = UserAdminCreationForm
    ordering = ('mobile',)
    list_display = ('mobile', 'first_name', 'last_name', 'is_active', 'is_staff', 'is_superuser', 'last_login')
    list_filter = ('is_superuser', 'is_staff', 'is_active', 'groups')
    search_fields = ('mobile', 'first_name', 'last_name', 'email')

    fieldsets = (
        (None, {'fields': ('mobile', 'password')}),
        ('اطلاعات شخصی', {'fields': ('first_name', 'last_name', 'email')}),
        ('دسترسی‌ها', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('تاریخ‌ها', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {'classes': ('wide',), 'fields': ('mobile', 'password1', 'password2')}),
    )

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj is not None and obj.pk == request.user.pk:
            readonly += ['is_active', 'is_staff', 'is_superuser']
        elif not request.user.is_superuser:
            readonly += ['is_superuser', 'user_permissions']
        return readonly

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.pk == request.user.pk:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(UserAddress)
class UserAddressAdmin(admin.ModelAdmin):
    list_display = ('user', 'title', 'full_name', 'province', 'city', 'is_default')
    search_fields = ('user__mobile', 'full_name', 'city')
