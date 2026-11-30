from django.urls import path
from . import views

urlpatterns = [
    path('dashboard/', views.admin_dashboard),
    path('dashboard/trends/', views.admin_dashboard_trends),
    path('users/', views.admin_users),
    path('users/<int:user_id>/', views.admin_user_detail),
    path('users/<int:user_id>/toggle-active/', views.admin_toggle_user_active),
    path('collections/', views.admin_collections),
    path('collections/<int:collection_id>/', views.admin_collection_detail),
    path('produce/', views.admin_produce_listings),
    path('products/', views.admin_input_products),
    path('products/<int:product_id>/toggle-status/', views.admin_toggle_product_status),
    path('product-orders/', views.admin_product_orders),
    path('fpo/', views.admin_fpo_list),
    path('fpo-handover/', views.admin_fpo_handover),
    path('inventory/', views.admin_inventory_lots),
    path('dealer-network/', views.admin_dealer_network),
    path('dispatch/', views.admin_dispatch_delivery),
    path('machines/<int:machine_id>/toggle-active/', views.admin_toggle_machine_active),
    path('machine-blocked-dates/', views.admin_machine_blocked_dates),
    path('notifications/', views.admin_notifications),
    path('audit-logs/', views.admin_audit_logs),
    path('settings/', views.admin_settings),
]
