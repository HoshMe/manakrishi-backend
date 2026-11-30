from django.urls import path
from . import views

urlpatterns = [
    # Input marketplace
    path('input-categories/', views.input_categories),
    path('products/', views.products),
    path('products/mine/', views.my_products),
    path('products/<int:pk>/', views.product_detail),
    path('product-orders/', views.product_orders),
    path('product-orders/<int:pk>/', views.product_order_detail),
    # Farmer produce
    path('crop-categories/', views.crop_categories),
    path('crop-varieties/', views.crop_varieties),
    path('produce/', views.produce_listings),
    path('produce/mine/', views.my_produce_listings),
    path('produce/<int:pk>/', views.produce_listing_detail),
    path('produce/<int:pk>/price-history/', views.produce_price_history),
    # Phase 04
    path('produce/<int:pk>/inventory/', views.update_inventory),
    path('produce/<int:pk>/price/', views.update_price),
    path('produce/<int:pk>/images/', views.produce_images),
    path('produce/<int:pk>/stock-history/', views.produce_stock_history),
    path('farmer/dashboard/', views.farmer_dashboard),
    path('farmer/orders/', views.farmer_orders),
    path('farmer/earnings/', views.farmer_earnings),
    path('farmer/dealer/', views.my_dealer),
]
