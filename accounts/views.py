from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from cart.cart import merge_carts_on_login
from .forms import UserRegisterForm, UserLoginForm, UserProfileEditForm, UserAddressForm
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import UserAddress
from stores.models import StoreMembership

def _safe_next(request, default='stores:store_list'):
    """فقط به آدرس‌های داخلی همین سایت ریدایرکت می‌کند (جلوگیری از Open Redirect)."""
    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(next_url)
    return redirect(default)


def register_view(request):
    if request.method == 'POST':
        form = UserRegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            guest_cart = request.session.get('cart', {})
            login(request, user)  # لاگین خودکار کاربر جدید
            merge_carts_on_login(request, guest_cart)
            return _safe_next(request)
    else:
        form = UserRegisterForm()
    return render(request, 'accounts/register.html', {'form': form})


def login_view(request):
    if request.method == 'POST':
        form = UserLoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            
            # سبد خریدِ زمان مهمانی را قبل از لاگین نگه می‌داریم و با سبد ذخیره‌شده‌ی کاربر (در دیتابیس) ادغام می‌کنیم
            guest_cart = request.session.get('cart', {})
            login(request, user)
            merge_carts_on_login(request, guest_cart)
            return _safe_next(request)
    else:
        form = UserLoginForm()
        
    return render(request, 'accounts/login.html', {'form': form})


@require_POST
def logout_view(request):
    # سبد خرید کاربر لاگین‌شده در دیتابیس ذخیره است و با خروج از بین نمی‌رود
    logout(request)
    return redirect('stores:store_list')


@login_required
def profile_view(request):
    form = UserProfileEditForm(instance=request.user)
    address_form = UserAddressForm()
    edit_address_forms = {}   # شناسه‌ی آدرس ← فرمِ دارای خطا
    open_modal = None         # اگر فرمی خطا داشت، همان مودال دوباره باز می‌شود

    if request.method == 'POST':
        # ۱. ویرایش مشخصات شخصی
        if 'edit_profile_submit' in request.POST:
            form = UserProfileEditForm(request.POST, instance=request.user)
            if form.is_valid():
                form.save()
                messages.success(request, 'اطلاعات شخصی با موفقیت به‌روزرسانی شد!')
                return redirect('accounts:profile')
            open_modal = 'editProfileModal'

        # ۲. ثبت آدرس جدید
        elif 'add_address_submit' in request.POST:
            address_form = UserAddressForm(request.POST)
            if address_form.is_valid():
                new_address = address_form.save(commit=False)
                new_address.user = request.user
                if new_address.is_default:
                    request.user.addresses.all().update(is_default=False)
                new_address.save()
                messages.success(request, 'آدرس جدید با موفقیت ثبت شد!')
                return redirect('accounts:profile')
            open_modal = 'addAddressModal'

        # ۳. ویرایش آدرس موجود
        elif 'edit_address_submit' in request.POST:
            address_id = request.POST.get('address_id')
            address_instance = get_object_or_404(UserAddress, id=address_id, user=request.user)
            edit_form = UserAddressForm(
                request.POST, instance=address_instance, auto_id=f'edit{address_instance.id}_%s'
            )
            if edit_form.is_valid():
                edited_address = edit_form.save(commit=False)
                if edited_address.is_default:
                    request.user.addresses.all().exclude(id=address_instance.id).update(is_default=False)
                edited_address.save()
                messages.success(request, 'آدرس با موفقیت ویرایش شد!')
                return redirect('accounts:profile')
            edit_address_forms[address_instance.id] = edit_form
            open_modal = f'editAddressModal{address_instance.id}'

    owner_memberships = StoreMembership.objects.filter(
        user=request.user,
        is_active=True,
        role=StoreMembership.Role.OWNER,
        store__vendor__user_id=request.user.pk,
    ).select_related('store')

    pending_stores = owner_memberships.filter(
        store__is_active=False
    ).select_related('store').order_by('store__name')

    has_pending_store = pending_stores.exists()

    approved_stores = owner_memberships.filter(
        store__is_active=True
    ).select_related('store').order_by('store__name')

    has_approved_store = approved_stores.exists()

    other_store_memberships = StoreMembership.objects.filter(
        user=request.user,
        is_active=True,
    ).exclude(
        role=StoreMembership.Role.OWNER,
    ).select_related('store').order_by('store__name')

    addresses = list(request.user.addresses.all())
    # برای هر آدرس یک فرم (با خطا اگر ویرایشش ناموفق بود) تا خطاها داخل مودال نمایش داده شوند
    address_items = [
        (a, edit_address_forms.get(a.id) or UserAddressForm(instance=a, auto_id=f'edit{a.id}_%s'))
        for a in addresses
    ]

    context = {
        'addresses': addresses,
        'address_items': address_items,
        'form': form,
        'address_form': address_form,
        'open_modal': open_modal,
        'has_pending_store': has_pending_store,
        'pending_stores': pending_stores,
        'has_approved_store': has_approved_store,
        'approved_stores': approved_stores,
        'other_store_memberships': other_store_memberships,
    }
    return render(request, 'accounts/profile.html', context)


@login_required
@require_POST
def delete_address(request, address_id):
    address = get_object_or_404(UserAddress, id=address_id, user=request.user)
    address.delete()
    messages.success(request, 'آدرس با موفقیت حذف شد.')
    return redirect('accounts:profile')