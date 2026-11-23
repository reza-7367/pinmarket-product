from datetime import time
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from accounts.validators import validate_iran_phone
from common.forms import RuleFormMixin
from common.geo import in_iran
from common.jalali import format_money
from common.textrules import RULES

from .models import (
    Product, Store, StoreCategory, StoreWeeklyHours,
    MAX_STORE_CATEGORIES,
)

MAX_PRICE = 1_000_000_000      # یک میلیارد تومان
MAX_STOCK = 100_000
MAX_MIN_ORDER = 100_000_000
MAX_FEE = 1_000_000
MAX_THRESHOLD = 100_000_000
MAX_RADIUS = 50


def _minutes(t):
  return t.hour * 60 + t.minute


def _intervals(opening, closing):
  """بازه‌ی شیفت روی خط ۰ تا ۱۴۴۰ دقیقه (شیفت عبوری از نیمه‌شب به دو بازه تقسیم می‌شود)."""
  o, c = _minutes(opening), _minutes(closing)
  return [(o, c)] if o < c else [(o, 1440), (0, c)]


def shifts_overlap(first, second):
  """آیا دو شیفت هم‌پوشانی دارند یا به هم چسبیده‌اند؟ (چسبیده = در واقع یک شیفت پیوسته)"""
  for s1, e1 in _intervals(*first):
    for s2, e2 in _intervals(*second):
      if s1 <= e2 and s2 <= e1:
        return True
  return False


