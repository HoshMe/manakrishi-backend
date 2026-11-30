"""
Phase 10B Tests — Admin-Funded Commission Engine & Distribution Ledger
Run: python manage.py test payments.tests_phase10b --keepdb

Coverage:
  - Commission configuration (defaults, validation, history, effective_date)
  - Funding ledger (record/verify/reject, unverified cannot fund payouts)
  - Commission pools (create, approve, link to funding)
  - Commission allocations (create, approve, server-side calculation, config snapshot)
  - Commission payouts (requires verified funding, payment_reference, duplicate prevention)
  - Commission reversals (duplicate prevention, paid amount tracking, history preserved)
  - Permissions (participants see only own records, non-admin cannot modify)
  - FarmerPayable protection (commission never touches payable)
  - Regression (existing machinery commission, Phase 10A tests unaffected)
"""
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from bookings.models import Booking
from payments.models import (
    MarketplaceCommissionConfig,
    CommissionFundingRecord,
    CommissionPool,
    CommissionAllocation,
    CommissionPayout,
    CommissionReversal,
    FarmerPayable,
    Commission,
)

API_KEY = 'mk-dev-key-2024'


def auth_client(user):
    c = APIClient()
    token = str(RefreshToken.for_user(user).access_token)
    c.credentials(HTTP_X_API_KEY=API_KEY, HTTP_AUTHORIZATION=f'Bearer {token}')
    return c


def make_user(phone, role='farmer'):
    return User.objects.create_user(username=phone, phone=phone, role=role)


def make_funding_record(admin, amount='50000', verified=False):
    fr = CommissionFundingRecord.objects.create(
        amount=Decimal(amount),
        funding_date='2026-01-01',
        funding_source='Bank transfer NEFT123',
        recorded_by=admin,
    )
    if verified:
        fr.verification_status = 'verified'
        fr.verified_by = admin
        fr.verified_at = timezone.now()
        fr.save()
    return fr


def make_pool(admin, amount='10000', status='pending', funding_record=None):
    pool = CommissionPool.objects.create(
        amount=Decimal(amount),
        created_by=admin,
        status=status,
        funding_record=funding_record,
    )
    return pool


def make_approved_funded_pool(admin, amount='10000'):
    fr = make_funding_record(admin, amount=str(int(amount) * 2), verified=True)
    pool = make_pool(admin, amount=amount, status='approved', funding_record=fr)
    return pool, fr


def make_allocation(pool, participant, admin, gross='100000', pct='20', source='bulk_order', ptype='farmer'):
    return CommissionAllocation.objects.create(
        pool=pool,
        participant=participant,
        participant_type=ptype,
        source=source,
        reference_id='MKB10000001',
        gross_transaction_amount=Decimal(gross),
        commission_percent=Decimal(pct),
        commission_amount=Decimal('0'),  # recalculated in save()
        allocated_by=admin,
    )


# ─── Commission Configuration ─────────────────────────────────────────────────

class CommissionConfigTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000001', 'admin')
        self.farmer = make_user('+919200000002', 'farmer')

    def test_default_percentages_sum_to_100(self):
        cfg = MarketplaceCommissionConfig(
            name='Default',
            farmer_percent=Decimal('20'),
            dealer_percent=Decimal('50'),
            fpo_percent=Decimal('20'),
            platform_percent=Decimal('10'),
        )
        # Should not raise
        cfg.clean()

    def test_invalid_total_rejected_via_api(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-config/', {
            'name': 'Bad', 'farmer_percent': 30,
            'dealer_percent': 50, 'fpo_percent': 20, 'platform_percent': 10,
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('100', r.data['error'])

    def test_negative_percent_rejected_by_model_clean(self):
        from django.core.exceptions import ValidationError
        cfg = MarketplaceCommissionConfig(
            name='Neg', farmer_percent=Decimal('-5'),
            dealer_percent=Decimal('55'), fpo_percent=Decimal('30'),
            platform_percent=Decimal('20'),
        )
        with self.assertRaises(ValidationError):
            cfg.clean()

    def test_valid_config_created_with_effective_date(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-config/', {
            'name': 'Q1 2027',
            'farmer_percent': 20, 'dealer_percent': 50,
            'fpo_percent': 20, 'platform_percent': 10,
        }, format='json')
        self.assertEqual(r.status_code, 201)
        cfg = MarketplaceCommissionConfig.objects.get(id=r.data['id'])
        self.assertEqual(cfg.farmer_percent, Decimal('20'))

    def test_non_admin_cannot_create_config(self):
        c = auth_client(self.farmer)
        r = c.post('/api/payments/commission-config/', {
            'name': 'Hack', 'farmer_percent': 100,
            'dealer_percent': 0, 'fpo_percent': 0, 'platform_percent': 0,
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_config_history_preserved(self):
        MarketplaceCommissionConfig.objects.create(
            name='Old', farmer_percent=25, dealer_percent=45,
            fpo_percent=20, platform_percent=10, is_active=False,
            created_by=self.admin,
        )
        MarketplaceCommissionConfig.objects.create(
            name='New', farmer_percent=20, dealer_percent=50,
            fpo_percent=20, platform_percent=10, is_active=True,
            created_by=self.admin,
        )
        c = auth_client(self.admin)
        r = c.get('/api/payments/commission-config/history/')
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.data), 2)

    def test_history_endpoint_non_admin_forbidden(self):
        c = auth_client(self.farmer)
        r = c.get('/api/payments/commission-config/history/')
        self.assertEqual(r.status_code, 403)

    def test_get_active_configs_public_to_authenticated(self):
        MarketplaceCommissionConfig.objects.create(
            name='Active', farmer_percent=20, dealer_percent=50,
            fpo_percent=20, platform_percent=10, is_active=True,
        )
        c = auth_client(self.farmer)
        r = c.get('/api/payments/commission-config/')
        self.assertEqual(r.status_code, 200)


# ─── Funding Ledger ───────────────────────────────────────────────────────────

class FundingRecordTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000010', 'admin')
        self.farmer = make_user('+919200000011', 'farmer')

    def test_admin_can_record_funding(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/funding-records/', {
            'amount': '25000',
            'funding_date': '2026-06-01',
            'funding_source': 'NEFT/2026/001',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.data['reference'].startswith('MKF'))
        self.assertEqual(r.data['verification_status'], 'pending')

    def test_non_admin_cannot_record_funding(self):
        c = auth_client(self.farmer)
        r = c.post('/api/payments/funding-records/', {
            'amount': '25000', 'funding_date': '2026-06-01',
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_funding_reference_auto_generated(self):
        fr = make_funding_record(self.admin)
        self.assertTrue(fr.reference.startswith('MKF'))
        self.assertGreater(len(fr.reference), 3)

    def test_admin_can_verify_funding(self):
        fr = make_funding_record(self.admin)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/funding-records/{fr.id}/verify/', {
            'action': 'verify'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        fr.refresh_from_db()
        self.assertEqual(fr.verification_status, 'verified')

    def test_admin_can_reject_funding(self):
        fr = make_funding_record(self.admin)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/funding-records/{fr.id}/verify/', {
            'action': 'reject'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        fr.refresh_from_db()
        self.assertEqual(fr.verification_status, 'rejected')

    def test_cannot_re_verify_already_verified(self):
        fr = make_funding_record(self.admin, verified=True)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/funding-records/{fr.id}/verify/', {
            'action': 'verify'
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_invalid_action_rejected(self):
        fr = make_funding_record(self.admin)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/funding-records/{fr.id}/verify/', {
            'action': 'approve'
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_funding_records_list_admin_only(self):
        make_funding_record(self.admin)
        c = auth_client(self.admin)
        r = c.get('/api/payments/funding-records/')
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.data), 1)

    def test_zero_amount_rejected(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/funding-records/', {
            'amount': '0', 'funding_date': '2026-06-01',
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_missing_funding_date_rejected(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/funding-records/', {
            'amount': '5000',
        }, format='json')
        self.assertEqual(r.status_code, 400)


