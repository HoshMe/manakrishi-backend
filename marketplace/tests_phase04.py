"""
Phase 04 Tests — Farmer Dashboard & Agricultural Produce Management
Run: python manage.py test marketplace.tests_phase04
"""
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken
from decimal import Decimal

from accounts.models import User
from marketplace.models import (
    ProduceListing, ProduceImage, ProducePriceHistory, ProduceStockHistory,
    CropCategory, CropVariety, InputCategory, AgriculturalProduct,
)
from payments.models import FarmerPayable
from buyers.models import DealerFarmerMapping, VillageCollectionItem, VillageCollectionOrder
from locations.models import State, District, Mandal, Village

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


def make_listing(farmer, variety, qty=100, price=2000, status='active'):
    return ProduceListing.objects.create(
        farmer=farmer, crop_variety=variety,
        available_quantity=qty, unit='kg',
        farmer_asking_price=price, grade='A', status=status,
    )


class FarmerDashboardTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+911111111111')
        self.client = auth_client(self.farmer)
        cat = CropCategory.objects.create(name='Cereals', slug='cereals')
        self.variety = CropVariety.objects.create(category=cat, name='Paddy')

    def test_dashboard_loads_real_data(self):
        make_listing(self.farmer, self.variety, qty=500, price=2200)
        r = self.client.get('/api/v2/marketplace/farmer/dashboard/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('produce', d)
        self.assertIn('earnings', d)
        self.assertIn('collections', d)
        self.assertEqual(d['produce']['active_listings'], 1)
        self.assertEqual(d['produce']['total_available_stock'], 500.0)

    def test_dashboard_requires_auth(self):
        r = anon_client().get('/api/v2/marketplace/farmer/dashboard/')
        self.assertEqual(r.status_code, 401)

    def test_dashboard_shows_assigned_dealer(self):
        dealer = make_user('+912222222222', 'dealer')
        state = State.objects.create(name='Telangana', code='TS')
        district = District.objects.create(state=state, name='Nalgonda')
        mandal = Mandal.objects.create(district=district, name='Miryalaguda')
        village = Village.objects.create(mandal=mandal, name='Kodad')
        DealerFarmerMapping.objects.create(dealer=dealer, farmer=self.farmer, village=village)
        r = self.client.get('/api/v2/marketplace/farmer/dashboard/')
        d = r.json()
        self.assertIsNotNone(d['dealer'])
        self.assertEqual(d['dealer']['phone'], dealer.phone)


class ProduceListingTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+913333333333')
        self.farmer2 = make_user('+914444444444')
        self.client = auth_client(self.farmer)
        self.client2 = auth_client(self.farmer2)
        cat = CropCategory.objects.create(name='Pulses', slug='pulses')
        self.variety = CropVariety.objects.create(category=cat, name='Tur Dal')

    def test_farmer_can_create_listing(self):
        r = self.client.post('/api/v2/marketplace/produce/', {
            'crop_variety': self.variety.id,
            'available_quantity': '200',
            'unit': 'kg',
            'farmer_asking_price': '8500',
            'grade': 'A',
            'status': 'active',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        d = r.json()
        self.assertEqual(d['farmer'], self.farmer.id)
        self.assertEqual(float(d['available_quantity']), 200.0)

    def test_farmer_can_edit_own_listing(self):
        listing = make_listing(self.farmer, self.variety)
        r = self.client.patch(f'/api/v2/marketplace/produce/{listing.id}/', {'description': 'Fresh harvest'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['description'], 'Fresh harvest')

    def test_farmer_cannot_edit_another_farmers_listing(self):
        listing = make_listing(self.farmer, self.variety)
        r = self.client2.patch(f'/api/v2/marketplace/produce/{listing.id}/', {'description': 'Hack'}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_my_produce_returns_only_own_listings(self):
        make_listing(self.farmer, self.variety)
        make_listing(self.farmer2, self.variety)
        r = self.client.get('/api/v2/marketplace/produce/mine/')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        ids = [l['farmer'] for l in data]
        self.assertTrue(all(i == self.farmer.id for i in ids))


class InventoryManagementTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+915555555555')
        self.farmer2 = make_user('+916666666666')
        self.client = auth_client(self.farmer)
        cat = CropCategory.objects.create(name='Oilseeds', slug='oilseeds')
        variety = CropVariety.objects.create(category=cat, name='Groundnut')
        self.listing = make_listing(self.farmer, variety, qty=1000)

    def test_farmer_can_update_inventory(self):
        r = self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/inventory/', {
            'available_quantity': 800, 'reason': 'Sold 200kg locally'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.listing.refresh_from_db()
        self.assertEqual(float(self.listing.available_quantity), 800.0)

    def test_stock_history_recorded(self):
        self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/inventory/', {
            'available_quantity': 700, 'reason': 'Test'
        }, format='json')
        history = ProduceStockHistory.objects.filter(listing=self.listing)
        self.assertEqual(history.count(), 1)
        self.assertEqual(float(history.first().old_quantity), 1000.0)
        self.assertEqual(float(history.first().new_quantity), 700.0)

    def test_cannot_oversell_below_reserved(self):
        self.listing.reserved_quantity = Decimal('300')
        self.listing.save()
        r = self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/inventory/', {
            'available_quantity': 200, 'reason': 'Test'
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('reserved', r.json()['error'].lower())

    def test_cannot_set_negative_quantity(self):
        r = self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/inventory/', {
            'available_quantity': -10
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_other_farmer_cannot_update_inventory(self):
        r = auth_client(self.farmer2).post(f'/api/v2/marketplace/produce/{self.listing.id}/inventory/', {
            'available_quantity': 500
        }, format='json')
        self.assertEqual(r.status_code, 404)

    def test_concurrent_inventory_update_consistent(self):
        """Two updates in sequence — final state must be consistent."""
        self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/inventory/', {'available_quantity': 900}, format='json')
        self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/inventory/', {'available_quantity': 850}, format='json')
        self.listing.refresh_from_db()
        self.assertEqual(float(self.listing.available_quantity), 850.0)
        self.assertEqual(ProduceStockHistory.objects.filter(listing=self.listing).count(), 2)


class PriceManagementTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+917777777777')
        self.client = auth_client(self.farmer)
        cat = CropCategory.objects.create(name='Vegetables', slug='vegetables')
        variety = CropVariety.objects.create(category=cat, name='Tomato')
        self.listing = make_listing(self.farmer, variety, price=1500)

    def test_farmer_can_update_price(self):
        r = self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/price/', {
            'farmer_asking_price': 1800
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.listing.refresh_from_db()
        self.assertEqual(float(self.listing.farmer_asking_price), 1800.0)

    def test_price_history_recorded(self):
        self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/price/', {'farmer_asking_price': 2000}, format='json')
        history = ProducePriceHistory.objects.filter(listing=self.listing)
        self.assertEqual(history.count(), 1)
        self.assertEqual(float(history.first().old_price), 1500.0)
        self.assertEqual(float(history.first().new_price), 2000.0)

    def test_confirmed_order_price_unchanged_after_listing_price_update(self):
        """
        VillageCollectionItem.farmer_agreed_price must not change
        when the listing price is updated.
        """
        state = State.objects.create(name='AP', code='AP')
        district = District.objects.create(state=state, name='Guntur')
        mandal = Mandal.objects.create(district=district, name='Tenali')
        village = Village.objects.create(mandal=mandal, name='Repalle')
        dealer = make_user('+910000000099', 'dealer')
        cat2 = CropCategory.objects.create(name='Fruits', slug='fruits')
        variety2 = CropVariety.objects.create(category=cat2, name='Mango')
        listing2 = make_listing(self.farmer, variety2, price=5000)
        order = VillageCollectionOrder.objects.create(
            dealer=dealer, village=village,
            crop_variety=variety2, collection_date='2026-12-01'
        )
        item = VillageCollectionItem.objects.create(
            collection_order=order, farmer=self.farmer,
            produce_listing=listing2, listed_quantity=100,
            farmer_agreed_price=5000, status='confirmed'
        )
        # Update listing price
        self.client.post(f'/api/v2/marketplace/produce/{listing2.id}/price/', {'farmer_asking_price': 6000}, format='json')
        # Confirmed collection item price must be unchanged
        item.refresh_from_db()
        self.assertEqual(float(item.farmer_agreed_price), 5000.0)

    def test_price_history_endpoint(self):
        self.client.post(f'/api/v2/marketplace/produce/{self.listing.id}/price/', {'farmer_asking_price': 1700}, format='json')
        r = self.client.get(f'/api/v2/marketplace/produce/{self.listing.id}/price-history/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 1)


class LocationHierarchyTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+918888888888')
        self.client = auth_client(self.farmer)
        self.state = State.objects.create(name='Karnataka', code='KA')
        self.district = District.objects.create(state=self.state, name='Bangalore')
        self.mandal = Mandal.objects.create(district=self.district, name='Yelahanka')
        self.village = Village.objects.create(mandal=self.mandal, name='Kogilu')

    def test_location_hierarchy_cascade(self):
        r = self.client.get('/api/v2/locations/states/')
        self.assertEqual(r.status_code, 200)
        state_ids = [s['id'] for s in r.json()]
        self.assertIn(self.state.id, state_ids)

        r = self.client.get(f'/api/v2/locations/districts/?state_id={self.state.id}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 1)
        self.assertEqual(r.json()[0]['name'], 'Bangalore')

        r = self.client.get(f'/api/v2/locations/mandals/?district_id={self.district.id}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()[0]['name'], 'Yelahanka')

        r = self.client.get(f'/api/v2/locations/villages/?mandal_id={self.mandal.id}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()[0]['name'], 'Kogilu')

    def test_listing_saves_location_fk(self):
        cat = CropCategory.objects.create(name='Spices', slug='spices')
        variety = CropVariety.objects.create(category=cat, name='Chilli')
        r = self.client.post('/api/v2/marketplace/produce/', {
            'crop_variety': variety.id, 'available_quantity': '50',
            'unit': 'kg', 'farmer_asking_price': '12000', 'grade': 'A',
            'village': self.village.id, 'state': 'Karnataka', 'district': 'Bangalore',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        listing = ProduceListing.objects.get(id=r.json()['id'])
        self.assertEqual(listing.village_id, self.village.id)


class InputMarketplaceTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+919999999999')
        self.client = auth_client(self.farmer)
        self.cat = InputCategory.objects.create(name='Seeds', slug='seeds', is_active=True)
        seller = make_user('+910000000001', 'farmer')
        AgriculturalProduct.objects.create(
            seller=seller, category=self.cat, name='Paddy Seeds BPT 5204',
            unit='kg', price_per_unit=120, stock_quantity=500, status='active'
        )

    def test_input_categories_accessible(self):
        r = self.client.get('/api/v2/marketplace/input-categories/')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(any(c['name'] == 'Seeds' for c in r.json()))

    def test_input_products_accessible(self):
        r = self.client.get('/api/v2/marketplace/products/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 1)

    def test_input_products_filter_by_category(self):
        r = self.client.get(f'/api/v2/marketplace/products/?category=seeds')
        self.assertEqual(r.status_code, 200)


class FarmerOrdersTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+911234567890')
        self.farmer2 = make_user('+919876543210')
        self.client = auth_client(self.farmer)
        cat = CropCategory.objects.create(name='Cotton', slug='cotton')
        variety = CropVariety.objects.create(category=cat, name='Bt Cotton')
        state = State.objects.create(name='Maharashtra', code='MH')
        district = District.objects.create(state=state, name='Nagpur')
        mandal = Mandal.objects.create(district=district, name='Kamptee')
        village = Village.objects.create(mandal=mandal, name='Bhandara')
        dealer = make_user('+910000000002', 'dealer')
        listing = make_listing(self.farmer, variety)
        order = VillageCollectionOrder.objects.create(
            dealer=dealer, village=village, crop_variety=variety, collection_date='2026-12-15'
        )
        VillageCollectionItem.objects.create(
            collection_order=order, farmer=self.farmer,
            produce_listing=listing, listed_quantity=200,
            farmer_agreed_price=6500, status='confirmed'
        )
        # Another farmer's item
        listing2 = make_listing(self.farmer2, variety)
        VillageCollectionItem.objects.create(
            collection_order=order, farmer=self.farmer2,
            produce_listing=listing2, listed_quantity=100,
            farmer_agreed_price=6500, status='confirmed'
        )

    def test_farmer_sees_only_own_orders(self):
        r = self.client.get('/api/v2/marketplace/farmer/orders/?type=collection_orders')
        self.assertEqual(r.status_code, 200)
        items = r.json()['collection_orders']
        # All items must belong to self.farmer
        self.assertTrue(len(items) >= 1)
        # farmer2's item must not appear
        farmer2_items = [i for i in items if i.get('farmer_id') == self.farmer2.id]
        self.assertEqual(len(farmer2_items), 0)


class FarmerEarningsTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+910987654321')
        self.client = auth_client(self.farmer)

    def test_earnings_uses_agreed_price_not_commission_deducted(self):
        """FarmerPayable.total_payable = quantity × agreed_price. No commission deducted."""
        FarmerPayable.objects.create(
            farmer=self.farmer, quantity=100,
            agreed_price_per_unit=2200, total_payable=220000,
            status='pending'
        )
        r = self.client.get('/api/v2/marketplace/farmer/earnings/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d['summary']['total_payable'], 220000.0)
        self.assertEqual(d['summary']['paid'], 0.0)
        self.assertEqual(d['summary']['pending_payment'], 220000.0)

    def test_earnings_only_own_farmer(self):
        other = make_user('+910000000003')
        FarmerPayable.objects.create(farmer=other, quantity=50, agreed_price_per_unit=1000, total_payable=50000)
        r = self.client.get('/api/v2/marketplace/farmer/earnings/')
        d = r.json()
        self.assertEqual(d['summary']['total_payable'], 0.0)


class DealerInfoTest(TestCase):
    def setUp(self):
        self.farmer = make_user('+910000000010')
        self.client = auth_client(self.farmer)

    def test_no_dealer_returns_null(self):
        r = self.client.get('/api/v2/marketplace/farmer/dealer/')
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()['dealer'])

    def test_assigned_dealer_returned(self):
        dealer = make_user('+910000000011', 'dealer')
        state = State.objects.create(name='Odisha', code='OD')
        district = District.objects.create(state=state, name='Bhubaneswar')
        mandal = Mandal.objects.create(district=district, name='Khordha')
        village = Village.objects.create(mandal=mandal, name='Jatni')
        DealerFarmerMapping.objects.create(dealer=dealer, farmer=self.farmer, village=village)
        r = self.client.get('/api/v2/marketplace/farmer/dealer/')
        self.assertEqual(r.status_code, 200)
        d = r.json()['dealer']
        self.assertEqual(d['phone'], dealer.phone)
        self.assertEqual(d['village'], 'Jatni')


class ExistingRegressionTest(TestCase):
    """Verify existing booking and auth APIs still work."""
    def setUp(self):
        self.farmer = make_user('+910000000020')
        self.client = auth_client(self.farmer)

    def test_existing_auth_profile(self):
        r = self.client.get('/api/auth/profile/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['role'], 'farmer')

    def test_existing_bookings_api(self):
        r = self.client.get('/api/bookings/')
        self.assertEqual(r.status_code, 200)

    def test_existing_wallet_api(self):
        r = self.client.get('/api/payments/wallet/')
        self.assertEqual(r.status_code, 200)

    def test_existing_notifications_api(self):
        r = self.client.get('/api/notifications/')
        self.assertEqual(r.status_code, 200)

    def test_crop_categories_public(self):
        r = anon_client().get('/api/v2/marketplace/crop-categories/')
        self.assertEqual(r.status_code, 200)
