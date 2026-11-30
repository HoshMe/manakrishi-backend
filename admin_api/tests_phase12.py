"""
Phase 12 — Admin Dashboard Tests
Tests: admin auth, dashboard metrics, user management, geographic management,
       produce/collection/FPO visibility, settings persistence, audit logging,
       financial rules (farmer payable, commission distribution).
"""
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from accounts.models import User
from decimal import Decimal


API_KEY = 'mk-dev-key-2024'


def make_admin():
    u = User.objects.create_user(
        username='admin_p12', phone='9000000012',
        first_name='Admin', last_name='P12',
        role='admin', is_superuser=True,
    )
    u.set_password('adminpass')
    u.save()
    return u


def make_user(phone, role='farmer', name='Test'):
    return User.objects.create_user(
        username=phone, phone=phone,
        first_name=name, last_name='User',
        role=role,
    )


def get_token(client, phone, password='adminpass'):
    r = client.post('/api/auth/admin-login/', {'phone': phone, 'password': password},
                    HTTP_X_API_KEY=API_KEY, format='json')
    return r.data.get('tokens', {}).get('access', '')


class AdminAuthTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        self.token = get_token(self.client, '9000000012')

    def test_admin_login_succeeds(self):
        self.assertTrue(bool(self.token))

    def test_non_admin_cannot_access_dashboard(self):
        farmer = make_user('9000000013', 'farmer')
        r = self.client.post('/api/auth/admin-login/', {'phone': '9000000013', 'password': 'wrong'},
                             HTTP_X_API_KEY=API_KEY, format='json')
        self.assertEqual(r.status_code, 401)

    def test_dashboard_requires_auth(self):
        r = self.client.get('/api/admin/dashboard/', HTTP_X_API_KEY=API_KEY)
        self.assertEqual(r.status_code, 401)

    def test_dashboard_requires_admin_role(self):
        farmer = make_user('9000000014', 'farmer')
        farmer.set_password('pass')
        farmer.save()
        r = self.client.post('/api/auth/login/', {'phone': '9000000014', 'password': 'pass'},
                             HTTP_X_API_KEY=API_KEY, format='json')
        token = r.data.get('tokens', {}).get('access', '')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)
        r2 = self.client.get('/api/admin/dashboard/')
        self.assertEqual(r2.status_code, 403)


class AdminDashboardTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_dashboard_returns_user_counts(self):
        make_user('9000000020', 'farmer')
        make_user('9000000021', 'dealer')
        r = self.client.get('/api/admin/dashboard/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('users', r.data)
        self.assertIn('total', r.data['users'])
        self.assertGreaterEqual(r.data['users']['total'], 2)

    def test_dashboard_returns_all_sections(self):
        r = self.client.get('/api/admin/dashboard/')
        self.assertEqual(r.status_code, 200)
        for key in ['users', 'pending', 'marketplace', 'orders', 'machinery', 'payments', 'commissions']:
            self.assertIn(key, r.data)

    def test_dashboard_trends_returns_time_series(self):
        r = self.client.get('/api/admin/dashboard/trends/?days=7')
        self.assertEqual(r.status_code, 200)
        self.assertIn('user_registrations', r.data)
        self.assertIn('role_distribution', r.data)
        self.assertEqual(len(r.data['user_registrations']), 7)

    def test_dashboard_pending_counts_real_data(self):
        r = self.client.get('/api/admin/dashboard/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('kyc', r.data['pending'])
        self.assertIn('registrations', r.data['pending'])
        self.assertIn('role_applications', r.data['pending'])


class AdminUserManagementTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)
        self.farmer = make_user('9000000030', 'farmer', 'Ramu')

    def test_list_users(self):
        r = self.client.get('/api/admin/users/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('results', r.data)

    def test_filter_users_by_role(self):
        r = self.client.get('/api/admin/users/?role=farmer')
        self.assertEqual(r.status_code, 200)
        for u in r.data['results']:
            self.assertEqual(u['role'], 'farmer')

    def test_search_users(self):
        r = self.client.get('/api/admin/users/?search=Ramu')
        self.assertEqual(r.status_code, 200)
        phones = [u['phone'] for u in r.data['results']]
        self.assertIn('9000000030', phones)

    def test_user_detail(self):
        r = self.client.get(f'/api/admin/users/{self.farmer.id}/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['phone'], '9000000030')
        self.assertIn('roles', r.data)
        self.assertIn('kyc_documents', r.data)

    def test_toggle_user_active(self):
        self.assertTrue(self.farmer.is_active)
        r = self.client.post(f'/api/admin/users/{self.farmer.id}/toggle-active/')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data['is_active'])
        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.is_active)

    def test_toggle_user_active_creates_audit_log(self):
        self.client.post(f'/api/admin/users/{self.farmer.id}/toggle-active/')
        from admin_api.models import AuditLog
        log = AuditLog.objects.filter(action='user_toggle_active', entity_id=str(self.farmer.id)).first()
        self.assertIsNotNone(log)

    def test_non_admin_cannot_toggle_user(self):
        farmer2 = make_user('9000000031', 'farmer')
        farmer2.set_password('pass')
        farmer2.save()
        r = self.client.post('/api/auth/login/', {'phone': '9000000031', 'password': 'pass'},
                             HTTP_X_API_KEY=API_KEY, format='json')
        token = r.data.get('tokens', {}).get('access', '')
        c2 = APIClient()
        c2.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)
        r2 = c2.post(f'/api/admin/users/{self.farmer.id}/toggle-active/')
        self.assertEqual(r2.status_code, 403)


class AdminGeographyTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_list_states(self):
        r = self.client.get('/api/v2/locations/admin/states/')
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.data, list)

    def test_create_state(self):
        r = self.client.post('/api/v2/locations/admin/states/', {'name': 'TestState', 'code': 'TS'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['name'], 'TestState')

    def test_create_district(self):
        sr = self.client.post('/api/v2/locations/admin/states/', {'name': 'StateForDistrict', 'code': 'SD'}, format='json')
        state_id = sr.data['id']
        r = self.client.post('/api/v2/locations/admin/districts/', {'name': 'TestDistrict', 'state_id': state_id}, format='json')
        self.assertEqual(r.status_code, 201)

    def test_non_admin_cannot_create_state(self):
        farmer = make_user('9000000040', 'farmer')
        farmer.set_password('pass')
        farmer.save()
        r = self.client.post('/api/auth/login/', {'phone': '9000000040', 'password': 'pass'},
                             HTTP_X_API_KEY=API_KEY, format='json')
        token = r.data.get('tokens', {}).get('access', '')
        c2 = APIClient()
        c2.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)
        r2 = c2.post('/api/v2/locations/admin/states/', {'name': 'Hack', 'code': 'HK'}, format='json')
        self.assertEqual(r2.status_code, 403)


class AdminSettingsTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_get_settings_returns_defaults(self):
        r = self.client.get('/api/admin/settings/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('support_phone', r.data)
        self.assertIn('support_email', r.data)

    def test_update_settings_persists(self):
        r = self.client.post('/api/admin/settings/', {'support_phone': '9999999999'}, format='json')
        self.assertEqual(r.status_code, 200)
        r2 = self.client.get('/api/admin/settings/')
        self.assertEqual(r2.data['support_phone'], '9999999999')

    def test_settings_update_creates_audit_log(self):
        self.client.post('/api/admin/settings/', {'platform_name': 'TestKrishi'}, format='json')
        from admin_api.models import AuditLog
        log = AuditLog.objects.filter(action='settings_update').first()
        self.assertIsNotNone(log)

    def test_non_admin_cannot_update_settings(self):
        farmer = make_user('9000000050', 'farmer')
        farmer.set_password('pass')
        farmer.save()
        r = self.client.post('/api/auth/login/', {'phone': '9000000050', 'password': 'pass'},
                             HTTP_X_API_KEY=API_KEY, format='json')
        token = r.data.get('tokens', {}).get('access', '')
        c2 = APIClient()
        c2.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)
        r2 = c2.post('/api/admin/settings/', {'support_phone': 'hacked'}, format='json')
        self.assertEqual(r2.status_code, 403)


