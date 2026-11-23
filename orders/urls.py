from django.urls import path
from . import views

app_name = 'orders'

urlpatterns = [
    path('create/', views.order_create, name='order_create'),
    path('track/', views.order_track, name='order_track'),
    path('payment/<int:order_id>/', views.simulate_payment, name='simulate_payment'),
    path('vendor/order/<int:vendor_order_id>/status/', views.vendor_order_status, name='vendor_order_status'),
    path('my-orders/', views.my_orders, name='my_orders'),
    path('vendor-orders/<slug:store_slug>/', views.vendor_order_list, name='vendor_order_list'),
    path('detail/<int:order_id>/', views.order_detail, name='order_detail'),
    path('vendor-order-detail/<int:vendor_order_id>/', views.vendor_order_detail, name='vendor_order_detail'),
]