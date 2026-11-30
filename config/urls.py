from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import JsonResponse

def health_check(request):
    from django.db import connections
    try:
        connections['default'].cursor()
        return JsonResponse({'status': 'ok', 'db': 'connected'})
    except Exception:
        return JsonResponse({'status': 'error', 'db': 'disconnected'}, status=503)

urlpatterns = [
    path('health/', health_check),
    path('admin/', admin.site.urls),
    path('api/auth/', include('accounts.urls')),
    path('api/bookings/', include('bookings.urls')),
    path('api/payments/', include('payments.urls')),
    path('api/notifications/', include('notifications.urls')),
    # Phase 02 — v2 API
    path('api/v2/locations/', include('locations.urls')),
    path('api/v2/marketplace/', include('marketplace.urls')),
    path('api/v2/fpo/', include('fpo.urls')),
    path('api/v2/buyers/', include('buyers.urls')),
    # Phase 03 — Registration & Role Management
    path('api/v2/auth/', include('accounts.registration_urls')),
    # Phase 05 — Dealer Dashboard & Farmer Network
    path('api/v2/dealer/', include('buyers.dealer_urls')),
    # Phase 06 — Collection Workflow
    path('api/v2/', include('buyers.collection_urls')),
    # Phase 08 — Buyer Marketplace
    path('api/v2/buyer/', include('buyers.buyer_urls')),
    # Phase 09 — Fulfillment & Dispatch
    path('api/v2/', include('buyers.fulfillment_urls')),
    # Phase 12 — Admin API
    path('api/admin/', include('admin_api.urls')),
]

if hasattr(settings, 'MEDIA_ROOT'):
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
