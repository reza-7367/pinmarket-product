from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from common.forms import RuleFormMixin
from common.geo import in_iran
from common.textrules import RULES

from .models import UserAddress
from .validators import normalize_digits, normalize_mobile_e164, validate_iran_mobile

User = get_user_model()


class UserLoginForm(AuthenticationForm):
    # فارسی‌سازی پیام‌های خطا
    error_messages = {
        'invalid_login': _("شماره موبایل یا رمز عبور اشتباه است. لطفاً دقت کنید."),
        'inactive': _("این حساب کاربری غیرفعال است."),
    }

    def clean_username(self):
        # ورود با 0912…، ارقام فارسی یا +98 هم کار کند؛ مقدار نامعتبر همان‌طور می‌ماند تا احراز هویت رد شود
        raw = (self.cleaned_data.get('username') or '').strip()
        try:
            return normalize_mobile_e164(raw)
        except ValidationError:
            return raw


class UserRegisterForm(RuleFormMixin, UserCreationForm):
    rules = {
        'first_name': RULES['person_name'],
        'last_name': RULES['person_name'],
        'password1': RULES['password'],
    }
    digit_fields = {'phone_number': 11}

    phone_number = forms.CharField(
        max_length=15,
        label='شماره موبایل',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'مثلاً ۰۹۱۲۳۴۵۶۷۸۹'})
    )

    class Meta:
        model = User
        fields = ['first_name', 'last_name']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'نام'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'نام خانوادگی'}),
        }

    def clean_phone_number(self):
        mobile = normalize_mobile_e164(self.cleaned_data['phone_number'])
        if User.objects.filter(mobile=mobile).exists():
            raise forms.ValidationError('این شماره قبلاً ثبت‌نام کرده است. لطفاً وارد شوید.')
        self.instance.mobile = mobile      # تا اعتبارسنجی شباهت رمز به شماره هم کار کند
        return mobile

    def save(self, commit=True):
        user = super().save(commit=False)
        user.mobile = self.cleaned_data['phone_number']
        if commit:
            user.save()
        return user


class UserProfileEditForm(RuleFormMixin, forms.ModelForm):
    rules = {
        'first_name': RULES['person_name'],
        'last_name': RULES['person_name'],
    }

    # فقط برای نمایش (شماره‌ی موبایل ثابت است): disabled=True یعنی مقدار ارسالی نادیده گرفته می‌شود
    # و چون در Meta.fields نیست، هرگز روی مدل نوشته نمی‌شود.
    username = forms.CharField(
        label='شماره موبایل',
        required=False,
        disabled=True,
        widget=forms.TextInput(attrs={'class': 'form-control bg-light', 'readonly': 'readonly'}),
    )

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'نام خود را وارد کنید'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'نام خانوادگی را وارد کنید'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'example@gmail.com'}),
        }
        labels = {
            'first_name': 'نام',
            'last_name': 'نام خانوادگی',
            'email': 'آدرس ایمیل',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].widget.attrs.update({'maxlength': 100, 'dir': 'ltr'})
        if self.instance and self.instance.pk:
            self.fields['username'].initial = self.instance.national_mobile


class UserAddressForm(RuleFormMixin, forms.ModelForm):
    rules = {
        'title': RULES['title'],
        'full_name': RULES['full_name'],
        'province': RULES['place_name'],
        'city': RULES['place_name'],
        'address': RULES['address'],
    }
    digit_fields = {'phone_number': 11, 'postal_code': 10}

    class Meta:
        model = UserAddress
        fields = ['title', 'full_name', 'phone_number', 'province', 'city', 'address', 'postal_code', 'latitude', 'longitude', 'is_default']
        widgets = {
            'latitude': forms.HiddenInput(),
            'longitude': forms.HiddenInput(),
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'مثلاً منزل یا محل کار'}),
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'نام و نام خانوادگی تحویل‌گیرنده'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'شماره موبایل تماس'}),
            'province': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'استان'}),
            'city': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'شهر'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'آدرس پستی کامل'}),
            'postal_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'کد پستی ۱۰ رقمی (اختیاری)'}),
            'is_default': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean(self):
        cleaned = super().clean()
        lat, lng = cleaned.get('latitude'), cleaned.get('longitude')
        if 'latitude' in self.errors or 'longitude' in self.errors:
            return cleaned
        if (lat is None) != (lng is None):
            self.add_error('latitude', 'موقعیت ناقص است؛ دوباره روی نقشه انتخاب کنید یا آن را حذف کنید.')
        elif lat is not None and not in_iran(float(lat), float(lng)):
            self.add_error('latitude', 'موقعیت خارج از محدوده‌ی ایران است.')
        return cleaned

    def clean_phone_number(self):
        # شماره‌ی تماس تحویل‌گیرنده شناسه‌ی ورود نیست؛ قالب ملی (09…) مثل قبل
        return validate_iran_mobile(self.cleaned_data['phone_number'])

    def clean_postal_code(self):
        raw = normalize_digits(self.cleaned_data.get('postal_code'))
        if not raw:
            return ''
        if not (raw.isdigit() and len(raw) == 10):
            raise forms.ValidationError('کد پستی باید دقیقاً ۱۰ رقم باشد (یا این کادر را خالی بگذارید).')
        return raw
