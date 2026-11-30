from django.urls import path
from . import fpo_views as fv
from . import views
from buyers import fpo_marketplace_views as fm

urlpatterns = [
    # Existing Phase 02 endpoints
    path('profile/', views.fpo_profile),
    path('profile/<int:pk>/', views.fpo_profile_update),
    path('profiles/', views.fpo_profiles_list),
    path('documents/', views.fpo_documents),
    path('villages/', views.fpo_villages),
    path('dealers/', views.fpo_dealers),
    path('collections/', views.fpo_collections),
    path('collections/<int:pk>/', views.fpo_collection_detail),
    path('collections/<int:collection_pk>/items/<int:item_pk>/', views.fpo_collection_item_update),

    # Phase 07 — Dashboard & Network
    path('dashboard/', fv.fpo_dashboard),
    path('network/villages/', fv.fpo_network_villages),
    path('network/dealers/', fv.fpo_network_dealers),
    path('network/farmers/', fv.fpo_network_farmers),

    # Phase 07 — Handover lifecycle
    path('handovers/', fv.fpo_handovers),
    path('handovers/<int:handover_id>/', fv.fpo_handover_detail),
    path('handovers/<int:handover_id>/receive/', fv.fpo_handover_receive),
    path('handovers/<int:handover_id>/inspect/', fv.fpo_handover_inspect),
    path('handovers/<int:handover_id>/finalize/', fv.fpo_handover_finalize),

    # Phase 07 — Warehouse
    path('warehouses/', fv.fpo_warehouses),
    path('warehouses/<int:warehouse_id>/', fv.fpo_warehouse_detail),

    # Phase 07 — Inventory
    path('inventory/', fv.fpo_inventory),
    path('inventory/consolidated/', fv.fpo_inventory_consolidated),
    path('inventory/stock-readiness/', fv.fpo_stock_readiness),
    path('inventory/movements/', fv.fpo_inventory_movements),
    path('inventory/<int:lot_id>/', fv.fpo_inventory_detail),
    path('inventory/<int:lot_id>/adjust/', fv.fpo_inventory_adjust),
    path('inventory/transfers/', fv.fpo_inventory_transfer),

    # Phase 07 — Reports & Financial
    path('reports/receipts/', fv.fpo_report_receipts),
    path('reports/inspections/', fv.fpo_report_inspections),
    path('reports/stock-movements/', fv.fpo_report_stock_movements),
    path('financial-overview/', fv.fpo_financial_overview),

    # Phase 08 — Buyer Marketplace (FPO side)
    path('requirements/', fm.fpo_buyer_requirements),
    path('requirements/<int:req_id>/', fm.fpo_buyer_requirement_detail),
    path('offers/', fm.fpo_offers),
    path('offers/submit/', fm.fpo_submit_offer),
    path('offers/<int:offer_id>/', fm.fpo_offer_detail),
    path('offers/<int:offer_id>/counter/', fm.fpo_offer_counter),
    path('offers/<int:offer_id>/accept/', fm.fpo_offer_accept),
    path('offers/<int:offer_id>/reject/', fm.fpo_offer_reject),
    path('buyer-orders/', fm.fpo_buyer_orders),
    path('buyer-orders/<int:order_id>/', fm.fpo_buyer_order_detail),
]
