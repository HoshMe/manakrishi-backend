from django.urls import path
from . import dealer_views as dv

urlpatterns = [
    path('dashboard/', dv.dealer_dashboard),
    path('villages/', dv.dealer_villages),
    path('villages/<int:village_id>/', dv.dealer_village_detail),
    path('farmers/', dv.dealer_farmers),
    path('farmers/<int:farmer_id>/', dv.dealer_farmer_detail),
    path('farmers/<int:farmer_id>/produce/', dv.dealer_farmer_produce),
    path('farmers/<int:farmer_id>/verification/', dv.dealer_farmer_verification),
    path('farmers/invite/', dv.dealer_invite_farmer),
    path('farmers/invitations/', dv.dealer_invitations),
    path('produce/', dv.dealer_produce),
    path('activity/', dv.dealer_activity),
    path('earnings/', dv.dealer_earnings),
    path('profile/', dv.dealer_profile),
]