# ─── Commission Pools ─────────────────────────────────────────────────────────

class CommissionPoolTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000020', 'admin')
        self.farmer = make_user('+919200000021', 'farmer')

    def test_admin_can_create_pool(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-pools/', {
            'amount': '10000', 'notes': 'Q1 pool',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.data['reference'].startswith('MKP'))
        self.assertEqual(r.data['status'], 'pending')

    def test_non_admin_cannot_create_pool(self):
        c = auth_client(self.farmer)
        r = c.post('/api/payments/commission-pools/', {'amount': '10000'}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_pool_reference_auto_generated(self):
        pool = make_pool(self.admin)
        self.assertTrue(pool.reference.startswith('MKP'))

    def test_pool_remaining_amount_property(self):
        pool = make_pool(self.admin, amount='10000')
        pool.allocated_amount = Decimal('3000')
        pool.save()
        self.assertEqual(pool.remaining_amount, Decimal('7000'))

    def test_pool_is_funded_false_without_verified_record(self):
        pool = make_pool(self.admin, amount='10000', status='approved')
        self.assertFalse(pool.is_funded)

    def test_pool_is_funded_false_with_pending_record(self):
        fr = make_funding_record(self.admin, verified=False)
        pool = make_pool(self.admin, amount='10000', status='approved', funding_record=fr)
        self.assertFalse(pool.is_funded)

    def test_pool_is_funded_true_with_verified_record(self):
        fr = make_funding_record(self.admin, verified=True)
        pool = make_pool(self.admin, amount='10000', status='approved', funding_record=fr)
        self.assertTrue(pool.is_funded)

    def test_approve_pool_without_funding_record(self):
        pool = make_pool(self.admin)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-pools/{pool.id}/approve/', {}, format='json')
        self.assertEqual(r.status_code, 200)
        pool.refresh_from_db()
        self.assertEqual(pool.status, 'approved')
        self.assertFalse(pool.is_funded)

    def test_approve_pool_with_verified_funding_record(self):
        fr = make_funding_record(self.admin, verified=True)
        pool = make_pool(self.admin)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-pools/{pool.id}/approve/', {
            'funding_record_id': fr.id,
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data['is_funded'])

    def test_cannot_link_unverified_funding_record_on_approve(self):
        fr = make_funding_record(self.admin, verified=False)
        pool = make_pool(self.admin)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-pools/{pool.id}/approve/', {
            'funding_record_id': fr.id,
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_cannot_approve_already_approved_pool(self):
        pool = make_pool(self.admin, status='approved')
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-pools/{pool.id}/approve/', {}, format='json')
        self.assertEqual(r.status_code, 400)


# ─── Commission Allocations ───────────────────────────────────────────────────

class CommissionAllocationTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000030', 'admin')
        self.farmer = make_user('+919200000031', 'farmer')
        self.dealer = make_user('+919200000032', 'dealer')
        self.pool, self.fr = make_approved_funded_pool(self.admin, amount='50000')

    def test_commission_amount_calculated_server_side(self):
        alloc = make_allocation(self.pool, self.farmer, self.admin, gross='100000', pct='20')
        # 100000 * 20 / 100 = 20000
        self.assertEqual(alloc.commission_amount, Decimal('20000.00'))

    def test_client_submitted_amount_ignored(self):
        """commission_amount in request is ignored; server recalculates."""
        alloc = CommissionAllocation.objects.create(
            pool=self.pool,
            participant=self.farmer,
            participant_type='farmer',
            source='bulk_order',
            reference_id='MKB10000001',
            gross_transaction_amount=Decimal('50000'),
            commission_percent=Decimal('20'),
            commission_amount=Decimal('999999'),  # attacker-supplied value
            allocated_by=self.admin,
        )
        self.assertEqual(alloc.commission_amount, Decimal('10000.00'))

    def test_allocation_funding_status_synced_from_pool(self):
        alloc = make_allocation(self.pool, self.farmer, self.admin)
        self.assertEqual(alloc.funding_status, 'funded')

    def test_allocation_unfunded_when_pool_has_no_verified_record(self):
        unfunded_pool = make_pool(self.admin, amount='50000', status='approved')
        alloc = make_allocation(unfunded_pool, self.farmer, self.admin)
        self.assertEqual(alloc.funding_status, 'unfunded')

    def test_config_snapshot_stored_at_allocation_time(self):
        MarketplaceCommissionConfig.objects.create(
            name='Snap', farmer_percent=20, dealer_percent=50,
            fpo_percent=20, platform_percent=10, is_active=True,
            created_by=self.admin,
        )
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-allocations/', {
            'pool_id': self.pool.id,
            'participant_id': self.farmer.id,
            'participant_type': 'farmer',
            'source': 'bulk_order',
            'gross_transaction_amount': '100000',
            'commission_percent': '20',
            'reference_id': 'MKB10000001',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        alloc = CommissionAllocation.objects.get(id=r.data['id'])
        self.assertIn('farmer_percent', alloc.config_snapshot)

    def test_insufficient_pool_balance_rejected(self):
        small_pool, _ = make_approved_funded_pool(self.admin, amount='100')
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-allocations/', {
            'pool_id': small_pool.id,
            'participant_id': self.farmer.id,
            'participant_type': 'farmer',
            'source': 'bulk_order',
            'gross_transaction_amount': '100000',
            'commission_percent': '20',
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('Insufficient', r.data['error'])

    def test_pool_allocated_amount_updated_on_allocation(self):
        before = self.pool.allocated_amount
        make_allocation(self.pool, self.farmer, self.admin, gross='100000', pct='20')
        self.pool.refresh_from_db()
        self.assertEqual(self.pool.allocated_amount, before + Decimal('20000.00'))

    def test_unapproved_pool_cannot_be_allocated(self):
        pending_pool = make_pool(self.admin, amount='50000', status='pending')
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-allocations/', {
            'pool_id': pending_pool.id,
            'participant_id': self.farmer.id,
            'participant_type': 'farmer',
            'source': 'bulk_order',
            'gross_transaction_amount': '10000',
            'commission_percent': '20',
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_non_admin_cannot_create_allocation(self):
        c = auth_client(self.farmer)
        r = c.post('/api/payments/commission-allocations/', {
            'pool_id': self.pool.id,
            'participant_id': self.farmer.id,
            'participant_type': 'farmer',
            'source': 'bulk_order',
            'gross_transaction_amount': '10000',
            'commission_percent': '20',
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_approve_allocation(self):
        alloc = make_allocation(self.pool, self.farmer, self.admin)
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-allocations/{alloc.id}/approve/', {}, format='json')
        self.assertEqual(r.status_code, 200)
        alloc.refresh_from_db()
        self.assertEqual(alloc.status, 'approved')

    def test_cannot_approve_already_approved_allocation(self):
        alloc = make_allocation(self.pool, self.farmer, self.admin)
        alloc.status = 'approved'
        alloc.save()
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-allocations/{alloc.id}/approve/', {}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_invalid_participant_type_rejected(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-allocations/', {
            'pool_id': self.pool.id,
            'participant_id': self.farmer.id,
            'participant_type': 'hacker',
            'source': 'bulk_order',
            'gross_transaction_amount': '10000',
            'commission_percent': '20',
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_participant_sees_only_own_allocations(self):
        dealer = make_user('+919200000033', 'dealer')
        make_allocation(self.pool, self.farmer, self.admin, ptype='farmer')
        make_allocation(self.pool, dealer, self.admin, ptype='dealer')
        c = auth_client(self.farmer)
        r = c.get('/api/payments/commission-allocations/')
        self.assertEqual(r.status_code, 200)
        for item in r.data:
            self.assertIsNone(item['participant'])  # phone hidden for non-admin

    def test_admin_can_filter_allocations_by_source(self):
        make_allocation(self.pool, self.farmer, self.admin, source='bulk_order')
        c = auth_client(self.admin)
        r = c.get('/api/payments/commission-allocations/?source=bulk_order')
        self.assertEqual(r.status_code, 200)
        for item in r.data:
            self.assertEqual(item['source'], 'bulk_order')


# ─── Commission Payouts ───────────────────────────────────────────────────────

class CommissionPayoutTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000040', 'admin')
        self.farmer = make_user('+919200000041', 'farmer')
        self.pool, self.fr = make_approved_funded_pool(self.admin, amount='50000')
        self.alloc = make_allocation(self.pool, self.farmer, self.admin, gross='100000', pct='20')
        self.alloc.status = 'approved'
        self.alloc.save()

    def test_payout_requires_approved_allocation(self):
        pending_alloc = make_allocation(self.pool, self.farmer, self.admin, gross='10000', pct='10')
        # status is still 'pending'
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': pending_alloc.id,
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('approved', r.data['error'])

    def test_payout_requires_verified_funding(self):
        unfunded_pool = make_pool(self.admin, amount='50000', status='approved')
        alloc = make_allocation(unfunded_pool, self.farmer, self.admin)
        alloc.status = 'approved'
        alloc.save()
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': alloc.id,
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('verified funding', r.data['error'])

    def test_admin_can_initiate_payout(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['status'], 'pending')
        self.assertEqual(r.data['amount'], '20000.00')

    def test_duplicate_payout_prevented(self):
        c = auth_client(self.admin)
        r1 = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        self.assertEqual(r1.status_code, 201)
        # Approve the first payout so it counts as active
        payout = CommissionPayout.objects.get(id=r1.data['id'])
        payout.status = 'approved'
        payout.save()
        r2 = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        self.assertEqual(r2.status_code, 400)
        self.assertIn('already exists', r2.data['error'])

    def test_mark_payout_paid_requires_payment_reference(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        payout_id = r.data['id']
        r2 = c.post(f'/api/payments/commission-payouts/{payout_id}/mark-paid/', {
            # no payment_reference
        }, format='json')
        self.assertEqual(r2.status_code, 400)
        self.assertIn('payment_reference', r2.data['error'])

    def test_mark_payout_paid_updates_allocation_status(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        payout_id = r.data['id']
        r2 = c.post(f'/api/payments/commission-payouts/{payout_id}/mark-paid/', {
            'payment_reference': 'NEFT/2026/PAY001',
        }, format='json')
        self.assertEqual(r2.status_code, 200)
        self.alloc.refresh_from_db()
        self.assertEqual(self.alloc.payout_status, 'paid')
        self.assertEqual(self.alloc.status, 'paid')

    def test_cannot_mark_paid_twice(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        payout_id = r.data['id']
        c.post(f'/api/payments/commission-payouts/{payout_id}/mark-paid/', {
            'payment_reference': 'REF001',
        }, format='json')
        r2 = c.post(f'/api/payments/commission-payouts/{payout_id}/mark-paid/', {
            'payment_reference': 'REF002',
        }, format='json')
        self.assertEqual(r2.status_code, 400)

    def test_mark_payout_failed(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        payout_id = r.data['id']
        r2 = c.post(f'/api/payments/commission-payouts/{payout_id}/mark-failed/', {
            'failure_reason': 'Bank rejected transfer',
        }, format='json')
        self.assertEqual(r2.status_code, 200)
        payout = CommissionPayout.objects.get(id=payout_id)
        self.assertEqual(payout.status, 'failed')
        self.alloc.refresh_from_db()
        self.assertEqual(self.alloc.payout_status, 'failed')

    def test_failed_payout_remains_traceable(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        payout_id = r.data['id']
        c.post(f'/api/payments/commission-payouts/{payout_id}/mark-failed/', {
            'failure_reason': 'Insufficient bank details',
        }, format='json')
        payout = CommissionPayout.objects.get(id=payout_id)
        self.assertEqual(payout.failure_reason, 'Insufficient bank details')
        self.assertIsNotNone(payout.allocation_id)

    def test_non_admin_cannot_initiate_payout(self):
        c = auth_client(self.farmer)
        r = c.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_participant_can_view_own_payouts(self):
        c_admin = auth_client(self.admin)
        c_admin.post('/api/payments/commission-payouts/', {
            'allocation_id': self.alloc.id,
        }, format='json')
        c = auth_client(self.farmer)
        r = c.get('/api/payments/commission-payouts/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data), 1)


# ─── Commission Reversals ─────────────────────────────────────────────────────

class CommissionReversalTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000050', 'admin')
        self.farmer = make_user('+919200000051', 'farmer')
        self.pool, self.fr = make_approved_funded_pool(self.admin, amount='50000')
        self.alloc = make_allocation(self.pool, self.farmer, self.admin, gross='100000', pct='20')
        self.alloc.status = 'approved'
        self.alloc.save()

    def test_admin_can_reverse_allocation(self):
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': 'Order cancelled by buyer',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.alloc.refresh_from_db()
        self.assertEqual(self.alloc.status, 'reversed')

    def test_reversal_releases_pool_allocated_amount(self):
        self.pool.refresh_from_db()
        before = self.pool.allocated_amount
        c = auth_client(self.admin)
        c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': 'Test reversal',
        }, format='json')
        self.pool.refresh_from_db()
        self.assertEqual(self.pool.allocated_amount, before - self.alloc.commission_amount)

    def test_duplicate_reversal_prevented(self):
        c = auth_client(self.admin)
        c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': 'First reversal',
        }, format='json')
        r2 = c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': 'Duplicate attempt',
        }, format='json')
        self.assertEqual(r2.status_code, 400)

    def test_reversal_records_already_paid_amount(self):
        # Mark a payout as paid first
        payout = CommissionPayout.objects.create(
            allocation=self.alloc,
            amount=self.alloc.commission_amount,
            status='paid',
            payment_reference='REF001',
            initiated_by=self.admin,
        )
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': 'Transaction reversed after payment',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(
            Decimal(r.data['already_paid_amount']),
            self.alloc.commission_amount
        )
        self.assertGreater(Decimal(r.data['outstanding_recovery']), Decimal('0'))

    def test_reversal_does_not_delete_allocation(self):
        c = auth_client(self.admin)
        c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': 'History preserved test',
        }, format='json')
        # Allocation still exists
        self.assertTrue(CommissionAllocation.objects.filter(id=self.alloc.id).exists())

    def test_reversal_requires_reason(self):
        c = auth_client(self.admin)
        r = c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': '',
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_non_admin_cannot_reverse(self):
        c = auth_client(self.farmer)
        r = c.post(f'/api/payments/commission-allocations/{self.alloc.id}/reverse/', {
            'reason': 'Unauthorized',
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_reversals_list_admin_only(self):
        CommissionReversal.objects.create(
            allocation=self.alloc,
            reason='Test',
            reversed_amount=self.alloc.commission_amount,
            reversed_by=self.admin,
        )
        c = auth_client(self.admin)
        r = c.get('/api/payments/commission-reversals/')
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.data), 1)

    def test_reversals_list_non_admin_forbidden(self):
        c = auth_client(self.farmer)
        r = c.get('/api/payments/commission-reversals/')
        self.assertEqual(r.status_code, 403)