class StoreRegisterForm(RuleFormMixin, forms.ModelForm):
  categories = forms.ModelMultipleChoiceField(
      queryset=StoreCategory.objects.none(),
      required=False,
      label='صنف‌های فروشگاه',
      widget=forms.CheckboxSelectMultiple(),
  )
  primary_category = forms.ModelChoiceField(
      queryset=StoreCategory.objects.none(),
      required=False,
      label='صنف اصلی فروشگاه',
      widget=forms.Select(attrs={'class': 'form-select'}),
  )

  rules = {
      'name': RULES['store_name'],
      'slug': RULES['slug'],
      'neighborhood': RULES['neighborhood'],
      'address': RULES['address'],
  }
  digit_fields = {'phone_number': 11}

  field_order = [
      'name', 'slug', 'neighborhood', 'address', 'latitude', 'longitude',
      'categories', 'primary_category', 'phone_number', 'is_open',
      'logo', 'min_order_amount',
      'delivery_mode', 'delivery_base_fee', 'delivery_fee_per_km',
      'free_delivery_threshold', 'delivery_radius_km',
  ]

  class Meta:
    model = Store
    fields = [
        'name', 'slug', 'neighborhood', 'address', 'latitude', 'longitude',
        'categories', 'primary_category', 'phone_number', 'is_open',
        'logo', 'min_order_amount',
        'delivery_mode', 'delivery_radius_km', 'delivery_base_fee', 'delivery_fee_per_km', 'free_delivery_threshold',
    ]
    labels = {
        'name': 'نام فروشگاه',
        'slug': 'شناسه متنی (نام لاتین در آدرس URL)',
        'neighborhood': 'محله / منطقه',
        'address': 'آدرس دقیق',
        'phone_number': 'شماره تماس فروشگاه',
        'is_open': 'فروشگاه سفارش جدید می‌پذیرد',
        'categories': 'صنف‌های فروشگاه',
        'primary_category': 'صنف اصلی فروشگاه',
        'opening_time': 'ساعت بازگشایی',
        'logo': 'لوگوی فروشگاه',
        'min_order_amount': 'حداقل مبلغ سفارش (تومان)',
        'delivery_mode': 'نوع ارسال',
        'delivery_radius_km': 'شعاع ارسال (کیلومتر)',
        'delivery_base_fee': 'هزینه‌ی پایه‌ی ارسال (تومان)',
        'delivery_fee_per_km': 'هزینه‌ی هر کیلومتر (تومان)',
        'free_delivery_threshold': 'ارسال رایگان برای خرید بالاتر از (تومان)',
    }
    help_texts = {
        'closing_time': 'اگر فروشگاه بعد از نیمه‌شب بسته می‌شود (مثلاً ۱۸:۰۰ تا ۰۲:۰۰) همان را وارد کنید.',
        'phone_number': '۱۱ رقم، مثلاً 02112345678 یا 09123456789',
        'is_open': 'در صورت خاموش بودن، فروشگاه حتی در ساعات کاری هفتگی نیز سفارش جدید نمی‌پذیرد.',
        'delivery_radius_km': 'اختیاری؛ خالی = بدون محدودیت. به مشتری‌های دورتر از این شعاع ارسال نمی‌کنید.',
        'delivery_base_fee': 'مبلغ ثابت هر سفارش. حداقل یکی از «هزینه‌ی پایه» یا «هزینه‌ی هر کیلومتر» باید بیشتر از صفر باشد.',
        'delivery_fee_per_km': 'به فاصله‌ی فروشگاه تا مقصد (خط مستقیم) ضرب و به هزینه‌ی پایه اضافه می‌شود.',
        'free_delivery_threshold': 'اختیاری؛ اگر خالی بماند، ارسال برای همه‌ی سفارش‌ها با هزینه است.',
    }
    widgets = {
        'name': forms.TextInput(
            attrs={'class': 'form-control', 'placeholder': 'مثلاً: سوپرمارکت بهار'}
        ),
        'slug': forms.TextInput(
            attrs={'class': 'form-control', 'placeholder': 'مثلاً: bahar-market'}
        ),
        'neighborhood': forms.TextInput(
            attrs={'class': 'form-control', 'placeholder': 'مثلاً: گلشهر'}
        ),
        'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        'latitude': forms.HiddenInput(),
        'longitude': forms.HiddenInput(),
        'phone_number': forms.TextInput(
            attrs={'class': 'form-control', 'placeholder': '02112345678'}
        ),
        'is_open': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        'logo': forms.FileInput(attrs={'class': 'form-control'}),
        'min_order_amount': forms.NumberInput(
            attrs={'class': 'form-control', 'placeholder': '0', 'min': 0, 'max': MAX_MIN_ORDER}
        ),
        'delivery_mode': forms.RadioSelect(),
        'delivery_radius_km': forms.NumberInput(
            attrs={'class': 'form-control', 'placeholder': 'مثلاً 3', 'min': 0.5, 'max': MAX_RADIUS, 'step': '0.5'}
        ),
        'delivery_base_fee': forms.NumberInput(
            attrs={'class': 'form-control', 'placeholder': '0', 'min': 0, 'max': MAX_FEE}
        ),
        'delivery_fee_per_km': forms.NumberInput(
            attrs={'class': 'form-control', 'placeholder': '0', 'min': 0, 'max': MAX_FEE}
        ),
        'free_delivery_threshold': forms.NumberInput(
            attrs={'class': 'form-control', 'placeholder': 'مثلاً 500000', 'min': 1, 'max': MAX_THRESHOLD}
        ),
    }

  def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    if self.instance and self.instance.pk:
      assigned_ids = self.instance.categories.values_list('pk', flat=True)
      allowed_categories = StoreCategory.objects.filter(
          Q(is_active=True) | Q(pk__in=assigned_ids)
      ).distinct()
    else:
      allowed_categories = StoreCategory.objects.filter(is_active=True)

    self.fields['categories'].queryset = allowed_categories

    if self.is_bound:
      key = self.add_prefix('categories')
      if hasattr(self.data, 'getlist'):
        selected_ids = self.data.getlist(key)
      else:
        value = self.data.get(key, [])
        selected_ids = value if isinstance(value, (list, tuple)) else [value]
      selected_ids = [v for v in selected_ids if str(v).isdigit()]
    else:
      selected_ids = (
          self.instance.categories.values_list('pk', flat=True)
          if self.instance and self.instance.pk else []
      )

    self.fields['primary_category'].queryset = allowed_categories.filter(
        pk__in=selected_ids
    )

    if not (self.instance and self.instance.pk):
      # فروشگاه جدید: عدد پیش‌فرض ۰ در کادرها نمایش داده نمی‌شود (تایپ عدد را گمراه می‌کند)
      for name in ('min_order_amount', 'delivery_base_fee', 'delivery_fee_per_km'):
        self.initial.pop(name, None)
        self.fields[name].initial = None
    self._init_weekly_hours_fields()

    if not (self.instance and self.instance.pk):
      self.fields['delivery_mode'].initial = Store.DELIVERY_PAID
    self.fields['min_order_amount'].required = False
    self.fields['delivery_mode'].choices = Store.DELIVERY_MODE_CHOICES      # بدون گزینه‌ی خالی
    for name in ('delivery_radius_km', 'delivery_base_fee', 'delivery_fee_per_km', 'free_delivery_threshold'):
      self.fields[name].required = False

  def _init_weekly_hours_fields(self):
    existing = {}
    if self.instance and self.instance.pk:
      existing = {
          row.day_of_week: row
          for row in self.instance.weekly_hours.all()
      }

    self.weekly_days = []

    for day, day_label in StoreWeeklyHours.DAY_CHOICES:
      row = existing.get(day)
      prefix = f'weekly_{day}_'

      status_initial = (
          row.status if row else StoreWeeklyHours.Status.REGULAR
      )
      shift_count_initial = (
          '2' if row and row.opening_time2 and row.closing_time2 else '1'
      )

      self.fields[prefix + 'status'] = forms.ChoiceField(
          choices=StoreWeeklyHours.Status.choices,
          label='وضعیت روز',
          required=True,
      )
      self.fields[prefix + 'shift_count'] = forms.ChoiceField(
          choices=(('1', 'یک شیفت'), ('2', 'دو شیفت')),
          label='تعداد شیفت',
          required=False,
      )

      for field_name in (
          'opening_time', 'closing_time',
          'opening_time2', 'closing_time2',
      ):
        self.fields[prefix + field_name] = forms.TimeField(
            required=False,
            label={
                'opening_time': 'شروع شیفت اول',
                'closing_time': 'پایان شیفت اول',
                'opening_time2': 'شروع شیفت دوم',
                'closing_time2': 'پایان شیفت دوم',
            }[field_name],
            input_formats=['%H:%M'],
            widget=forms.TimeInput(
                format='%H:%M',
                attrs={'type': 'time', 'class': 'form-control'},
            ),
        )

      self.initial[prefix + 'status'] = status_initial
      self.initial[prefix + 'shift_count'] = shift_count_initial

      for field_name in (
          'opening_time', 'closing_time',
          'opening_time2', 'closing_time2',
      ):
        self.initial[prefix + field_name] = (
            getattr(row, field_name, None) if row else
            (time(8, 0) if field_name == 'opening_time' else
             time(22, 0) if field_name == 'closing_time' else None)
        )

      self.weekly_days.append({
          'day': day,
          'label': day_label,
          'status': self[prefix + 'status'],
          'shift_count': self[prefix + 'shift_count'],
          'opening_time': self[prefix + 'opening_time'],
          'closing_time': self[prefix + 'closing_time'],
          'opening_time2': self[prefix + 'opening_time2'],
          'closing_time2': self[prefix + 'closing_time2'],
      })

  def save_weekly_hours(self, store):
    rows = []

    for data in self.cleaned_data['weekly_hours_data']:
      row = StoreWeeklyHours(store=store, **data)
      row.clean()
      rows.append(row)

    store.weekly_hours.all().delete()
    StoreWeeklyHours.objects.bulk_create(rows)

  def clean_phone_number(self):
    return validate_iran_phone(self.cleaned_data['phone_number'])

  def clean_min_order_amount(self):
    value = self.cleaned_data.get('min_order_amount') or Decimal(0)
    if value < 0 or value > MAX_MIN_ORDER:
      raise forms.ValidationError(f'عدد باید بین ۰ تا {format_money(MAX_MIN_ORDER)} باشد.')
    return value

  def clean_delivery_radius_km(self):
    value = self.cleaned_data.get('delivery_radius_km')
    if value is None:
      return None
    if value < Decimal('0.5') or value > MAX_RADIUS:
      raise forms.ValidationError(f'شعاع ارسال باید بین ۰٫۵ تا {MAX_RADIUS} کیلومتر باشد (یا خالی بگذارید).')
    return value

  def _clean_fee(self, name, maximum):
    value = self.cleaned_data.get(name)
    if value is None:
      return Decimal(0)
    if value < 0 or value > maximum:
      raise forms.ValidationError(f'عدد باید بین ۰ تا {format_money(maximum)} باشد.')
    return value

  def clean_delivery_base_fee(self):
    return self._clean_fee('delivery_base_fee', MAX_FEE)

  def clean_delivery_fee_per_km(self):
    return self._clean_fee('delivery_fee_per_km', MAX_FEE)

  def clean_free_delivery_threshold(self):
    value = self.cleaned_data.get('free_delivery_threshold')
    if not value:          # خالی یا صفر = ارسال رایگان ندارد
      return None
    if value < 0 or value > MAX_THRESHOLD:
      raise forms.ValidationError(f'عدد باید بین ۱ تا {format_money(MAX_THRESHOLD)} باشد (یا خالی بگذارید).')
    return value

  def clean(self):
    cd = super().clean()

    categories = cd.get('categories')
    primary_category = cd.get('primary_category')

    if categories is not None:
      if len(categories) > MAX_STORE_CATEGORIES:
        self.add_error(
            'categories',
            f'هر فروشگاه حداکثر می‌تواند {MAX_STORE_CATEGORIES} صنف داشته باشد.',
        )

      if not categories and (
          not self.instance.pk or self.instance.categories.exists()
      ):
        self.add_error('categories', 'حداقل یک صنف برای فروشگاه انتخاب کنید.')

      if categories and not primary_category:
        self.add_error('primary_category', 'صنف اصلی فروشگاه را انتخاب کنید.')
      elif primary_category and primary_category not in categories:
        self.add_error(
            'primary_category',
            'صنف اصلی باید یکی از صنف‌های انتخاب‌شده برای فروشگاه باشد.',
        )

    # نوع ارسال: رایگان ← هزینه‌ها پاک می‌شوند؛ با هزینه ← حداقل یک هزینه الزامی است
    mode = cd.get('delivery_mode')
    if mode == Store.DELIVERY_FREE:
      cd['delivery_base_fee'] = Decimal(0)
      cd['delivery_fee_per_km'] = Decimal(0)
      cd['free_delivery_threshold'] = None
      for name in ('delivery_base_fee', 'delivery_fee_per_km', 'free_delivery_threshold'):
        self.errors.pop(name, None)
    elif mode == Store.DELIVERY_PAID:
      if not cd.get('delivery_base_fee') and not cd.get('delivery_fee_per_km') \
          and 'delivery_base_fee' not in self.errors and 'delivery_fee_per_km' not in self.errors:
        self.add_error(
            'delivery_base_fee',
            'برای «ارسال با هزینه»، هزینه‌ی پایه یا هزینه‌ی هر کیلومتر را (بیشتر از صفر) وارد کنید؛ یا «ارسال رایگان» را انتخاب کنید.',
        )

    weekly_hours_data = []

    for day, _day_label in StoreWeeklyHours.DAY_CHOICES:
      prefix = f'weekly_{day}_'
      status = cd.get(prefix + 'status')
      shift_count = cd.get(prefix + 'shift_count') or '1'

      if not status:
        continue

      data = {
          'day_of_week': day,
          'status': status,
          'opening_time': cd.get(prefix + 'opening_time'),
          'closing_time': cd.get(prefix + 'closing_time'),
          'opening_time2': cd.get(prefix + 'opening_time2'),
          'closing_time2': cd.get(prefix + 'closing_time2'),
      }

      if status != StoreWeeklyHours.Status.REGULAR:
        data.update({
            'opening_time': None,
            'closing_time': None,
            'opening_time2': None,
            'closing_time2': None,
        })
      elif shift_count == '1':
        data['opening_time2'] = None
        data['closing_time2'] = None

      try:
        StoreWeeklyHours(**data).clean()
      except ValidationError as exc:
        error_dict = getattr(exc, 'message_dict', None)
        if error_dict:
          for model_field, messages in error_dict.items():
            form_field = prefix + model_field
            if form_field in self.fields:
              for message in messages:
                self.add_error(form_field, message)
            else:
              for message in messages:
                self.add_error(prefix + 'status', message)
        else:
          self.add_error(prefix + 'status', exc)

      weekly_hours_data.append(data)

    if len(weekly_hours_data) == 7:
      cd['weekly_hours_data'] = weekly_hours_data
    else:
      self.add_error(None, 'تنظیم ساعات کاری هر هفت روز هفته الزامی است.')

    lat, lng = cd.get('latitude'), cd.get('longitude')
    if lat is None or lng is None:
      self.add_error('latitude', 'انتخاب موقعیت فروشگاه روی نقشه الزامی است.')
    elif not in_iran(lat, lng):
      self.add_error('latitude', 'موقعیت خارج از محدوده‌ی ایران است.')
    return cd


