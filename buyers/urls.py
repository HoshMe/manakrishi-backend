from django.urls import path
from . import views

urlpatterns = [
    # Dealer mappings
    path('dealer/villages/', views.dealer_villages),
    path('dealer/farmers/', views.dealer_farmers),
    # Village collection
    path('collection-orders/', views.collection_orders),
    path('collection-orders/<int:pk>/', views.collection_order_detail),
    path('collection-orders/<int:order_pk>/items/', views.add_collection_item),
    path('collection-orders/<int:order_pk>/items/<int:item_pk>/', views.update_collection_item),
    path('collection-items/<int:item_pk>/weigh/', views.add_weighing_record),
    # Buyer profile
    path('profile/', views.buyer_profile),
    path('documents/', views.buyer_documents),
    # Requirements
    path('requirements/', views.buyer_requirements),
    path('requirements/open/', views.open_requirements),
    path('requirements/<int:requirement_pk>/negotiations/', views.negotiations),
    path('negotiations/<int:negotiation_pk>/messages/', views.negotiation_message),
    # Bulk orders
    path('bulk-orders/', views.bulk_orders),
    path('bulk-orders/<int:pk>/', views.bulk_order_detail),
    path('bulk-orders/<int:order_pk>/dispatch/', views.add_dispatch),
    path('dispatch/<int:dispatch_pk>/delivery/', views.confirm_delivery),
]
