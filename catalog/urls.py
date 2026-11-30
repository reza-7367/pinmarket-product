from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("products/create/", views.product_create, name="product_create"),
]