# ─── FarmerPayable Protection ─────────────────────────────────────────────────

class FarmerPayableProtectionTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000060', 'admin')
        self.farmer = make_user('+919200000061', 'farmer')
        self.payable = FarmerPayable.objects.create(
            farmer=self.farmer,
            quantity=Decimal('100'),
            agreed_price_per_unit=Decimal('2200'),
            reference_id='MKB10000001',
        )

    def _get_payable_total(self):
        self.payable.refresh_from_db()
        return self.payable.total_payable

    def test_payable_formula_enforced(self):
        self.assertEqual(self.payable.total_payable, Decimal('220000'))

    def test_commission_allocation_does_not_change_payable(self):
        pool, _ = make_approved_funded_pool(self.admin, amount='50000')
        make_allocation(pool, self.farmer, self.admin, gross='220000', pct='20')
        self.assertEqual(self._get_payable_total(), Decimal('220000'))

    def test_commission_funding_does_not_change_payable(self):
        make_funding_record(self.admin, amount='100000', verified=True)
        self.assertEqual(self._get_payable_total(), Decimal('220000'))

    def test_commission_payout_does_not_change_payable(self):
        pool, _ = make_approved_funded_pool(self.admin, amount='50000')
        alloc = make_allocation(pool, self.farmer, self.admin, gross='220000', pct='20')
        alloc.status = 'approved'
        alloc.save()
        CommissionPayout.objects.create(
            allocation=alloc,
            amount=alloc.commission_amount,
            status='paid',
            payment_reference='REF001',
            initiated_by=self.admin,
        )
        self.assertEqual(self._get_payable_total(), Decimal('220000'))

    def test_commission_reversal_does_not_change_payable(self):
        pool, _ = make_approved_funded_pool(self.admin, amount='50000')
        alloc = make_allocation(pool, self.farmer, self.admin, gross='220000', pct='20')
        alloc.status = 'approved'
        alloc.save()
        CommissionReversal.objects.create(
            allocation=alloc,
            reason='Test',
            reversed_amount=alloc.commission_amount,
            reversed_by=self.admin,
        )
        self.assertEqual(self._get_payable_total(), Decimal('220000'))

    def test_payable_save_always_recalculates(self):
        self.payable.total_payable = Decimal('999')
        self.payable.save()
        self.payable.refresh_from_db()
        self.assertEqual(self.payable.total_payable, Decimal('220000'))

    def test_farmer_payables_api_backward_compatible(self):
        c = auth_client(self.farmer)
        r = c.get('/api/payments/farmer-payables/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data), 1)
        self.assertEqual(r.data[0]['total_payable'], '220000.00')


# ─── Participant Permissions ──────────────────────────────────────────────────

class ParticipantPermissionTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000070', 'admin')
        self.farmer = make_user('+919200000071', 'farmer')
        self.dealer = make_user('+919200000072', 'dealer')
        self.fpo_user = make_user('+919200000073', 'fpo')
        self.pool, _ = make_approved_funded_pool(self.admin, amount='50000')

    def test_farmer_sees_only_own_commissions(self):
        make_allocation(self.pool, self.farmer, self.admin, ptype='farmer')
        make_allocation(self.pool, self.dealer, self.admin, ptype='dealer')
        c = auth_client(self.farmer)
        r = c.get('/api/payments/my-commissions/')
        self.assertEqual(r.status_code, 200)
        for item in r.data:
            self.assertEqual(item['participant_type'], 'farmer')

    def test_dealer_sees_only_own_commissions(self):
        make_allocation(self.pool, self.farmer, self.admin, ptype='farmer')
        make_allocation(self.pool, self.dealer, self.admin, ptype='dealer')
        c = auth_client(self.dealer)
        r = c.get('/api/payments/my-commissions/')
        self.assertEqual(r.status_code, 200)
        for item in r.data:
            self.assertEqual(item['participant_type'], 'dealer')

    def test_fpo_sees_only_own_commissions(self):
        make_allocation(self.pool, self.fpo_user, self.admin, ptype='fpo')
        make_allocation(self.pool, self.farmer, self.admin, ptype='farmer')
        c = auth_client(self.fpo_user)
        r = c.get('/api/payments/my-commissions/')
        self.assertEqual(r.status_code, 200)
        for item in r.data:
            self.assertEqual(item['participant_type'], 'fpo')

    def test_non_admin_cannot_access_funding_records(self):
        c = auth_client(self.farmer)
        r = c.get('/api/payments/funding-records/')
        self.assertEqual(r.status_code, 403)

    def test_non_admin_cannot_access_pools(self):
        c = auth_client(self.farmer)
        r = c.get('/api/payments/commission-pools/')
        self.assertEqual(r.status_code, 403)

    def test_non_admin_cannot_approve_allocation(self):
        alloc = make_allocation(self.pool, self.farmer, self.admin)
        c = auth_client(self.farmer)
        r = c.post(f'/api/payments/commission-allocations/{alloc.id}/approve/', {}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_admin_sees_all_allocations(self):
        make_allocation(self.pool, self.farmer, self.admin, ptype='farmer')
        make_allocation(self.pool, self.dealer, self.admin, ptype='dealer')
        c = auth_client(self.admin)
        r = c.get('/api/payments/commission-allocations/')
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.data), 2)


