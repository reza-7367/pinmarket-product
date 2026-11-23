from django import forms

from accounts.models import UserAddress
from accounts.validators import validate_iran_mobile
from common.forms import RuleFormMixin
from common.geo import in_iran
from common.textrules import RULES

from .models import Order


class OrderCreateForm(RuleFormMixin, forms.ModelForm):
    # آدرس ذخیره‌شده (خالی = ورود دستی). رندر دکمه‌های رادیویی در قالب انجام می‌شود.
    saved_address = forms.ModelChoiceField(queryset=UserAddress.objects.none(), required=False)

    # فقط برای آدرس دستی: ذخیره در «آدرس‌های من»
    save_address = forms.BooleanField(
        required=False, label='افزودن این آدرس به آدرس‌های من',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
    address_title = forms.CharField(
        required=False, max_length=30, label='عنوان آدرس',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'مثلاً: منزل، محل کار'}),
    )
    address_province = forms.CharField(
        required=False, max_length=30, label='استان',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'مثلاً: تهران'}),
    )
    address_city = forms.CharField(
        required=False, max_length=30, label='شهر',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'مثلاً: تهران'}),
    )

    rules = {
        'first_name': RULES['person_name'],
        'last_name': RULES['person_name'],
        'address': RULES['address'],
        'address_title': RULES['title'],
        'address_province': RULES['place_name'],
        'address_city': RULES['place_name'],
    }
    digit_fields = {'phone_number': 11}

    class Meta:
        model = Order
        fields = ['first_name', 'last_name', 'phone_number', 'address', 'latitude', 'longitude']
        labels = {
            'first_name': 'نام گیرنده',
            'last_name': 'نام خانوادگی گیرنده',
            'phone_number': 'شماره موبایل گیرنده',
            'address': 'آدرس تحویل',
        }
        widgets = {
            'latitude': forms.HiddenInput(),
            'longitude': forms.HiddenInput(),
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'نام تحویل‌گیرنده'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'نام خانوادگی تحویل‌گیرنده'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '09123456789'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'استان، شهر، خیابان، پلاک، واحد'}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields['saved_address'].queryset = (
                UserAddress.objects.filter(user=user).order_by('-is_default', '-created_at')
            )
        # اگر آدرس ذخیره‌شده انتخاب شود، فیلدهای دستی لازم نیستند (در clean بررسی می‌شوند)
        for name in ('first_name', 'last_name', 'phone_number', 'address'):
            self.fields[name].required = False

    def clean(self):
        cd = super().clean()
        saved = cd.get('saved_address')
        if saved:
            # اطلاعات از روی آدرس ذخیره‌شده‌ی خود کاربر پر می‌شود
            for name in ('first_name', 'last_name', 'phone_number', 'address', 'latitude', 'longitude'):
                self.errors.pop(name, None)
            # مقصد = موقعیت همان آدرس ذخیره‌شده (ممکن است خالی باشد)
            cd['latitude'], cd['longitude'] = saved.latitude, saved.longitude
            name_parts = saved.full_name.strip().split(' ', 1)
            cd['first_name'] = name_parts[0]
            cd['last_name'] = name_parts[1] if len(name_parts) > 1 else '-'
            cd['phone_number'] = saved.phone_number
            full = f'{saved.province}، {saved.city}، {saved.address}'
            cd['address'] = f'{full} (کد پستی: {saved.postal_code})' if saved.postal_code else full
        else:
            lat, lng = cd.get('latitude'), cd.get('longitude')
            if 'latitude' not in self.errors and 'longitude' not in self.errors:
                if (lat is None) != (lng is None):
                    self.add_error('latitude', 'موقعیت ناقص است؛ دوباره روی نقشه انتخاب کنید یا آن را حذف کنید.')
                elif lat is not None and not in_iran(float(lat), float(lng)):
                    self.add_error('latitude', 'موقعیت خارج از محدوده‌ی ایران است.')
            if cd.get('save_address'):
                for name, label in (('address_title', 'عنوان آدرس'), ('address_province', 'استان'), ('address_city', 'شهر')):
                    if not cd.get(name) and name not in self.errors:
                        self.add_error(name, f'برای ذخیره‌ی آدرس، {label} را وارد کنید.')
            for name, label in (('first_name', 'نام گیرنده'), ('last_name', 'نام خانوادگی گیرنده'),
                                ('phone_number', 'شماره موبایل گیرنده'), ('address', 'آدرس تحویل')):
                if not cd.get(name) and name not in self.errors:
                    self.add_error(name, f'{label} را وارد کنید.')
            if cd.get('phone_number'):
                try:
                    cd['phone_number'] = validate_iran_mobile(cd['phone_number'])
                except forms.ValidationError as e:
                    self.add_error('phone_number', e)
        return cd
