from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.views.decorators.http import require_GET, require_POST

from accounts.validators import normalize_mobile_e164
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from .forms import (
    ProductForm,
    StoreEditForm,
    StoreRegisterForm,
    StoreMemberAddForm,
    StoreMemberRoleForm,
    StoreOwnershipTransferForm,
)
from .location import rank_stores
from .location_views import location_context, parse_radius
from .models import Product, Store, StoreCategory, StoreEditRequest, StoreMembership, Vendor
from .permissions import (
    ALL_ROLES,
    MANAGER_ROLES,
    get_store_membership_or_404,
    get_user_store_or_404,
)
from .services import (
    create_store,
    add_store_member,
    reactivate_store_member,
    update_store_member_role,
    deactivate_store_member,
    transfer_store_ownership,
    submit_store_edit_request,
)


User = get_user_model()
OWNER_ROLE = (StoreMembership.Role.OWNER,)


def store_list(request):
  query = request.GET.get('q')
  stores = Store.objects.filter(is_active=True)
  selected_category = request.GET.get('category', '').strip()
  categories = StoreCategory.objects.filter(is_active=True)

  if selected_category:
    stores = stores.filter(
        categories__slug=selected_category,
        categories__is_active=True,
    ).distinct()

  products = None

  # اگر کاربر چیزی جستجو کرده بود، محصولات تمام فروشگاه‌ها را فیلتر کن
  if query:
    products = Product.objects.filter(store__is_active=True, is_active=True).filter(
        Q(name__icontains=query) | Q(description__icontains=query)
    )

  # موقعیت فعال مشتری: فروشگاه‌ها بر اساس بازبودن و نزدیکی مرتب می‌شوند
  location = location_context(request)
  radius = parse_radius(request.GET.get('r'))
  stores = rank_stores(stores, location['active_location'], radius)

  context = {
      'stores': stores,
      'products': products,
      'query': query,
      'radius': radius,
      'categories': categories,
      'selected_category': selected_category,
      **location,
  }
  return render(request, 'stores/store_list.html', context)


def store_detail(request, slug):
  # نمایش جزئیات فروشگاه بر اساس slug
  store = get_object_or_404(Store, slug=slug, is_active=True)
  products = store.products.filter(is_active=True)

  # دریافت کلمه جستجو شده از طریق متد GET
  query = request.GET.get('q')
  if query:
    products = products.filter(
        Q(name__icontains=query) | Q(description__icontains=query)
    )

  context = {
      'store': store,
      'products': products,
      'query': query,  # برای حفظ کلمه جستجو شده داخل باکس اینپوت
  }
  return render(request, 'stores/store_detail.html', context)


@login_required
def store_register(request):
  if request.method == 'POST':
    form = StoreRegisterForm(request.POST, request.FILES)
    if form.is_valid():
      with transaction.atomic():
        vendor, created = Vendor.objects.get_or_create(
            user=request.user,
            defaults={
                'name': request.user.get_full_name() or request.user.mobile
            },
        )

        store_data = {
            field: form.cleaned_data[field]
            for field in form.Meta.fields
        }

        create_store(
            actor=request.user,
            vendor=vendor,
            weekly_hours_data=form.cleaned_data['weekly_hours_data'],
            **store_data,
        )

      return redirect('accounts:profile')
  else:
    form = StoreRegisterForm()

  return render(request, 'stores/store_register.html', {'form': form})