# ─── Regression ──────────────────────────────────────────────────────────────

class Phase10BRegressionTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919200000080', 'admin')
        self.farmer = make_user('+919200000081', 'farmer')
        self.dealer = make_user('+919200000082', 'dealer')

    def test_existing_commission_model_unchanged(self):
        """Legacy Commission (machinery) model still works."""
        booking = Booking.objects.create(
            farmer=self.farmer, service='drone_spraying', crop='Paddy',
            area_acres=2, scheduled_date='2026-12-01',
            scheduled_time='09:00', location_address='Test Farm',
            amount=1000, status='pending',
        )
        commission = Commission.objects.create(
            dealer=self.dealer, booking=booking, amount=Decimal('100')
        )
        self.assertEqual(commission.amount, Decimal('100'))
        self.assertFalse(commission.is_withdrawn)

    def test_phase10a_commission_config_api_still_works(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-config/', {
            'name': 'Regression', 'farmer_percent': 20,
            'dealer_percent': 50, 'fpo_percent': 20, 'platform_percent': 10,
        }, format='json')
        self.assertEqual(r.status_code, 201)

    def test_commission_pool_reference_still_starts_mkp(self):
        pool = CommissionPool.objects.create(
            amount=Decimal('5000'), created_by=self.admin
        )
        self.assertTrue(pool.reference.startswith('MKP'))

    def test_commission_allocation_amount_still_server_calculated(self):
        pool, _ = make_approved_funded_pool(self.admin, amount='50000')
        alloc = CommissionAllocation.objects.create(
            pool=pool,
            participant=self.farmer,
            participant_type='farmer',
            source='bulk_order',
            reference_id='MKB10000001',
            gross_transaction_amount=Decimal('100000'),
            commission_percent=Decimal('20'),
            commission_amount=Decimal('0'),
            allocated_by=self.admin,
        )
        self.assertEqual(alloc.commission_amount, Decimal('20000.00'))

    def test_fpo_dashboard_still_works(self):
        from fpo.models import FPOProfile
        fpo_user = make_user('+919200000090', 'fpo')
        FPOProfile.objects.create(
            contact_person=fpo_user, name='Regression FPO',
            registration_number='FPO_REG_001', status='active'
        )
        c = auth_client(fpo_user)
        r = c.get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 200)

    def test_buyer_marketplace_still_works(self):
        from buyers.models import BuyerProfile
        buyer_user = make_user('+919200000091', 'buyer')
        BuyerProfile.objects.create(user=buyer_user, status='active')
        c = auth_client(buyer_user)
        r = c.get('/api/v2/buyer/marketplace/')
        self.assertEqual(r.status_code, 200)

    def test_no_commission_deducted_from_farmer_payable(self):
        """Core invariant: FarmerPayable is never touched by commission engine."""
        payable = FarmerPayable.objects.create(
            farmer=self.farmer,
            quantity=Decimal('200'),
            agreed_price_per_unit=Decimal('1500'),
            reference_id='MKB10000002',
        )
        expected = Decimal('300000')
        self.assertEqual(payable.total_payable, expected)

        # Create full commission lifecycle
        pool, _ = make_approved_funded_pool(self.admin, amount='100000')
        alloc = make_allocation(pool, self.farmer, self.admin, gross='300000', pct='20')
        alloc.status = 'approved'
        alloc.save()
        CommissionPayout.objects.create(
            allocation=alloc, amount=alloc.commission_amount,
            status='paid', payment_reference='REF_REG_001',
            initiated_by=self.admin,
        )
        CommissionReversal.objects.create(
            allocation=alloc, reason='Regression test',
            reversed_amount=alloc.commission_amount,
            reversed_by=self.admin,
        )

        payable.refresh_from_db()
        self.assertEqual(payable.total_payable, expected,
                         'FarmerPayable must not be modified by any commission operation')
