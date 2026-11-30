from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    BookingViewSet, rate_booking, crops_list, service_info, check_operators,
    accept_booking, reject_booking, dealer_stats, service_pricing, update_user_role,
    track_booking, set_booking_price, commission_rules, operators_for_booking, admin_assign_operator,
    admin_create_booking, admin_update_booking,
    # Phase 11
    machine_marketplace, machine_detail, machine_availability,
    operator_machines, machine_photos, machine_blocked_dates,
    create_machine_booking, accept_machine_booking,
    confirm_handover, confirm_return,
    admin_machines,
)

router = DefaultRouter()
router.register('', BookingViewSet, basename='booking')

urlpatterns = [
    # ── Existing endpoints ────────────────────────────────────────────────────
    path('crops/', crops_list),
    path('service-info/', service_info),
    path('check-operators/', check_operators),
    path('rate/', rate_booking),
    path('accept/', accept_booking),
    path('reject/', reject_booking),
    path('dealer-stats/', dealer_stats),
    path('pricing/', service_pricing),
    path('update-user-role/', update_user_role),
    path('commission-rules/', commission_rules),
    path('set-price/', set_booking_price),
    path('track/', track_booking),
    path('operators-for-booking/', operators_for_booking),
    path('admin-assign/', admin_assign_operator),
    path('admin-create/', admin_create_booking),
    path('admin-update/', admin_update_booking),

    # ── Phase 11 — Machine Marketplace ───────────────────────────────────────
    path('machines/marketplace/', machine_marketplace),
    path('machines/<int:machine_id>/', machine_detail),
    path('machines/<int:machine_id>/availability/', machine_availability),

    # ── Phase 11 — Operator Machine Management ────────────────────────────────
    path('operator/machines/', operator_machines),
    path('operator/machines/<int:machine_id>/', operator_machines),
    path('operator/machines/<int:machine_id>/photos/', machine_photos),
    path('operator/machines/<int:machine_id>/blocked-dates/', machine_blocked_dates),

    # ── Phase 11 — Machine Booking Workflow ───────────────────────────────────
    path('machine-booking/', create_machine_booking),
    path('machine-booking/accept/', accept_machine_booking),
    path('machine-booking/handover/', confirm_handover),
    path('machine-booking/return/', confirm_return),

    # ── Phase 11 — Admin Machine Management ──────────────────────────────────
    path('admin/machines/', admin_machines),
    path('admin/machines/<int:machine_id>/', admin_machines),

    path('', include(router.urls)),
]