@login_required
def vendor_dashboard(request):
  memberships = list(
      StoreMembership.objects.filter(
          user=request.user,
          is_active=True,
      ).filter(
          Q(
              role__in=(
                  StoreMembership.Role.MANAGER,
                  StoreMembership.Role.STAFF,
              )
          )
          | Q(
              role=StoreMembership.Role.OWNER,
              store__vendor__user_id=request.user.pk,
          )
      ).select_related('store').order_by('store__name')
  )

  if not memberships:
    has_membership = StoreMembership.objects.filter(
        user=request.user,
        is_active=True,
    ).exists()

    if has_membership:
      return redirect('accounts:profile')

    return redirect('stores:store_register')

  store_slug = request.GET.get('store')

  if store_slug:
    store = get_user_store_or_404(
        request.user, store_slug, roles=ALL_ROLES
    )
  elif len(memberships) == 1:
    store = memberships[0].store
  else:
    return render(
        request,
        'stores/select_store.html',
        {'memberships': memberships},
    )

  current_membership = next(
      (membership for membership in memberships
       if membership.store_id == store.pk),
      None,
  )
  can_manage_store = bool(
      current_membership and current_membership.role in MANAGER_ROLES
  )

  if can_manage_store:
    product_query = (request.GET.get('pq') or '').strip()
    products = store.products.select_related('category').order_by('name')

    if product_query:
      products = products.filter(name__icontains=product_query)

    products = list(products)

    grouped = {}
    for product in products:
      grouped.setdefault(product.category, []).append(product)

    product_groups = [
        {'category': category, 'products': items}
        for category, items in sorted(
            grouped.items(),
            key=lambda kv: (kv[0] is None, kv[0].name if kv[0] else '')
        )
    ]
  else:
    product_query = ''
    products = []
    product_groups = []

  context = {
      'store': store,
      'products': products,
      'product_groups': product_groups,
      'product_query': product_query,
      'current_membership': current_membership,
      'can_manage_store': can_manage_store,
      'orders_count': store.vendor_orders.filter(
          order__paid=True,
          status__in=('pending', 'processing'),
      ).count(),
  }

  return render(request, 'stores/vendor_dashboard.html', context)


def _resolve_managed_store(request):
  memberships = list(
      StoreMembership.objects.filter(
          user=request.user,
          is_active=True,
      ).filter(
          Q(role=StoreMembership.Role.MANAGER)
          | Q(
              role=StoreMembership.Role.OWNER,
              store__vendor__user_id=request.user.pk,
          )
      ).select_related('store').order_by('store__name')
  )

  if not memberships:
    has_membership = StoreMembership.objects.filter(
        user=request.user,
        is_active=True,
    ).exists()

    if has_membership:
      return None, redirect('accounts:profile')

    return None, redirect('stores:store_register')

  store_slug = request.GET.get('store') or request.POST.get('store')

  if store_slug:
    return get_user_store_or_404(
        request.user, store_slug, roles=MANAGER_ROLES
    ), None

  if len(memberships) == 1:
    return memberships[0].store, None

  return None, redirect('stores:vendor_dashboard')


@login_required
def store_edit(request):
  store, response = _resolve_managed_store(request)
  if response:
    return response

  if request.method == 'POST':
    form = StoreEditForm(request.POST, request.FILES, instance=store)
    if form.is_valid():
      approval_error = None
      weekly_hours_changed = any(
          field.startswith('weekly_')
          for field in form.changed_data
      )
      operational_changed = (
          weekly_hours_changed or 'is_open' in form.changed_data
      )
      edit_request = None

      with transaction.atomic():
        locked_store = Store.objects.select_for_update().get(pk=store.pk)

        # تنظیمات عملیاتی مستقل از تأیید ادمین ذخیره می‌شوند.
        if 'is_open' in form.changed_data:
          locked_store.is_open = form.cleaned_data['is_open']
          locked_store.save(update_fields=['is_open'])

        if weekly_hours_changed:
          form.save_weekly_hours(locked_store)

        # خطای درخواست تأیید نباید تغییرات عملیاتی را rollback کند.
        try:
          edit_request = submit_store_edit_request(
              actor=request.user,
              store=locked_store,
              cleaned_data=form.cleaned_data,
              changed_fields=form.changed_data,
          )
        except ValidationError as exc:
          approval_error = exc

      if approval_error:
        form.add_error(None, approval_error)
        if operational_changed:
          messages.success(
              request,
              "تنظیمات عملیاتی ذخیره شد؛ اما درخواست تغییر مشخصات ثبت نشد.",
          )
        return render(
            request,
            'stores/store_register.html',
            {'form': form, 'editing': True, 'store': store},
        )

      if edit_request:
        if operational_changed:
          messages.success(
              request,
              "تنظیمات عملیاتی ذخیره شد و سایر تغییرات برای بررسی مدیر ارسال شد.",
          )
        else:
          messages.success(
              request,
              "تغییرات فروشگاه برای بررسی مدیر ارسال شد.",
          )
      elif operational_changed:
        messages.success(
            request,
            "تنظیمات عملیاتی فروشگاه ذخیره شد.",
        )
      else:
        messages.info(request, "تغییری برای ذخیره وجود نداشت.")

      return redirect(
          f"{reverse('stores:vendor_dashboard')}?store={store.slug}"
      )
  else:
    form = StoreEditForm(instance=store)

  return render(
      request,
      'stores/store_register.html',
      {'form': form, 'editing': True, 'store': store},
  )


