from django.urls import path
from . import views

urlpatterns = [
    # ── Phase 10A — Payment core ──────────────────────────────────────────────
    path('create-order/', views.create_order),
    path('verify/', views.verify_payment),
    path('webhook/', views.razorpay_webhook),
    path('transactions/', views.list_transactions),
    path('commissions/', views.list_commissions),
    path('wallet/', views.wallet),
    path('wallet/ledger/', views.wallet_ledger),
    path('earnings/', views.earnings),
    path('withdraw/', views.withdraw_commission),
    path('invoice/<str:booking_id>/', views.generate_invoice),
    path('commission-config/', views.commission_config),
    path('farmer-payables/', views.farmer_payables),
    path('payout-requests/', views.payout_requests),

    # ── Phase 10B — Commission configuration ─────────────────────────────────
    path('commission-config/history/', views.commission_config_history),

    # ── Phase 10B — Funding ledger ────────────────────────────────────────────
    path('funding-records/', views.funding_records),
    path('funding-records/<int:record_id>/verify/', views.verify_funding_record),

    # ── Phase 10B — Commission pools ─────────────────────────────────────────
    path('commission-pools/', views.commission_pools),
    path('commission-pools/<int:pool_id>/approve/', views.approve_commission_pool),

    # ── Phase 10B — Commission allocations ───────────────────────────────────
    path('commission-allocations/', views.commission_allocations),
    path('commission-allocations/<int:allocation_id>/approve/', views.approve_allocation),
    path('commission-allocations/<int:allocation_id>/reverse/', views.reverse_allocation),

    # ── Phase 10B — Payouts ───────────────────────────────────────────────────
    path('commission-payouts/', views.commission_payouts),
    path('commission-payouts/<int:payout_id>/mark-paid/', views.mark_payout_paid),
    path('commission-payouts/<int:payout_id>/mark-failed/', views.mark_payout_failed),

    # ── Phase 10B — Reversals ─────────────────────────────────────────────────
    path('commission-reversals/', views.commission_reversals),

    # ── Phase 10B — Participant-facing ────────────────────────────────────────
    path('my-commissions/', views.my_commission_allocations),
]
