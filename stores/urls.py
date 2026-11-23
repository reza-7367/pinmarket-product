from django.urls import path
from . import location_views, views

app_name = 'stores'

urlpatterns = [
    path('', views.store_list, name='store_list'),
    path('map/', location_views.store_map, name='store_map'),
    path('api/nearby/', location_views.nearby_json, name='nearby_json'),
    path('location/set/', location_views.set_location, name='set_location'),
    path('location/clear/', location_views.clear_location, name='clear_location'),
    path('register/', views.store_register, name='store_register'),  # مسیر ثبت‌نام فروشگاه
    path('dashboard/', views.vendor_dashboard, name='vendor_dashboard'),  # مسیر پنل فروشنده
    path('dashboard/members/', views.store_members, name='store_members'),
    path('dashboard/members/add/', views.store_member_add, name='store_member_add'),
    path('dashboard/members/<int:member_user_id>/role/', views.store_member_role, name='store_member_role'),
    path('dashboard/members/<int:member_user_id>/reactivate/', views.store_member_reactivate, name='store_member_reactivate'),
    path('dashboard/members/<int:member_user_id>/deactivate/', views.store_member_deactivate, name='store_member_deactivate'),
    path('dashboard/transfer-ownership/', views.store_transfer_ownership, name='store_transfer_ownership'),
    path('dashboard/edit/', views.store_edit, name='store_edit'),
    path('store/<slug:slug>/', views.store_detail, name='store_detail'), 
    path('dashboard/add-product/', views.add_product, name='add_product'),
    path('product/<int:product_id>/', views.product_detail, name='product_detail'),
    path('product/<int:product_id>/edit/',views.product_edit,name='product_edit',),
]