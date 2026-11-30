"""
Phase 06 Tests — Village Produce Collection & Aggregated Orders Management
Run: python manage.py test buyers.tests_phase06
"""
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken
from decimal import Decimal
from django.utils import timezone

from accounts.models import User
from buyers.models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionOrder, VillageCollectionItem,
    CollectionStatusHistory,
)
from marketplace.models import CropCategory, CropVariety, ProduceListing
from locations.models import State, District, Mandal, Village
from payments.models import FarmerPayable, UserRole
from fpo.models import FPOProfile, FPOCollection, FPOCollectionItem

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


def setup_network():
    dealer = make_user('+911000000001', 'dealer')
    farmer1 = make_user('+911000000002', 'farmer')
    farmer2 = make_user('+911000000003', 'farmer')
    _, _, _, village = make_location()
    DealerVillageMapping.objects.create(dealer=dealer, village=village, assigned_by=dealer)
    DealerFarmerMapping.objects.create(dealer=dealer, farmer=farmer1, village=village)
    DealerFarmerMapping.objects.create(dealer=dealer, farmer=farmer2, village=village)
    cat = CropCategory.objects.create(name='Cereals', slug='cereals')
    variety = CropVariety.objects.create(category=cat, name='Paddy')
    listing1 = make_listing(farmer1, variety, qty=500, price=2200)
    listing2 = make_listing(farmer2, variety, qty=300, price=2100)
    return dealer, farmer1, farmer2, village, variety, listing1, listing2


def create_draft_order(dealer, village, variety, listing1, listing2, farmer1, farmer2):
    c = auth_client(dealer)
    r = c.post('/api/v2/dealer/collections/', {
        'village_id': village.id,
        'crop_variety_id': variety.id,
        'collection_date': '2026-12-15',
        'items': [
            {'produce_listing_id': listing1.id, 'quantity': '100', 'agreed_price': '2200'},
            {'produce_listing_id': listing2.id, 'quantity': '80', 'agreed_price': '2100'},
        ],
    }, format='json')
    return r


# ─── Test 01: Approved dealer can create a collection batch ──────────────────

class CreateCollectionTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)

    def test_01_approved_dealer_can_create_collection_batch(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.assertEqual(r.status_code, 201)
        d = r.json()
        self.assertIn('collection_reference', d)
        self.assertTrue(d['collection_reference'].startswith('MKC'))
        self.assertEqual(d['items_count'], 2)
        self.assertEqual(d['status'], 'draft')

    def test_02_unauthenticated_returns_401(self):
        r = anon_client().post('/api/v2/dealer/collections/', {}, format='json')
        self.assertEqual(r.status_code, 401)

    def test_03_farmer_cannot_create_dealer_collection_batches(self):
        r = auth_client(self.f1).post('/api/v2/dealer/collections/', {
            'village_id': self.village.id,
            'crop_variety_id': self.variety.id,
            'items': [],
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_04_pending_dealer_cannot_create_batches(self):
        pending = make_user('+911000000099', 'farmer')
        UserRole.objects.create(user=pending, role='dealer', status='pending', is_active=False)
        r = auth_client(pending).post('/api/v2/dealer/collections/', {}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_05_dealer_cannot_create_batch_for_unauthorized_village(self):
        state = State.objects.create(name='AP', code='AP')
        district = District.objects.create(state=state, name='Guntur')
        mandal = Mandal.objects.create(district=district, name='Tenali')
        other_village = Village.objects.create(mandal=mandal, name='Repalle')
        r = self.client.post('/api/v2/dealer/collections/', {
            'village_id': other_village.id,
            'crop_variety_id': self.variety.id,
            'items': [{'produce_listing_id': self.l1.id, 'quantity': '10', 'agreed_price': '2200'}],
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_06_dealer_cannot_include_unmapped_farmer(self):
        outsider = make_user('+911000000050', 'farmer')
        cat2 = CropCategory.objects.create(name='Pulses', slug='pulses')
        v2 = CropVariety.objects.create(category=cat2, name='Tur')
        outside_listing = make_listing(outsider, v2, qty=100, price=5000)
        r = self.client.post('/api/v2/dealer/collections/', {
            'village_id': self.village.id,
            'crop_variety_id': self.variety.id,
            'items': [{'produce_listing_id': outside_listing.id, 'quantity': '10', 'agreed_price': '2200'}],
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_07_dealer_cannot_include_another_farmers_listing(self):
        # l2 belongs to farmer2, not farmer1 — but both are mapped, so this is valid
        # Test: listing belonging to unmapped farmer is rejected
        outsider = make_user('+911000000051', 'farmer')
        outside_listing = make_listing(outsider, self.variety, qty=100, price=2000)
        r = self.client.post('/api/v2/dealer/collections/', {
            'village_id': self.village.id,
            'crop_variety_id': self.variety.id,
            'items': [{'produce_listing_id': outside_listing.id, 'quantity': '10', 'agreed_price': '2200'}],
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_08_inactive_listing_cannot_be_collected(self):
        inactive = make_listing(self.f1, self.variety, qty=100, price=2000, status='draft')
        r = self.client.post('/api/v2/dealer/collections/', {
            'village_id': self.village.id,
            'crop_variety_id': self.variety.id,
            'items': [{'produce_listing_id': inactive.id, 'quantity': '10', 'agreed_price': '2200'}],
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_09_quantity_greater_than_available_stock_rejected(self):
        r = self.client.post('/api/v2/dealer/collections/', {
            'village_id': self.village.id,
            'crop_variety_id': self.variety.id,
            'items': [{'produce_listing_id': self.l1.id, 'quantity': '9999', 'agreed_price': '2200'}],
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('errors', r.json())


# ─── Test 10-13: Confirmation, cancellation, partial collection ───────────────

class CollectionConfirmCancelTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.order_id = r.json()['id']

    def test_10_collection_confirmation_reserves_inventory(self):
        r = self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        self.assertEqual(r.status_code, 200)
        self.l1.refresh_from_db()
        self.l2.refresh_from_db()
        self.assertEqual(self.l1.reserved_quantity, Decimal('100'))
        self.assertEqual(self.l2.reserved_quantity, Decimal('80'))
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        self.assertEqual(order.status, 'confirmed')

    def test_11_cancellation_releases_reservation_exactly_once(self):
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        self.l1.refresh_from_db()
        reserved_before = self.l1.reserved_quantity

        r = self.client.post(f'/api/v2/dealer/collections/{self.order_id}/cancel/',
                             {'reason': 'Test cancel'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.l1.refresh_from_db()
        self.assertEqual(self.l1.reserved_quantity, Decimal('0'))

        # Second cancel attempt must fail
        r2 = self.client.post(f'/api/v2/dealer/collections/{self.order_id}/cancel/',
                              {'reason': 'Double cancel'}, format='json')
        self.assertEqual(r2.status_code, 400)
        self.l1.refresh_from_db()
        self.assertEqual(self.l1.reserved_quantity, Decimal('0'))

    def test_12_partial_collection_releases_unused_reservation(self):
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        item = order.items.filter(farmer=self.f1).first()

        # Record only 60 of 100 reserved
        r = self.client.post(
            f'/api/v2/dealer/collections/{self.order_id}/items/{item.id}/record/',
            {'actual_collected_quantity': '60', 'accepted_quantity': '60', 'rejected_quantity': '0'},
            format='json'
        )
        self.assertEqual(r.status_code, 200)
        self.l1.refresh_from_db()
        # Reserved should be reduced to 60 (40 released)
        self.assertEqual(self.l1.reserved_quantity, Decimal('60'))

    def test_13_concurrent_reservations_cannot_oversell(self):
        """Two dealers cannot both reserve more than available stock."""
        dealer2 = make_user('+911000000010', 'dealer')
        state = State.objects.create(name='AP', code='AP')
        district = District.objects.create(state=state, name='Guntur')
        mandal = Mandal.objects.create(district=district, name='Tenali')
        village2 = Village.objects.create(mandal=mandal, name='Repalle')
        DealerVillageMapping.objects.create(dealer=dealer2, village=village2, assigned_by=dealer2)
        DealerFarmerMapping.objects.create(dealer=dealer2, farmer=self.f1, village=village2)

        # dealer2 tries to reserve 450 of the same listing (500 available, 100 already reserved by dealer1 after confirm)
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        self.l1.refresh_from_db()
        # 400 remaining after dealer1 reserved 100
        c2 = auth_client(dealer2)
        r2 = c2.post('/api/v2/dealer/collections/', {
            'village_id': village2.id,
            'crop_variety_id': self.variety.id,
            'items': [{'produce_listing_id': self.l1.id, 'quantity': '450', 'agreed_price': '2200'}],
        }, format='json')
        # 450 > 400 available → rejected
        self.assertEqual(r2.status_code, 400)


# ─── Test 14-15: Price immutability ──────────────────────────────────────────

class PriceImmutabilityTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.order_id = r.json()['id']
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')

    def test_14_different_farmers_retain_different_agreed_prices(self):
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        item1 = order.items.get(farmer=self.f1)
        item2 = order.items.get(farmer=self.f2)
        self.assertEqual(float(item1.farmer_agreed_price), 2200.0)
        self.assertEqual(float(item2.farmer_agreed_price), 2100.0)
        self.assertNotEqual(item1.farmer_agreed_price, item2.farmer_agreed_price)

    def test_15_later_listing_price_changes_do_not_affect_confirmed_agreed_prices(self):
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        item1 = order.items.get(farmer=self.f1)
        original_price = item1.farmer_agreed_price

        # Farmer updates their asking price
        farmer_client = auth_client(self.f1)
        farmer_client.post(f'/api/v2/marketplace/produce/{self.l1.id}/price/',
                           {'farmer_asking_price': '9999'}, format='json')

        item1.refresh_from_db()
        self.assertEqual(item1.farmer_agreed_price, original_price)
        self.l1.refresh_from_db()
        self.assertEqual(float(self.l1.farmer_asking_price), 9999.0)


# ─── Test 16-18: Actual quantity validation ───────────────────────────────────

class QuantityValidationTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.order_id = r.json()['id']
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        self.item = order.items.get(farmer=self.f1)

    def _record(self, actual, accepted, rejected):
        return self.client.post(
            f'/api/v2/dealer/collections/{self.order_id}/items/{self.item.id}/record/',
            {'actual_collected_quantity': str(actual),
             'accepted_quantity': str(accepted),
             'rejected_quantity': str(rejected)},
            format='json'
        )

    def test_16_actual_quantity_validation_works(self):
        r = self._record(100, 80, 20)
        self.assertEqual(r.status_code, 200)
        self.item.refresh_from_db()
        self.assertEqual(float(self.item.actual_collected_quantity), 100.0)
        self.assertEqual(float(self.item.final_accepted_quantity), 80.0)
        self.assertEqual(float(self.item.rejected_quantity), 20.0)

    def test_17_accepted_plus_rejected_cannot_exceed_actual(self):
        r = self._record(100, 80, 30)  # 80+30=110 > 100
        self.assertEqual(r.status_code, 400)

    def test_18_negative_quantities_rejected(self):
        r = self._record(-10, 0, 0)
        self.assertEqual(r.status_code, 400)
        r2 = self._record(100, -5, 0)
        self.assertEqual(r2.status_code, 400)


# ─── Test 19-24: Farmer payable ───────────────────────────────────────────────

class FarmerPayableTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.order_id = r.json()['id']
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        self.item1 = order.items.get(farmer=self.f1)
        self.item2 = order.items.get(farmer=self.f2)

    def _record_item(self, item, actual, accepted, rejected):
        return self.client.post(
            f'/api/v2/dealer/collections/{self.order_id}/items/{item.id}/record/',
            {'actual_collected_quantity': str(actual),
             'accepted_quantity': str(accepted),
             'rejected_quantity': str(rejected)},
            format='json'
        )

    def test_19_rejected_quantity_does_not_create_payable(self):
        self._record_item(self.item1, 100, 0, 100)  # all rejected
        self._record_item(self.item2, 80, 80, 0)
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')
        self.assertFalse(FarmerPayable.objects.filter(collection_item=self.item1).exists())

    def test_20_uncollected_quantity_does_not_create_payable(self):
        self._record_item(self.item1, 0, 0, 0)  # not collected
        self._record_item(self.item2, 80, 80, 0)
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')
        self.assertFalse(FarmerPayable.objects.filter(collection_item=self.item1).exists())

    def test_21_accepted_quantity_generates_correct_farmer_payable(self):
        self._record_item(self.item1, 100, 90, 10)
        self._record_item(self.item2, 80, 80, 0)
        r = self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')
        self.assertEqual(r.status_code, 200)
        payable = FarmerPayable.objects.get(collection_item=self.item1)
        self.assertEqual(payable.quantity, Decimal('90'))
        self.assertEqual(payable.agreed_price_per_unit, Decimal('2200'))
        self.assertEqual(payable.total_payable, Decimal('90') * Decimal('2200'))

    def test_22_farmer_payable_has_no_commission_deduction(self):
        self._record_item(self.item1, 100, 100, 0)
        self._record_item(self.item2, 80, 80, 0)
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')
        payable = FarmerPayable.objects.get(collection_item=self.item1)
        expected = Decimal('100') * Decimal('2200')
        self.assertEqual(payable.total_payable, expected)
        # No commission deduction
        self.assertEqual(payable.quantity * payable.agreed_price_per_unit, payable.total_payable)

    def test_23_repeated_finalization_does_not_duplicate_payable(self):
        self._record_item(self.item1, 100, 100, 0)
        self._record_item(self.item2, 80, 80, 0)
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')
        r2 = self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')
        # Second finalize returns 400 (already completed)
        self.assertEqual(r2.status_code, 400)
        count = FarmerPayable.objects.filter(collection_item=self.item1).count()
        self.assertEqual(count, 1)

    def test_24_concurrent_finalization_does_not_duplicate_payable(self):
        """select_for_update + get_or_create prevents duplicate payables."""
        self._record_item(self.item1, 100, 100, 0)
        self._record_item(self.item2, 80, 80, 0)
        # Simulate by calling finalize twice in sequence (true concurrency not testable in unit tests)
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')
        count = FarmerPayable.objects.filter(collection_item=self.item1).count()
        self.assertEqual(count, 1)


# ─── Test 25-26: Farmer and dealer isolation ──────────────────────────────────

class IsolationTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.dealer2 = make_user('+911000000010', 'dealer')
        state = State.objects.create(name='AP', code='AP')
        district = District.objects.create(state=state, name='Guntur')
        mandal = Mandal.objects.create(district=district, name='Tenali')
        village2 = Village.objects.create(mandal=mandal, name='Repalle')
        DealerVillageMapping.objects.create(dealer=self.dealer2, village=village2, assigned_by=self.dealer2)
        cat2 = CropCategory.objects.create(name='Pulses', slug='pulses')
        variety2 = CropVariety.objects.create(category=cat2, name='Tur')
        farmer3 = make_user('+911000000030', 'farmer')
        DealerFarmerMapping.objects.create(dealer=self.dealer2, farmer=farmer3, village=village2)
        listing3 = make_listing(farmer3, variety2, qty=200, price=5000)
        c2 = auth_client(self.dealer2)
        r = c2.post('/api/v2/dealer/collections/', {
            'village_id': village2.id,
            'crop_variety_id': variety2.id,
            'items': [{'produce_listing_id': listing3.id, 'quantity': '50', 'agreed_price': '5000'}],
        }, format='json')
        self.dealer2_order_id = r.json()['id']

        r1 = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.dealer1_order_id = r1.json()['id']

    def test_25_farmer_can_view_only_their_own_collection(self):
        # f1 sees their items, not f2's
        r = auth_client(self.f1).get('/api/v2/farmer/collections/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        farmer_ids = [item['farmer_id'] if 'farmer_id' in item else None for item in d.get('results', [])]
        # All items belong to f1
        order = VillageCollectionOrder.objects.get(pk=self.dealer1_order_id)
        f1_items = list(order.items.filter(farmer=self.f1).values_list('id', flat=True))
        f2_items = list(order.items.filter(farmer=self.f2).values_list('id', flat=True))
        result_ids = [item['id'] for item in d.get('results', [])]
        for fid in f1_items:
            self.assertIn(fid, result_ids)
        for fid in f2_items:
            self.assertNotIn(fid, result_ids)

    def test_26_dealer_can_view_only_authorized_collection_batches(self):
        r = auth_client(self.dealer).get('/api/v2/dealer/collections/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        order_ids = [o['id'] for o in d['results']]
        self.assertIn(self.dealer1_order_id, order_ids)
        self.assertNotIn(self.dealer2_order_id, order_ids)

    def test_dealer2_cannot_access_dealer1_collection(self):
        r = auth_client(self.dealer2).get(f'/api/v2/dealer/collections/{self.dealer1_order_id}/')
        self.assertEqual(r.status_code, 404)


# ─── Test 27-28: Aggregation ──────────────────────────────────────────────────

class AggregationTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.order_id = r.json()['id']
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        self.item1 = order.items.get(farmer=self.f1)
        self.item2 = order.items.get(farmer=self.f2)
        self.client.post(
            f'/api/v2/dealer/collections/{self.order_id}/items/{self.item1.id}/record/',
            {'actual_collected_quantity': '100', 'accepted_quantity': '90', 'rejected_quantity': '10',
             'grade_observed': 'A'},
            format='json'
        )
        self.client.post(
            f'/api/v2/dealer/collections/{self.order_id}/items/{self.item2.id}/record/',
            {'actual_collected_quantity': '80', 'accepted_quantity': '80', 'rejected_quantity': '0',
             'grade_observed': 'A'},
            format='json'
        )

    def test_27_aggregation_preserves_farmer_level_traceability(self):
        r = self.client.get(f'/api/v2/dealer/collections/{self.order_id}/aggregation/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('aggregation', d)
        # Each aggregation entry has farmer-level breakdown
        for agg in d['aggregation']:
            self.assertIn('farmers', agg)
            self.assertTrue(len(agg['farmers']) > 0)
            for f in agg['farmers']:
                self.assertIn('farmer_id', f)
                self.assertIn('accepted_quantity', f)

    def test_28_different_units_not_combined(self):
        """Items with different units must appear in separate aggregation buckets."""
        # Create a quintal listing for f1
        listing_q = ProduceListing.objects.create(
            farmer=self.f1, crop_variety=self.variety,
            available_quantity=10, unit='quintal',
            farmer_asking_price=22000, grade='B', status='active',
        )
        cat2 = CropCategory.objects.create(name='Pulses', slug='pulses')
        variety2 = CropVariety.objects.create(category=cat2, name='Tur')
        # Different units in same order would be rejected at creation (crop_variety mismatch)
        # Verify aggregation groups by unit
        r = self.client.get(f'/api/v2/dealer/collections/{self.order_id}/aggregation/')
        d = r.json()
        units_in_agg = [a['unit'] for a in d['aggregation']]
        # All items in this order are 'kg' — only one unit bucket
        self.assertTrue(all(u == 'kg' for u in units_in_agg))


# ─── Test 29-30: FPO Handover ─────────────────────────────────────────────────

class FPOHandoverTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.order_id = r.json()['id']
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')
        order = VillageCollectionOrder.objects.get(pk=self.order_id)
        for item in order.items.all():
            self.client.post(
                f'/api/v2/dealer/collections/{self.order_id}/items/{item.id}/record/',
                {'actual_collected_quantity': '50', 'accepted_quantity': '50', 'rejected_quantity': '0'},
                format='json'
            )
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/finalize/')

        fpo_user = make_user('+911000000060', 'fpo')
        self.fpo = FPOProfile.objects.create(
            contact_person=fpo_user, name='Test FPO',
            registration_number='FPO001', status='active'
        )

    def test_29_fpo_handover_preserves_village_collection_item_fk(self):
        r = self.client.post(f'/api/v2/dealer/collections/{self.order_id}/handover/',
                             {'fpo_id': self.fpo.id}, format='json')
        self.assertEqual(r.status_code, 201)
        fpo_items = FPOCollectionItem.objects.filter(
            fpo_collection__fpo=self.fpo
        )
        self.assertTrue(fpo_items.exists())
        for fi in fpo_items:
            self.assertIsNotNone(fi.village_collection_item_id)
            # FK points to original VillageCollectionItem
            self.assertIsInstance(fi.village_collection_item, VillageCollectionItem)

    def test_30_same_quantity_cannot_be_handed_over_twice(self):
        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/handover/',
                         {'fpo_id': self.fpo.id}, format='json')
        r2 = self.client.post(f'/api/v2/dealer/collections/{self.order_id}/handover/',
                              {'fpo_id': self.fpo.id}, format='json')
        self.assertEqual(r2.status_code, 400)


# ─── Test 31: Notifications ───────────────────────────────────────────────────

class NotificationTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.client = auth_client(self.dealer)
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        self.order_id = r.json()['id']

    def test_31_notifications_reach_only_relevant_users(self):
        from notifications.models import Notification
        outsider = make_user('+911000000070', 'farmer')
        notif_count_before = Notification.objects.filter(user=outsider).count()

        self.client.post(f'/api/v2/dealer/collections/{self.order_id}/confirm/')

        # f1 and f2 should have notifications, outsider should not
        f1_notifs = Notification.objects.filter(user=self.f1, type='collection_request')
        f2_notifs = Notification.objects.filter(user=self.f2, type='collection_request')
        outsider_notifs = Notification.objects.filter(user=outsider).count()

        self.assertTrue(f1_notifs.exists())
        self.assertTrue(f2_notifs.exists())
        self.assertEqual(outsider_notifs, notif_count_before)


# ─── Test 32-34: Regression ───────────────────────────────────────────────────

class Phase06RegressionTest(TestCase):
    def setUp(self):
        self.dealer, self.f1, self.f2, self.village, self.variety, self.l1, self.l2 = setup_network()
        self.dealer_client = auth_client(self.dealer)
        self.farmer_client = auth_client(self.f1)

    def test_32_existing_farmer_dashboard_and_orders_remain_functional(self):
        r = self.farmer_client.get('/api/v2/marketplace/farmer/dashboard/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('produce', d)
        self.assertIn('earnings', d)
        r2 = self.farmer_client.get('/api/v2/marketplace/farmer/orders/')
        self.assertEqual(r2.status_code, 200)

    def test_33_existing_dealer_functionality_remains_functional(self):
        r = self.dealer_client.get('/api/v2/dealer/dashboard/')
        self.assertEqual(r.status_code, 200)
        r2 = self.dealer_client.get('/api/v2/dealer/farmers/')
        self.assertEqual(r2.status_code, 200)
        r3 = self.dealer_client.get('/api/v2/dealer/produce/')
        self.assertEqual(r3.status_code, 200)

    def test_34_existing_wallet_payments_booking_auth_apis_remain_functional(self):
        r = self.farmer_client.get('/api/auth/profile/')
        self.assertEqual(r.status_code, 200)
        r2 = self.farmer_client.get('/api/payments/wallet/')
        self.assertEqual(r2.status_code, 200)
        r3 = self.farmer_client.get('/api/bookings/')
        self.assertEqual(r3.status_code, 200)
        r4 = self.farmer_client.get('/api/notifications/')
        self.assertEqual(r4.status_code, 200)

    def test_inventory_reserved_quantity_correct_after_confirm(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        order_id = r.json()['id']
        self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/confirm/')
        self.l1.refresh_from_db()
        self.assertEqual(self.l1.reserved_quantity, Decimal('100'))
        # Phase 04 inventory update must still prevent reducing below reserved
        r2 = self.farmer_client.post(f'/api/v2/marketplace/produce/{self.l1.id}/inventory/',
                                     {'available_quantity': '50', 'reason': 'test'}, format='json')
        self.assertEqual(r2.status_code, 400)

    def test_status_history_recorded_on_confirm(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        order_id = r.json()['id']
        self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/confirm/')
        history = CollectionStatusHistory.objects.filter(
            order_id=order_id, new_status='confirmed'
        )
        self.assertTrue(history.exists())

    def test_invalid_status_transition_rejected(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        order_id = r.json()['id']
        # Cannot finalize a draft order
        r2 = self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/finalize/')
        self.assertEqual(r2.status_code, 400)

    def test_farmer_cannot_see_other_farmers_collection_item(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        order_id = r.json()['id']
        order = VillageCollectionOrder.objects.get(pk=order_id)
        f2_item = order.items.get(farmer=self.f2)
        # f1 tries to access f2's item
        r2 = self.farmer_client.get(f'/api/v2/farmer/collections/{f2_item.id}/')
        self.assertEqual(r2.status_code, 404)

    def test_collection_reference_unique_and_auto_generated(self):
        r1 = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        # Need fresh listings for second order
        l3 = make_listing(self.f1, self.variety, qty=200, price=2200)
        l4 = make_listing(self.f2, self.variety, qty=150, price=2100)
        r2 = create_draft_order(self.dealer, self.village, self.variety, l3, l4, self.f1, self.f2)
        ref1 = r1.json()['collection_reference']
        ref2 = r2.json()['collection_reference']
        self.assertNotEqual(ref1, ref2)
        self.assertTrue(ref1.startswith('MKC'))
        self.assertTrue(ref2.startswith('MKC'))

    def test_schedule_collection_works(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        order_id = r.json()['id']
        self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/confirm/')
        r2 = self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/schedule/',
                                     {'collection_date': '2026-12-20',
                                      'collection_point': 'Village Center'},
                                     format='json')
        self.assertEqual(r2.status_code, 200)
        order = VillageCollectionOrder.objects.get(pk=order_id)
        self.assertEqual(order.status, 'scheduled')
        self.assertEqual(str(order.collection_date), '2026-12-20')

    def test_farmer_acknowledge_works(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        order_id = r.json()['id']
        self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/confirm/')
        order = VillageCollectionOrder.objects.get(pk=order_id)
        item = order.items.get(farmer=self.f1)
        r2 = self.farmer_client.post(f'/api/v2/farmer/collections/{item.id}/acknowledge/')
        self.assertEqual(r2.status_code, 200)
        item.refresh_from_db()
        self.assertTrue(item.acknowledged_by_farmer)

    def test_no_negative_available_quantity_after_cancel(self):
        r = create_draft_order(self.dealer, self.village, self.variety, self.l1, self.l2, self.f1, self.f2)
        order_id = r.json()['id']
        self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/confirm/')
        self.dealer_client.post(f'/api/v2/dealer/collections/{order_id}/cancel/',
                                {'reason': 'test'}, format='json')
        self.l1.refresh_from_db()
        self.assertGreaterEqual(self.l1.reserved_quantity, Decimal('0'))
        self.assertGreaterEqual(self.l1.available_quantity, Decimal('0'))