@login_required
def add_product(request):
  store, response = _resolve_managed_store(request)
  if response:
    return response

  if request.method == 'POST':
    form = ProductForm(request.POST, request.FILES)
    if form.is_valid():
      product = form.save(commit=False)
      product.store = store
      product.save()
      return redirect(
          f"{reverse('stores:vendor_dashboard')}?store={store.slug}"
      )
  else:
    form = ProductForm()

  return render(
      request,
      'stores/add_product.html',
      {'form': form, 'store': store},
  )



def product_detail(request, product_id):
  # نمایش صفحه جزئیات محصول (مورد نیاز برای سبد خرید)
  product = get_object_or_404(
      Product, id=product_id, is_active=True, store__is_active=True
  )
  related_products = Product.objects.filter(
      store=product.store, is_active=True
  ).exclude(id=product.id)[:4]

  context = {
      'product': product,
      'related_products': related_products,
  }
  return render(request, 'stores/product_detail.html', context)


@login_required
def product_edit(request, product_id):
  selected_store_slug = (
      request.GET.get('store') or request.POST.get('store')
  )

  product = get_object_or_404(
      Product,
      id=product_id,
      store__slug=selected_store_slug,
  )

  get_store_membership_or_404(
      request.user,
      product.store,
      roles=MANAGER_ROLES,
  )

  if request.method == 'POST':
    form = ProductForm(request.POST, request.FILES, instance=product)
    if form.is_valid():
      form.save()
      return redirect(
          f"{reverse('stores:vendor_dashboard')}?store={product.store.slug}"
      )
  else:
    form = ProductForm(instance=product)

  context = {
      'form': form,
      'product': product,
      'store': product.store,
  }
  return render(request, 'stores/product_edit.html', context)



# ---------------------------------------------------------------------
# Store membership management — OWNER only
# ---------------------------------------------------------------------

def _owner_store_or_redirect(request):
  store_slug = request.GET.get('store') or request.POST.get('store')

  if not store_slug:
    return None, redirect('stores:vendor_dashboard')

  store = get_user_store_or_404(
      request.user,
      store_slug,
      roles=OWNER_ROLE,
  )
  return store, None


def _member_management_url(store):
  return f"{reverse('stores:store_members')}?store={store.slug}"


def _report_form_error(request, form):
  errors = []
  for field_errors in form.errors.values():
    errors.extend(str(error) for error in field_errors)

  messages.error(
      request,
      "اطلاعات ارسالی معتبر نیست: " + "، ".join(errors),
  )


def _report_validation_error(request, error):
  messages.error(request, "عملیات انجام نشد: " + "، ".join(error.messages))


