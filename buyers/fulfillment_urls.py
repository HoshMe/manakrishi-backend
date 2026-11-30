from django.urls import path
from . import fulfillment_views as fv

urlpatterns = [
    # FPO order management
    path('fpo/orders/', fv.fpo_orders),
    path('fpo/orders/<int:order_id>/', fv.fpo_order_detail),
    path('fpo/orders/<int:order_id>/dispatch/', fv.fpo_record_dispatch),
    path('fpo/dispatches/<int:dispatch_id>/', fv.fpo_dispatch_detail),
    path('fpo/dispatches/<int:dispatch_id>/status/', fv.fpo_update_dispatch_status),
    path('fpo/dispatches/<int:dispatch_id>/delivery/', fv.fpo_record_delivery),

    # Buyer fulfillment views
    path('buyer/orders/<int:order_id>/fulfillment/', fv.buyer_order_fulfillment),
    path('buyer/dispatches/<int:dispatch_id>/', fv.buyer_dispatch_detail),
    path('buyer/deliveries/<int:delivery_id>/confirm/', fv.buyer_confirm_delivery),

    # Admin
    path('admin/orders/', fv.admin_orders),
    path('admin/orders/<int:order_id>/', fv.admin_order_detail),
]
