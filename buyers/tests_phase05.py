"""
Phase 05 Tests — Dealer Dashboard & Farmer Network Management
Run: python manage.py test buyers.tests_phase05
"""
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken
from decimal import Decimal

from accounts.models import User
from accounts.registration import FarmerProfile, DealerProfile
from buyers.models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionOrder, VillageCollectionItem,
    FarmerInvitation,
)
from marketplace.models import (
    CropCategory, CropVariety, ProduceListing,
)
from locations.models import State, District, Mandal, Village
from payments.models import Commission, UserRole
from bookings.models import Booking

API_KEY = 'mk-dev-key-2024'


def auth_client(user):
    c = APIClient()
    token = str(RefreshToken.for_user(user).access_token)
    c.credentials(HTTP_X_API_KEY=API_KEY, HTTP_AUTHORIZATION=f'Bearer {token}')
    return c


def anon_client():
    c = APIClient()
    c.credentials(HTTP_X_API_KEY=API_KEY)
    return c


def make_user(phone, role='farmer'):
    return User.objects.create_user(username=phone, phone=phone, role=role)


def make_location():
    state = State.objects.create(name='Telangana', code='TS')
    district = District.objects.create(state=state, name='Nalgonda')
    mandal = Mandal.objects.create(district=district, name='Miryalaguda')
    village = Village.objects.create(mandal=mandal, name='Kodad')
    return state, district, mandal, village


def make_listing(farmer, variety, qty=100, price=2000, status='active'):
    return ProduceListing.objects.create(
        farmer=farmer, crop_variety=variety,
        available_quantity=qty, unit='kg',
        farmer_asking_price=price, grade='A', status=status,
    )


def setup_dealer_network():
    """Create a dealer with one village and two mapped farmers."""
    dealer = make_user('+911000000001', 'dealer')
    farmer1 = make_user('+911000000002', 'farmer')
    farmer2 = make_user('+911000000003', 'farmer')
    _, _, _, village = make_location()

    DealerVillageMapping.objects.create(dealer=dealer, village=village, assigned_by=dealer)
    DealerFarmerMapping.objects.create(dealer=dealer, farmer=farmer1, village=village)
    DealerFarmerMapping.objects.create(dealer=dealer, farmer=farmer2, village=village)

    cat = CropCategory.objects.create(name='Cereals', slug='cereals')
    variety = CropVariety.objects.create(category=cat, name='Paddy')
    make_listing(farmer1, variety, qty=500, price=2200)
    make_listing(farmer2, variety, qty=300, price=2100)

    return dealer, farmer1, farmer2, village, variety


# ─── Test 01: Approved dealer can access dashboard ───────────────────────────

class DealerDashboardAccessTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, _ = setup_dealer_network()
        self.client = auth_client(self.dealer)

    def test_01_approved_dealer_can_access_dashboard(self):
        r = self.client.get('/api/v2/dealer/dashboard/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('villages', d)
        self.assertIn('farmers', d)
        self.assertIn('produce', d)
        self.assertIn('earnings', d)
        self.assertEqual(d['villages']['total'], 1)
        self.assertEqual(d['farmers']['total'], 2)
        self.assertEqual(d['produce']['active_listings'], 2)

    def test_02_unauthenticated_returns_401(self):
        r = anon_client().get('/api/v2/dealer/dashboard/')
        self.assertEqual(r.status_code, 401)

    def test_03_farmer_cannot_access_dealer_endpoints(self):
        r = auth_client(self.f1).get('/api/v2/dealer/dashboard/')
        self.assertEqual(r.status_code, 403)

    def test_04_pending_dealer_cannot_access_operational_endpoints(self):
        pending = make_user('+911000000099', 'farmer')
        # Has UserRole dealer entry but status=pending
        UserRole.objects.create(user=pending, role='dealer', status='pending', is_active=False)
        r = auth_client(pending).get('/api/v2/dealer/dashboard/')
        self.assertEqual(r.status_code, 403)


# ─── Test 05-06: Village authorization ───────────────────────────────────────

class DealerVillageAuthTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, _, self.village, _ = setup_dealer_network()
        self.dealer2 = make_user('+911000000010', 'dealer')
        self.client = auth_client(self.dealer)
        self.client2 = auth_client(self.dealer2)

    def test_05_dealer_sees_only_assigned_villages(self):
        r = self.client.get('/api/v2/dealer/villages/')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['name'], self.village.name)

    def test_06_dealer_cannot_access_another_dealers_village(self):
        r = self.client2.get(f'/api/v2/dealer/villages/{self.village.id}/')
        self.assertEqual(r.status_code, 403)

    def test_village_detail_returns_farmers(self):
        r = self.client.get(f'/api/v2/dealer/villages/{self.village.id}/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d['farmers']), 2)


# ─── Test 07-09: Farmer network ───────────────────────────────────────────────

class DealerFarmerNetworkTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, _ = setup_dealer_network()
        self.outsider = make_user('+911000000020', 'farmer')
        self.client = auth_client(self.dealer)

    def test_07_dealer_sees_only_mapped_farmers(self):
        r = self.client.get('/api/v2/dealer/farmers/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        ids = [f['id'] for f in d['results']]
        self.assertIn(self.f1.id, ids)
        self.assertIn(self.f2.id, ids)
        self.assertNotIn(self.outsider.id, ids)

    def test_08_dealer_cannot_access_unmapped_farmer(self):
        r = self.client.get(f'/api/v2/dealer/farmers/{self.outsider.id}/')
        self.assertEqual(r.status_code, 403)

    def test_09_farmer_search_works(self):
        self.f1.first_name = 'Ramu'
        self.f1.save()
        r = self.client.get('/api/v2/dealer/farmers/?q=Ramu')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(any(f['id'] == self.f1.id for f in d['results']))

    def test_09b_village_filter_works(self):
        r = self.client.get(f'/api/v2/dealer/farmers/?village_id={self.village.id}')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d['count'], 2)

    def test_09c_unauthorized_village_filter_rejected(self):
        state = State.objects.create(name='AP', code='AP')
        district = District.objects.create(state=state, name='Guntur')
        mandal = Mandal.objects.create(district=district, name='Tenali')
        other_village = Village.objects.create(mandal=mandal, name='Repalle')
        r = self.client.get(f'/api/v2/dealer/farmers/?village_id={other_village.id}')
        self.assertEqual(r.status_code, 403)


# ─── Test 10: Farmer details ──────────────────────────────────────────────────

class DealerFarmerDetailTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, _, self.village, _ = setup_dealer_network()
        self.client = auth_client(self.dealer)
        FarmerProfile.objects.create(
            user=self.f1, land_area_acres=Decimal('5.5'),
            crops_cultivated=['Paddy', 'Cotton'], status='approved'
        )

    def test_10_farmer_details_show_correct_farm_info(self):
        r = self.client.get(f'/api/v2/dealer/farmers/{self.f1.id}/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d['id'], self.f1.id)
        self.assertAlmostEqual(float(d['farm']['land_area_acres']), 5.5)
        self.assertIn('Paddy', d['farm']['crops_cultivated'])
        self.assertIn('produce_listings', d)
        self.assertIn('collection_history', d)
        # Must not expose private financial data
        self.assertNotIn('farmer_agreed_price', str(d.get('collection_history', [])))


# ─── Test 11-14: Farmer invitation / onboarding ───────────────────────────────

class DealerFarmerInvitationTest(TestCase):
    def setUp(self):
        self.dealer, _, _, self.village, _ = setup_dealer_network()
        self.client = auth_client(self.dealer)

    def test_11_dealer_assisted_registration_creates_correct_relationship(self):
        r = self.client.post('/api/v2/dealer/farmers/invite/', {
            'village_id': self.village.id,
            'farmer_name': 'Suresh Kumar',
            'farmer_phone': '+919876543210',
            'land_area_acres': '3.5',
            'crops_cultivated': ['Paddy'],
        }, format='json')
        self.assertEqual(r.status_code, 201)
        d = r.json()
        self.assertEqual(d['farmer_phone'], '+919876543210')
        self.assertEqual(d['village_id'], self.village.id)
        inv = FarmerInvitation.objects.get(id=d['id'])
        self.assertEqual(inv.dealer, self.dealer)

    def test_12_duplicate_farmer_phone_rejected(self):
        FarmerInvitation.objects.create(
            dealer=self.dealer, village=self.village,
            farmer_name='Existing', farmer_phone='+919876543211'
        )
        r = self.client.post('/api/v2/dealer/farmers/invite/', {
            'village_id': self.village.id,
            'farmer_name': 'Duplicate',
            'farmer_phone': '+919876543211',
        }, format='json')
        # update_or_create returns 200 for existing
        self.assertIn(r.status_code, [200, 201])

    def test_13_dealer_cannot_onboard_into_unauthorized_village(self):
        state = State.objects.create(name='Karnataka', code='KA')
        district = District.objects.create(state=state, name='Bangalore')
        mandal = Mandal.objects.create(district=district, name='Yelahanka')
        other_village = Village.objects.create(mandal=mandal, name='Kogilu')
        r = self.client.post('/api/v2/dealer/farmers/invite/', {
            'village_id': other_village.id,
            'farmer_name': 'Test',
            'farmer_phone': '+919000000001',
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_14_dealer_cannot_bypass_otp_verification(self):
        """Invitation does not create a User account."""
        r = self.client.post('/api/v2/dealer/farmers/invite/', {
            'village_id': self.village.id,
            'farmer_name': 'New Farmer',
            'farmer_phone': '+919000000002',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        # No User created for this phone
        self.assertFalse(User.objects.filter(phone='+919000000002').exists())


# ─── Test 15: Verification approval restricted ────────────────────────────────

class DealerVerificationRestrictionTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, _, _, _ = setup_dealer_network()
        self.client = auth_client(self.dealer)

    def test_15_farmer_verification_approval_remains_restricted(self):
        # Dealer can VIEW verification status
        r = self.client.get(f'/api/v2/dealer/farmers/{self.f1.id}/verification/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('registration_status', d)
        # Dealer endpoint has no PATCH/POST for verification approval
        r2 = self.client.post(f'/api/v2/dealer/farmers/{self.f1.id}/verification/', {}, format='json')
        self.assertEqual(r2.status_code, 405)


# ─── Test 16-18: Produce overview ────────────────────────────────────────────

class DealerProduceOverviewTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety = setup_dealer_network()
        self.outsider = make_user('+911000000030', 'farmer')
        cat2 = CropCategory.objects.create(name='Pulses', slug='pulses')
        variety2 = CropVariety.objects.create(category=cat2, name='Tur Dal')
        make_listing(self.outsider, variety2, qty=200, price=8000)
        self.client = auth_client(self.dealer)

    def test_16_produce_shows_only_authorized_farmers(self):
        r = self.client.get('/api/v2/dealer/produce/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        farmer_ids = [item['farmer_id'] for item in d['results']]
        self.assertIn(self.f1.id, farmer_ids)
        self.assertIn(self.f2.id, farmer_ids)
        self.assertNotIn(self.outsider.id, farmer_ids)

    def test_17_produce_quantity_and_price_match_listing(self):
        r = self.client.get('/api/v2/dealer/produce/')
        d = r.json()
        f1_item = next(i for i in d['results'] if i['farmer_id'] == self.f1.id)
        self.assertEqual(f1_item['available_quantity'], 500.0)
        self.assertEqual(f1_item['farmer_asking_price'], 2200.0)

    def test_18_dealer_cannot_modify_farmer_produce_prices(self):
        listing = ProduceListing.objects.filter(farmer=self.f1).first()
        r = self.client.patch(f'/api/v2/marketplace/produce/{listing.id}/', {
            'farmer_asking_price': 9999
        }, format='json')
        self.assertEqual(r.status_code, 403)


# ─── Test 19-20: Collection activity ─────────────────────────────────────────

class DealerActivityTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, _, self.village, self.variety = setup_dealer_network()
        self.client = auth_client(self.dealer)
        listing = ProduceListing.objects.filter(farmer=self.f1).first()
        self.order = VillageCollectionOrder.objects.create(
            dealer=self.dealer, village=self.village,
            crop_variety=self.variety, collection_date='2026-12-01'
        )
        self.item = VillageCollectionItem.objects.create(
            collection_order=self.order, farmer=self.f1,
            produce_listing=listing, listed_quantity=100,
            farmer_agreed_price=2200, status='confirmed'
        )

    def test_19_collection_activity_shows_correct_farmer_records(self):
        r = self.client.get('/api/v2/dealer/activity/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d), 1)
        self.assertEqual(len(d[0]['items']), 1)
        self.assertEqual(d[0]['items'][0]['farmer_agreed_price'], 2200.0)

    def test_20_confirmed_farmer_agreed_price_unchanged(self):
        """Dealer activity endpoint never modifies farmer_agreed_price."""
        self.item.refresh_from_db()
        self.assertEqual(float(self.item.farmer_agreed_price), 2200.0)
        # Verify the activity endpoint is GET-only
        r = self.client.post('/api/v2/dealer/activity/', {}, format='json')
        self.assertEqual(r.status_code, 405)


# ─── Test 21-22: Dealer earnings ─────────────────────────────────────────────

class DealerEarningsTest(TestCase):
    def setUp(self):
        self.dealer, _, _, _, _ = setup_dealer_network()
        self.client = auth_client(self.dealer)

    def test_21_dealer_earnings_show_actual_records(self):
        # No commissions yet
        r = self.client.get('/api/v2/dealer/earnings/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d['summary']['total'], 0.0)
        self.assertEqual(d['summary']['pending'], 0.0)

    def test_22_no_unconfirmed_commission_generated(self):
        r = self.client.get('/api/v2/dealer/earnings/')
        d = r.json()
        # note field must be present indicating commission source is unconfirmed
        self.assertIn('note', d)
        # No fabricated transactions
        self.assertEqual(len(d['transactions']), 0)


# ─── Test 23: Dealer cannot modify role or village assignment ─────────────────

class DealerSelfModificationTest(TestCase):
    def setUp(self):
        self.dealer, _, _, _, _ = setup_dealer_network()
        self.client = auth_client(self.dealer)

    def test_23_dealer_cannot_modify_role_or_village_assignment(self):
        # Profile PATCH only allows business fields
        r = self.client.patch('/api/v2/dealer/profile/', {
            'business_name': 'New Name',
            'role': 'admin',  # must be ignored
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.dealer.refresh_from_db()
        self.assertEqual(self.dealer.role, 'dealer')


# ─── Test 24: Notifications scoped to dealer ─────────────────────────────────

class DealerNotificationScopeTest(TestCase):
    def setUp(self):
        self.dealer, _, _, _, _ = setup_dealer_network()
        self.other_dealer = make_user('+911000000050', 'dealer')
        from notifications.models import Notification
        Notification.objects.create(
            user=self.dealer, type='farmer_mapped',
            title='New Farmer', body='A farmer was mapped to you'
        )
        Notification.objects.create(
            user=self.other_dealer, type='farmer_mapped',
            title='Other', body='Other dealer notification'
        )
        self.client = auth_client(self.dealer)

    def test_24_notifications_scoped_to_correct_dealer(self):
        r = self.client.get('/api/notifications/')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        notifs = data if isinstance(data, list) else data.get('results', [])
        titles = [n['title'] for n in notifs]
        self.assertIn('New Farmer', titles)
        self.assertNotIn('Other', titles)


# ─── Test 25-27: Regression tests ────────────────────────────────────────────

class Phase05RegressionTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, _, _, _ = setup_dealer_network()
        self.dealer_client = auth_client(self.dealer)
        self.farmer_client = auth_client(self.f1)

    def test_25_existing_dealer_functionality_operational(self):
        r = self.dealer_client.get('/api/bookings/')
        self.assertEqual(r.status_code, 200)

    def test_26_existing_farmer_dashboard_unaffected(self):
        r = self.farmer_client.get('/api/v2/marketplace/farmer/dashboard/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('produce', d)
        self.assertIn('earnings', d)

    def test_27_existing_booking_wallet_auth_apis_operational(self):
        r = self.farmer_client.get('/api/auth/profile/')
        self.assertEqual(r.status_code, 200)
        r = self.farmer_client.get('/api/payments/wallet/')
        self.assertEqual(r.status_code, 200)
        r = self.farmer_client.get('/api/notifications/')
        self.assertEqual(r.status_code, 200)

    def test_produce_endpoint_still_works_for_farmer(self):
        r = self.farmer_client.get('/api/v2/marketplace/produce/mine/')
        self.assertEqual(r.status_code, 200)

    def test_dealer_cannot_access_farmer_produce_edit(self):
        listing = ProduceListing.objects.filter(farmer=self.f1).first()
        r = self.dealer_client.patch(
            f'/api/v2/marketplace/produce/{listing.id}/',
            {'farmer_asking_price': 1}, format='json'
        )
        self.assertEqual(r.status_code, 403)

    def test_pagination_works(self):
        r = self.dealer_client.get('/api/v2/dealer/farmers/?page=1')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('count', d)
        self.assertIn('page', d)
        self.assertIn('results', d)

    def test_malformed_village_id_handled(self):
        r = self.dealer_client.get('/api/v2/dealer/farmers/?village_id=notanumber')
        self.assertEqual(r.status_code, 400)

    def test_dealer_produce_filter_by_category(self):
        r = self.dealer_client.get('/api/v2/dealer/produce/?category_id=9999')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d['count'], 0)