@login_required
def store_members(request):
  store, response = _owner_store_or_redirect(request)
  if response:
    return response

  memberships = store.memberships.select_related(
      'user'
  ).order_by('-is_active', 'role', 'user__mobile')

  return render(
      request,
      'stores/store_members.html',
      {
          'store': store,
          'memberships': memberships,
          'add_form': StoreMemberAddForm(),
          'transfer_form': StoreOwnershipTransferForm(),
      },
  )


@login_required
@require_POST
def store_member_add(request):
  store, response = _owner_store_or_redirect(request)
  if response:
    return response

  form = StoreMemberAddForm(request.POST)

  if not form.is_valid():
    _report_form_error(request, form)
    return redirect(_member_management_url(store))

  try:
    add_store_member(
        actor=request.user,
        store=store,
        mobile=form.cleaned_data['mobile'],
        role=form.cleaned_data['role'],
    )
  except ValidationError as error:
    _report_validation_error(request, error)
  else:
    messages.success(request, "عضو جدید با موفقیت به فروشگاه اضافه شد.")

  return redirect(_member_management_url(store))


@login_required
@require_POST
def store_member_reactivate(request, member_user_id):
  store, response = _owner_store_or_redirect(request)
  if response:
    return response

  member_user = get_object_or_404(User, pk=member_user_id)

  try:
    reactivate_store_member(
      actor=request.user,
      store=store,
      member_user=member_user,
    )
  except ValidationError as error:
    _report_validation_error(request, error)
  else:
    messages.success(
      request,
      "عضویت کاربر با حفظ نقش قبلی با موفقیت فعال شد.",
    )

  return redirect(_member_management_url(store))


@login_required
@require_POST
def store_member_role(request, member_user_id):
  store, response = _owner_store_or_redirect(request)
  if response:
    return response

  member_user = get_object_or_404(User, pk=member_user_id)
  form = StoreMemberRoleForm(request.POST)

  if not form.is_valid():
    _report_form_error(request, form)
    return redirect(_member_management_url(store))

  try:
    update_store_member_role(
        actor=request.user,
        store=store,
        member_user=member_user,
        role=form.cleaned_data['role'],
    )
  except ValidationError as error:
    _report_validation_error(request, error)
  else:
    messages.success(request, "نقش عضو با موفقیت تغییر کرد.")

  return redirect(_member_management_url(store))


@login_required
@require_POST
def store_member_deactivate(request, member_user_id):
  store, response = _owner_store_or_redirect(request)
  if response:
    return response

  member_user = get_object_or_404(User, pk=member_user_id)

  try:
    deactivate_store_member(
        actor=request.user,
        store=store,
        member_user=member_user,
    )
  except ValidationError as error:
    _report_validation_error(request, error)
  else:
    messages.success(request, "عضویت کاربر غیرفعال شد؛ سابقه آن حفظ شده است.")

  return redirect(_member_management_url(store))


@login_required
@require_POST
def store_transfer_ownership(request):
  store, response = _owner_store_or_redirect(request)
  if response:
    return response

  form = StoreOwnershipTransferForm(request.POST)

  if not form.is_valid():
    _report_form_error(request, form)
    return redirect(_member_management_url(store))

  try:
    normalized_mobile = normalize_mobile_e164(
        form.cleaned_data['mobile']
    )

    new_owner = User.objects.filter(
        mobile=normalized_mobile,
        is_active=True,
    ).first()

    if new_owner is None:
      raise ValidationError(
          "کاربر فعالی با این شماره موبایل در پین‌مارکت ثبت‌نام نکرده است."
      )

    transfer_store_ownership(
        actor=request.user,
        store=store,
        new_owner=new_owner,
    )

  except ValidationError as error:
    _report_validation_error(request, error)
    return redirect(_member_management_url(store))

  messages.success(
      request,
      "مالکیت فروشگاه با موفقیت منتقل شد. دسترسی شما به‌عنوان مالک پایان یافت.",
  )
  return redirect('accounts:profile')
