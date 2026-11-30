from django.urls import path
from . import collection_views as cv

urlpatterns = [
    # Dealer collection endpoints
    path('dealer/collections/', cv.dealer_collections),
    path('dealer/collections/history/', cv.dealer_collection_history),
    path('dealer/collections/<int:collection_id>/', cv.dealer_collection_detail),
    path('dealer/collections/<int:collection_id>/confirm/', cv.dealer_collection_confirm),
    path('dealer/collections/<int:collection_id>/schedule/', cv.dealer_collection_schedule),
    path('dealer/collections/<int:collection_id>/cancel/', cv.dealer_collection_cancel),
    path('dealer/collections/<int:collection_id>/items/<int:item_id>/record/', cv.dealer_collection_record_item),
    path('dealer/collections/<int:collection_id>/finalize/', cv.dealer_collection_finalize),
    path('dealer/collections/<int:collection_id>/aggregation/', cv.dealer_collection_aggregation),
    path('dealer/collections/<int:collection_id>/handover/', cv.dealer_collection_handover),
    # Farmer collection endpoints
    path('farmer/collections/', cv.farmer_collections),
    path('farmer/collections/<int:item_id>/', cv.farmer_collection_detail),
    path('farmer/collections/<int:item_id>/acknowledge/', cv.farmer_collection_acknowledge),
    # FPO handover visibility
    path('fpo/handovers/pending/', cv.fpo_pending_handovers),
]
