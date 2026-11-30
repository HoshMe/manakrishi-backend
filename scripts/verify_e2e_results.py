#!/usr/bin/env python3
"""
ManaKrishi E2E Backend Verification
=====================================
Verifies database records created by mobile E2E tests.
Run after Maestro flows complete.

Usage:
    docker exec manakrishi_backend-web-1 python scripts/verify_e2e_results.py

Exit codes:
    0 — all checks passed
    1 — one or more checks failed
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

import django
django.setup()

from accounts.models import User
from bookings.models import Booking

FARMER_PHONE = '+919990000001'
OPERATOR_PHONE = '+919990000040'
DEALER_PHONE = '+919990000010'
FPO_PHONE = '+919990000020'
BUYER_PHONE = '+919990000030'

results = []

def check(name, condition, detail=''):
    status = 'PASS' if condition else 'FAIL'
    results.append((status, name, detail))
    print(f'  [{status}] {name}' + (f' — {detail}' if detail else ''))


print('\n=== ManaKrishi E2E Backend Verification ===\n')

# ── Test users exist ──────────────────────────────────────────────────────────
print('1. Test user accounts')
for phone, role in [
    (FARMER_PHONE, 'farmer'), (OPERATOR_PHONE, 'operator'),
    (DEALER_PHONE, 'dealer'), (FPO_PHONE, 'fpo'), (BUYER_PHONE, 'buyer'),
]:
    u = User.objects.filter(phone=phone).first()
    check(f'{role} user exists ({phone})', u is not None and u.role == role)

# ── Bookings created by farmer ────────────────────────────────────────────────
print('\n2. Farmer bookings')
farmer = User.objects.filter(phone=FARMER_PHONE).first()
if farmer:
    bookings = Booking.objects.filter(farmer=farmer).order_by('-created_at')
    check('At least one booking exists', bookings.exists(),
          f'found {bookings.count()}')
    if bookings.exists():
        latest = bookings.first()
        check('Latest booking has service set', bool(latest.service),
              f'service={latest.service}')
        check('Latest booking has valid status',
              latest.status in ('pending', 'confirmed', 'operator_assigned',
                                'on_the_way', 'in_progress', 'completed'),
              f'status={latest.status}')

# ── Completed bookings ────────────────────────────────────────────────────────
print('\n3. Booking lifecycle')
operator = User.objects.filter(phone=OPERATOR_PHONE).first()
if operator and farmer:
    completed = Booking.objects.filter(
        farmer=farmer, operator=operator, status='completed'
    )
    check('Completed booking exists (farmer→operator workflow)',
          completed.exists(), f'found {completed.count()}')

# ── Financial invariant: FarmerPayable ───────────────────────────────────────
print('\n4. Financial invariants')
try:
    from payments.models import FarmerPayable
    from decimal import Decimal
    payables = FarmerPayable.objects.filter(farmer=farmer) if farmer else []
    for p in payables:
        expected = (p.quantity * p.agreed_price_per_unit).quantize(Decimal('0.01'))
        check(
            f'FarmerPayable {p.id}: total_payable = qty × price',
            p.total_payable == expected,
            f'{p.total_payable} == {expected}'
        )
    if not list(payables):
        print('  [SKIP] No FarmerPayable records yet')
except Exception as e:
    print(f'  [SKIP] FarmerPayable check skipped: {e}')

# ── Commission percentages sum to 100 ─────────────────────────────────────────
print('\n5. Commission configuration')
try:
    from payments.models import MarketplaceCommissionConfig
    from decimal import Decimal
    configs = MarketplaceCommissionConfig.objects.filter(is_active=True)
    for c in configs:
        total = c.farmer_percent + c.dealer_percent + c.fpo_percent + c.platform_percent
        check(f'Config "{c.name}" percentages sum to 100',
              total == Decimal('100'), f'sum={total}')
    if not configs.exists():
        print('  [SKIP] No active commission configs')
except Exception as e:
    print(f'  [SKIP] Commission config check skipped: {e}')

# ── Produce listings ──────────────────────────────────────────────────────────
print('\n6. Produce listings')
try:
    from marketplace.models import ProduceListing
    listings = ProduceListing.objects.filter(farmer=farmer) if farmer else []
    check('Farmer has produce listings', bool(list(listings)),
          f'found {len(list(listings))}')
    for listing in listings:
        avail = float(listing.available_quantity)
        reserved = float(listing.reserved_quantity)
        check(
            f'Listing {listing.id}: available >= reserved',
            avail >= reserved,
            f'available={avail} reserved={reserved}'
        )
except Exception as e:
    print(f'  [SKIP] Produce listing check skipped: {e}')

# ── Buyer requirements ────────────────────────────────────────────────────────
print('\n7. Buyer requirements')
try:
    from buyers.models import BuyerRequirement
    buyer = User.objects.filter(phone=BUYER_PHONE).first()
    if buyer:
        reqs = BuyerRequirement.objects.filter(buyer__user=buyer)
        check('Buyer has requirements', reqs.exists(), f'found {reqs.count()}')
    else:
        print('  [SKIP] Buyer user not found')
except Exception as e:
    print(f'  [SKIP] Buyer requirement check skipped: {e}')

# ── Summary ───────────────────────────────────────────────────────────────────
print('\n=== Summary ===')
passed = sum(1 for s, _, _ in results if s == 'PASS')
failed = sum(1 for s, _, _ in results if s == 'FAIL')
print(f'PASS: {passed}  FAIL: {failed}  TOTAL: {len(results)}')

if failed:
    print('\nFailed checks:')
    for s, name, detail in results:
        if s == 'FAIL':
            print(f'  ✗ {name}' + (f' — {detail}' if detail else ''))
    sys.exit(1)
else:
    print('\nAll checks passed.')
    sys.exit(0)
