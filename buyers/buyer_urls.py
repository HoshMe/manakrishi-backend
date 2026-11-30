from django.urls import path
from . import buyer_views as bv

urlpatterns = [
    # Profile & verification
    path('profile/', bv.buyer_profile),
    path('profile/update/', bv.buyer_profile_update),
    path('profile/submit/', bv.buyer_submit_verification),
    path('verification-status/', bv.buyer_verification_status),
    path('documents/', bv.buyer_documents),

    # Dashboard
    path('dashboard/', bv.buyer_dashboard),

    # Marketplace discovery
    path('marketplace/', bv.buyer_marketplace),
    path('marketplace/categories/', bv.buyer_marketplace_categories),
    path('marketplace/<int:lot_id>/', bv.buyer_marketplace_detail),

    # Requirements
    path('requirements/', bv.buyer_requirements),
    path('requirements/<int:req_id>/', bv.buyer_requirement_detail),
    path('requirements/<int:req_id>/publish/', bv.buyer_requirement_publish),
    path('requirements/<int:req_id>/cancel/', bv.buyer_requirement_cancel),

    # Offers & negotiation
    path('offers/', bv.buyer_offers),
    path('offers/direct/', bv.buyer_create_direct_offer),
    path('offers/<int:offer_id>/', bv.buyer_offer_detail),
    path('offers/<int:offer_id>/counter/', bv.buyer_offer_counter),
    path('offers/<int:offer_id>/accept/', bv.buyer_offer_accept),
    path('offers/<int:offer_id>/reject/', bv.buyer_offer_reject),
    path('offers/<int:offer_id>/withdraw/', bv.buyer_offer_withdraw),

    # Orders
    path('orders/', bv.buyer_orders),
    path('orders/<int:order_id>/', bv.buyer_order_detail),
    path('orders/<int:order_id>/cancel/', bv.buyer_order_cancel),

    # Admin
    path('admin/buyers/', bv.admin_buyer_list),
    path('admin/buyers/review/', bv.admin_buyer_review),
]