class StoreEditForm(StoreRegisterForm):
  """ویرایش مشخصات، ساعت کاری و کلید باز/بسته (شناسه‌ی آدرس slug ثابت می‌ماند)."""

  class Meta(StoreRegisterForm.Meta):
    fields = [
        'name', 'neighborhood', 'address', 'latitude', 'longitude',
        'categories', 'primary_category', 'phone_number', 'is_open',
        'logo', 'min_order_amount',
        'delivery_mode', 'delivery_radius_km', 'delivery_base_fee', 'delivery_fee_per_km', 'free_delivery_threshold',
    ]
    labels = {
        **StoreRegisterForm.Meta.labels,
        'is_open': 'فروشگاه سفارش جدید می‌پذیرد',
    }
    widgets = {
        **StoreRegisterForm.Meta.widgets,
        'is_open': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    }

  field_order = [
      'name', 'neighborhood', 'address', 'latitude', 'longitude',
      'categories', 'primary_category', 'phone_number',
      'is_open', 'logo', 'min_order_amount',
      'delivery_mode', 'delivery_base_fee', 'delivery_fee_per_km', 'free_delivery_threshold', 'delivery_radius_km',
  ]
  rules = {k: v for k, v in StoreRegisterForm.rules.items() if k != 'slug'}


class ProductForm(RuleFormMixin, forms.ModelForm):
  rules = {
      'name': RULES['product_name'],
      'description': RULES['description'],
  }

  def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    if not (self.instance and self.instance.pk):
      self.initial.pop('stock', None)     # محصول جدید: موجودی اولیه‌ی «۰» نمایش داده نمی‌شود (باید وارد شود)
      self.fields['stock'].initial = None
    self.fields['stock'].required = True

  class Meta:
    model = Product
    # اضافه شدن category و stock به فیلدهای فرم
    fields = [
        'category',
        'name',
        'price',
        'stock',
        'description',
        'image',
        'is_active',
    ]
    labels = {
        'category': 'دسته‌بندی',
        'name': 'نام محصول',
        'price': 'قیمت (تومان)',
        'stock': 'تعداد موجودی در انبار',  # لیبل فیلد موجودی
        'description': 'توضیحات',
        'image': 'تصویر محصول',
        'is_active': 'فعال / نمایش در سایت',
    }
    widgets = {
        'category': forms.Select(attrs={'class': 'form-select'}),
        'name': forms.TextInput(
            attrs={
                'class': 'form-control',
                'placeholder': 'مثلاً: گوجه‌فرنگی تازه',
            }
        ),
        'price': forms.NumberInput(
            attrs={'class': 'form-control', 'placeholder': 'مثلاً: ۲۵۰۰۰', 'min': 1, 'max': MAX_PRICE}
        ),
        'stock': forms.NumberInput(
            attrs={'class': 'form-control', 'min': '0', 'max': MAX_STOCK, 'placeholder': 'مثلاً: ۵۰'}
        ),  # ویجت فیلد موجودی
        'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        'image': forms.FileInput(attrs={'class': 'form-control'}),
        'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    }

  def clean_price(self):
    price = self.cleaned_data['price']
    if price < 1 or price > MAX_PRICE:
      raise forms.ValidationError(f'قیمت باید بین ۱ تا {format_money(MAX_PRICE)} تومان باشد.')
    return price

  def clean_stock(self):
    stock = self.cleaned_data['stock']
    if stock > MAX_STOCK:
      raise forms.ValidationError(f'موجودی نباید بیشتر از {format_money(MAX_STOCK)} باشد.')
    return stock



class StoreMemberAddForm(forms.Form):
  mobile = forms.CharField(
      max_length=20,
      label="شماره موبایل کاربر",
      widget=forms.TextInput(attrs={
          "class": "form-control",
          "dir": "ltr",
          "placeholder": "09123456789",
          "autocomplete": "off",
      }),
  )
  role = forms.ChoiceField(
      choices=[
          ("MANAGER", "مدیر"),
          ("STAFF", "کارمند"),
      ],
      label="نقش",
      widget=forms.Select(attrs={"class": "form-select"}),
  )


class StoreMemberRoleForm(forms.Form):
  role = forms.ChoiceField(
      choices=[
          ("MANAGER", "مدیر"),
          ("STAFF", "کارمند"),
      ],
      label="نقش",
      widget=forms.Select(attrs={"class": "form-select"}),
  )


class StoreOwnershipTransferForm(forms.Form):
  mobile = forms.CharField(
      max_length=20,
      label="شماره موبایل مالک جدید",
      widget=forms.TextInput(attrs={
          "class": "form-control",
          "dir": "ltr",
          "placeholder": "09123456789",
          "autocomplete": "off",
      }),
  )