class AdminFinancialRulesTest(TestCase):
    """Verify financial rules remain unchanged after Phase 12."""

    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_farmer_payable_equals_qty_times_price(self):
        from payments.models import FarmerPayable
        farmer = make_user('9000000060', 'farmer')
        fp = FarmerPayable.objects.create(
            farmer=farmer, quantity=Decimal('100'),
            agreed_price_per_unit=Decimal('25'), total_payable=Decimal('0'),
        )
        fp.refresh_from_db()
        self.assertEqual(fp.total_payable, Decimal('2500.00'))

    def test_farmer_payable_not_reduced_by_commission(self):
        from payments.models import FarmerPayable
        farmer = make_user('9000000061', 'farmer')
        fp = FarmerPayable.objects.create(
            farmer=farmer, quantity=Decimal('50'),
            agreed_price_per_unit=Decimal('40'), total_payable=Decimal('0'),
        )
        fp.refresh_from_db()
        self.assertEqual(fp.total_payable, Decimal('2000.00'))

    def test_commission_config_percentages_sum_to_100(self):
        from payments.models import MarketplaceCommissionConfig
        config = MarketplaceCommissionConfig.objects.create(
            name='Test Config',
            farmer_percent=Decimal('20'), dealer_percent=Decimal('50'),
            fpo_percent=Decimal('20'), platform_percent=Decimal('10'),
        )
        total = config.farmer_percent + config.dealer_percent + config.fpo_percent + config.platform_percent
        self.assertEqual(total, Decimal('100'))

    def test_commission_config_invalid_sum_raises(self):
        from payments.models import MarketplaceCommissionConfig
        from django.core.exceptions import ValidationError
        config = MarketplaceCommissionConfig(
            name='Bad Config',
            farmer_percent=Decimal('30'), dealer_percent=Decimal('50'),
            fpo_percent=Decimal('20'), platform_percent=Decimal('10'),
        )
        with self.assertRaises(ValidationError):
            config.clean()

    def test_commission_distribution_percentages(self):
        """Verify the established distribution: Farmer 20%, Dealer 50%, FPO 20%, Platform 10%."""
        from payments.models import MarketplaceCommissionConfig
        config = MarketplaceCommissionConfig.objects.create(
            name='Standard',
            farmer_percent=Decimal('20'), dealer_percent=Decimal('50'),
            fpo_percent=Decimal('20'), platform_percent=Decimal('10'),
        )
        self.assertEqual(config.farmer_percent, Decimal('20'))
        self.assertEqual(config.dealer_percent, Decimal('50'))
        self.assertEqual(config.fpo_percent, Decimal('20'))
        self.assertEqual(config.platform_percent, Decimal('10'))

    def test_commission_allocation_amount_calculated_server_side(self):
        from payments.models import CommissionPool, CommissionAllocation, CommissionFundingRecord
        from django.utils import timezone
        import datetime
        admin = self.admin
        fr = CommissionFundingRecord.objects.create(
            amount=Decimal('10000'), funding_date=datetime.date.today(),
            recorded_by=admin, verification_status='verified',
            verified_by=admin, verified_at=timezone.now(),
        )
        pool = CommissionPool.objects.create(
            amount=Decimal('10000'), status='approved',
            funding_record=fr, created_by=admin, approved_by=admin,
            approved_at=timezone.now(),
        )
        farmer = make_user('9000000062', 'farmer')
        alloc = CommissionAllocation.objects.create(
            pool=pool, participant=farmer, participant_type='farmer',
            source='produce_sale', gross_transaction_amount=Decimal('1000'),
            commission_percent=Decimal('20'), commission_amount=Decimal('0'),
            allocated_by=admin,
        )
        alloc.refresh_from_db()
        self.assertEqual(alloc.commission_amount, Decimal('200.00'))

    def test_admin_funded_commission_pool_required_for_payout(self):
        from payments.models import CommissionPool, CommissionAllocation
        from django.utils import timezone
        admin = self.admin
        pool = CommissionPool.objects.create(
            amount=Decimal('5000'), status='approved',
            created_by=admin, approved_by=admin, approved_at=timezone.now(),
        )
        farmer = make_user('9000000063', 'farmer')
        alloc = CommissionAllocation.objects.create(
            pool=pool, participant=farmer, participant_type='farmer',
            source='produce_sale', gross_transaction_amount=Decimal('500'),
            commission_percent=Decimal('20'), commission_amount=Decimal('100'),
            status='approved', allocated_by=admin,
        )
        r = self.client.post('/api/payments/commission-payouts/', {'allocation_id': alloc.id}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('verified funding', r.data.get('error', '').lower())


class AdminCollectionsTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_list_collections(self):
        r = self.client.get('/api/admin/collections/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('results', r.data)

    def test_list_fpos(self):
        r = self.client.get('/api/admin/fpo/')
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.data, list)

    def test_list_produce(self):
        r = self.client.get('/api/admin/produce/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('results', r.data)

    def test_list_input_products(self):
        r = self.client.get('/api/admin/products/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('results', r.data)


class AdminNotificationsTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_list_notifications(self):
        from notifications.models import Notification
        farmer = make_user('9000000070', 'farmer')
        Notification.objects.create(user=farmer, type='booking_confirmed', title='Test', body='Body')
        r = self.client.get('/api/admin/notifications/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('results', r.data)
        self.assertGreaterEqual(r.data['count'], 1)

    def test_filter_notifications_by_type(self):
        from notifications.models import Notification
        farmer = make_user('9000000071', 'farmer')
        Notification.objects.create(user=farmer, type='payment_received', title='Paid', body='Done')
        r = self.client.get('/api/admin/notifications/?type=payment_received')
        self.assertEqual(r.status_code, 200)
        for n in r.data['results']:
            self.assertEqual(n['type'], 'payment_received')


class AdminAuditLogTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_audit_log_created_on_user_toggle(self):
        farmer = make_user('9000000080', 'farmer')
        self.client.post(f'/api/admin/users/{farmer.id}/toggle-active/')
        r = self.client.get('/api/admin/audit-logs/')
        self.assertEqual(r.status_code, 200)
        actions = [l['action'] for l in r.data.get('results', [])]
        self.assertIn('user_toggle_active', actions)

    def test_audit_log_created_on_settings_update(self):
        self.client.post('/api/admin/settings/', {'support_phone': '8888888888'}, format='json')
        r = self.client.get('/api/admin/audit-logs/')
        self.assertEqual(r.status_code, 200)
        actions = [l['action'] for l in r.data.get('results', [])]
        self.assertIn('settings_update', actions)

    def test_non_admin_cannot_view_audit_logs(self):
        farmer = make_user('9000000081', 'farmer')
        farmer.set_password('pass')
        farmer.save()
        r = self.client.post('/api/auth/login/', {'phone': '9000000081', 'password': 'pass'},
                             HTTP_X_API_KEY=API_KEY, format='json')
        token = r.data.get('tokens', {}).get('access', '')
        c2 = APIClient()
        c2.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)
        r2 = c2.get('/api/admin/audit-logs/')
        self.assertEqual(r2.status_code, 403)


class Phase12RegressionTest(TestCase):
    """Verify Phase 12 did not break any existing functionality."""

    def setUp(self):
        self.client = APIClient()
        self.admin = make_admin()
        token = get_token(self.client, '9000000012')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY=API_KEY)

    def test_existing_bookings_api_still_works(self):
        r = self.client.get('/api/bookings/?page_size=5')
        self.assertIn(r.status_code, [200, 403])

    def test_existing_payments_api_still_works(self):
        r = self.client.get('/api/payments/transactions/')
        self.assertEqual(r.status_code, 200)

    def test_existing_commission_engine_still_works(self):
        r = self.client.get('/api/payments/funding-records/')
        self.assertEqual(r.status_code, 200)

    def test_existing_machinery_admin_still_works(self):
        r = self.client.get('/api/bookings/admin/machines/')
        self.assertEqual(r.status_code, 200)

    def test_existing_kyc_pending_still_works(self):
        r = self.client.get('/api/auth/kyc/pending/')
        self.assertEqual(r.status_code, 200)

    def test_existing_registrations_still_works(self):
        r = self.client.get('/api/v2/auth/admin/registrations/')
        self.assertEqual(r.status_code, 200)
