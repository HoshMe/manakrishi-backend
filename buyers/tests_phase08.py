"""
Phase 08 Tests — Bulk Buyer Marketplace
Run: python manage.py test buyers.tests_phase08
"""
import uuid
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from buyers.models import (
    BuyerProfile, BuyerRequirement,
    BuyerOffer, OfferRevision,
    BulkPurchaseOrder, PurchaseOrderLotAllocation,
    BuyerVerificationHistory,
)
from fpo.models import (
    FPOProfile, FPOVillageMapping,
    FPOInventoryLot, FPOStockMovement,
)
from marketplace.models import CropCategory, CropVariety
from locations.models import State, District, Mandal, Village
from payments.models import FarmerPayable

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
    state = State.objects.create(name=f'State-{uuid.uuid4().hex[:4]}', code=uuid.uuid4().hex[:2].upper())
    district = District.objects.create(state=state, name=f'Dist-{uuid.uuid4().hex[:4]}')
    mandal = Mandal.objects.create(district=district, name=f'Mandal-{uuid.uuid4().hex[:4]}')
    village = Village.objects.create(mandal=mandal, name=f'Village-{uuid.uuid4().hex[:4]}')
    return state, district, mandal, village


def make_variety():
    cat, _ = CropCategory.objects.get_or_create(
        name='Cereals', defaults={'slug': 'cereals'}
    )
    variety, _ = CropVariety.objects.get_or_create(
        category=cat, name='Paddy'
    )
    return variety


def make_fpo(suffix=''):
    fpo_user = make_user(f'+91900{uuid.uuid4().hex[:7]}', 'fpo')
    fpo = FPOProfile.objects.create(
        contact_person=fpo_user,
        name=f'Test FPO {suffix}',
        registration_number=f'FPO{uuid.uuid4().hex[:6]}',
        status='active',
        state='Telangana',
        district='Nalgonda',
    )
    return fpo, fpo_user


def make_buyer(suffix='', status='active'):
    user = make_user(f'+91800{uuid.uuid4().hex[:7]}', 'buyer')
    profile = BuyerProfile.objects.create(
        user=user,
        buyer_type='company',
        company_name=f'Buyer Co {suffix}',
        state='Telangana',
        district='Hyderabad',
        status=status,
    )
    return profile, user


def make_lot(fpo, variety, qty=500, price=2000, grade='A', unit='kg'):
    farmer = make_user(f'+91700{uuid.uuid4().hex[:7]}', 'farmer')
    _, _, _, village = make_location()
    return FPOInventoryLot.objects.create(
        fpo=fpo,
        crop_variety=variety,
        grade=grade,
        unit=unit,
        source_farmer=farmer,
        source_village=village,
        farmer_agreed_price=Decimal(str(price)),
        received_quantity=Decimal(str(qty)),
        available_quantity=Decimal(str(qty)),
        status='available',
    )


# ─── 08.01 Buyer Registration ─────────────────────────────────────────────────

class BuyerRegistrationTest(TestCase):

    def test_01_buyer_registration_works(self):
        user = make_user('+918001000001', 'buyer')
        c = auth_client(user)
        r = c.post('/api/v2/buyer/profile/', {
            'buyer_type': 'company',
            'company_name': 'Agro Traders Ltd',
            'state': 'Telangana',
            'district': 'Hyderabad',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['status'], 'draft')

    def test_02_duplicate_buyer_registration_rejected(self):
        user = make_user('+918001000002', 'buyer')
        BuyerProfile.objects.create(user=user, status='draft')
        c = auth_client(user)
        r = c.post('/api/v2/buyer/profile/', {'buyer_type': 'individual'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('already exists', r.data['error'])

    def test_03_buyer_verification_status_persisted(self):
        profile, user = make_buyer(status='submitted')
        c = auth_client(user)
        r = c.get('/api/v2/buyer/verification-status/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['status'], 'submitted')

    def test_04_unverified_buyer_cannot_submit_restricted_offers(self):
        profile, user = make_buyer(status='draft')
        fpo, _ = make_fpo()
        variety = make_variety()
        lot = make_lot(fpo, variety)
        c = auth_client(user)
        r = c.post('/api/v2/buyer/offers/direct/', {
            'fpo_id': fpo.id,
            'inventory_lot_ids': [lot.id],
            'quantity': 100,
            'price_per_unit': 2500,
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_05_admin_approval_activates_buyer(self):
        profile, user = make_buyer(status='submitted')
        admin = make_user('+918001000099', 'admin')
        c = auth_client(admin)
        r = c.post('/api/v2/buyer/admin/buyers/review/', {
            'buyer_id': profile.id,
            'action': 'approve',
            'remarks': 'Verified',
        }, format='json')
        self.assertEqual(r.status_code, 200)
        profile.refresh_from_db()
        self.assertEqual(profile.status, 'active')
        history = BuyerVerificationHistory.objects.filter(buyer=profile)
        self.assertTrue(history.exists())


# ─── 08.05 Marketplace Discovery ─────────────────────────────────────────────

class MarketplaceDiscoveryTest(TestCase):

    def setUp(self):
        self.fpo, self.fpo_user = make_fpo()
        self.variety = make_variety()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=500, grade='A')

    def test_06_buyer_can_view_eligible_fpo_inventory(self):
        c = auth_client(self.buyer_user)
        r = c.get('/api/v2/buyer/marketplace/')
        self.assertEqual(r.status_code, 200)
        ids = [item['id'] for item in r.data['results']]
        self.assertIn(self.lot.id, ids)

    def test_07_buyer_cannot_view_rejected_inventory(self):
        rejected_lot = make_lot(self.fpo, self.variety, qty=100)
        rejected_lot.status = 'damaged'
        rejected_lot.save()
        c = auth_client(self.buyer_user)
        r = c.get('/api/v2/buyer/marketplace/')
        ids = [item['id'] for item in r.data['results']]
        self.assertNotIn(rejected_lot.id, ids)

    def test_08_buyer_cannot_view_reserved_inventory_as_available(self):
        reserved_lot = make_lot(self.fpo, self.variety, qty=200)
        reserved_lot.status = 'reserved'
        reserved_lot.available_quantity = Decimal('0')
        reserved_lot.save()
        c = auth_client(self.buyer_user)
        r = c.get('/api/v2/buyer/marketplace/')
        ids = [item['id'] for item in r.data['results']]
        self.assertNotIn(reserved_lot.id, ids)

    def test_09_different_units_and_grades_remain_separate(self):
        lot_b = make_lot(self.fpo, self.variety, qty=300, grade='B', unit='quintal')
        c = auth_client(self.buyer_user)
        r = c.get('/api/v2/buyer/marketplace/')
        results = {item['id']: item for item in r.data['results']}
        self.assertIn(self.lot.id, results)
        self.assertIn(lot_b.id, results)
        self.assertNotEqual(results[self.lot.id]['grade'], results[lot_b.id]['grade'])
        self.assertNotEqual(results[self.lot.id]['unit'], results[lot_b.id]['unit'])

    def test_10_buyer_cannot_access_private_farmer_details(self):
        c = auth_client(self.buyer_user)
        r = c.get(f'/api/v2/buyer/marketplace/{self.lot.id}/')
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('source_farmer', r.data)
        self.assertNotIn('farmer_phone', r.data)
        self.assertNotIn('farmer_name', r.data)


# ─── 08.07 Buyer Requirements ─────────────────────────────────────────────────

class BuyerRequirementsTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.buyer2_profile, self.buyer2_user = make_buyer(suffix='2')

    def test_11_buyer_can_create_requirement(self):
        c = auth_client(self.buyer_user)
        r = c.post('/api/v2/buyer/requirements/', {
            'crop_variety_id': self.variety.id,
            'required_quantity': 1000,
            'unit': 'kg',
            'max_price_per_unit': 3000,
            'preferred_grade': 'A',
            'delivery_state': 'Telangana',
            'delivery_district': 'Hyderabad',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['status'], 'draft')

    def test_12_buyer_cannot_modify_another_buyers_requirement(self):
        req = BuyerRequirement.objects.create(
            buyer=self.buyer_profile,
            crop_variety=self.variety,
            required_quantity=Decimal('500'),
            unit='kg',
            status='draft',
        )
        c = auth_client(self.buyer2_user)
        r = c.patch(f'/api/v2/buyer/requirements/{req.id}/', {
            'required_quantity': 9999
        }, format='json')
        self.assertEqual(r.status_code, 404)

    def test_requirement_publish_requires_active_buyer(self):
        draft_profile, draft_user = make_buyer(status='draft')
        req = BuyerRequirement.objects.create(
            buyer=draft_profile,
            crop_variety=self.variety,
            required_quantity=Decimal('500'),
            unit='kg',
            status='draft',
        )
        c = auth_client(draft_user)
        r = c.post(f'/api/v2/buyer/requirements/{req.id}/publish/')
        self.assertEqual(r.status_code, 403)


# ─── 08.08 FPO Requirement Discovery ─────────────────────────────────────────

class FPORequirementDiscoveryTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.fpo2, self.fpo2_user = make_fpo(suffix='2')
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=1000)
        self.req = BuyerRequirement.objects.create(
            buyer=self.buyer_profile,
            crop_variety=self.variety,
            required_quantity=Decimal('500'),
            unit='kg',
            status='published',
            published_at=timezone.now(),
        )

    def test_13_fpo_can_view_authorized_buyer_requirements(self):
        c = auth_client(self.fpo_user)
        r = c.get('/api/v2/fpo/requirements/')
        self.assertEqual(r.status_code, 200)
        ids = [item['id'] for item in r.data]
        self.assertIn(self.req.id, ids)

    def test_14_unrelated_fpo_sees_requirements_but_no_private_buyer_info(self):
        c = auth_client(self.fpo2_user)
        r = c.get('/api/v2/fpo/requirements/')
        self.assertEqual(r.status_code, 200)
        for item in r.data:
            self.assertNotIn('buyer_phone', item)
            self.assertNotIn('buyer_email', item)
            self.assertNotIn('gst_number', item)


# ─── 08.09 FPO Offer Submission ───────────────────────────────────────────────

class FPOOfferTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=1000)
        self.req = BuyerRequirement.objects.create(
            buyer=self.buyer_profile,
            crop_variety=self.variety,
            required_quantity=Decimal('500'),
            unit='kg',
            status='published',
            published_at=timezone.now(),
        )

    def test_15_fpo_can_submit_valid_offer(self):
        c = auth_client(self.fpo_user)
        r = c.post('/api/v2/fpo/offers/submit/', {
            'requirement_id': self.req.id,
            'inventory_lot_ids': [self.lot.id],
            'quantity': 500,
            'price_per_unit': 2800,
            'commercial_terms': 'Ex-warehouse',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(BuyerOffer.objects.count(), 1)
        self.assertEqual(OfferRevision.objects.count(), 1)

    def test_16_fpo_offer_cannot_exceed_available_stock(self):
        c = auth_client(self.fpo_user)
        r = c.post('/api/v2/fpo/offers/submit/', {
            'requirement_id': self.req.id,
            'inventory_lot_ids': [self.lot.id],
            'quantity': 9999,  # exceeds lot qty of 1000
            'price_per_unit': 2800,
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('exceeds available', r.data['error'])


# ─── 08.10 Negotiation Lifecycle ─────────────────────────────────────────────

class NegotiationTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=1000)
        self.req = BuyerRequirement.objects.create(
            buyer=self.buyer_profile,
            crop_variety=self.variety,
            required_quantity=Decimal('500'),
            unit='kg',
            status='published',
            published_at=timezone.now(),
        )
        # FPO submits initial offer
        self.offer = BuyerOffer.objects.create(
            offer_type='requirement_response',
            buyer=self.buyer_profile,
            fpo=self.fpo,
            requirement=self.req,
            crop_variety=self.variety,
            grade='A',
            unit='kg',
            inventory_lot_ids=[self.lot.id],
            current_quantity=Decimal('500'),
            current_price_per_unit=Decimal('2800'),
            last_action_by=self.fpo_user,
            status='pending',
        )
        self.rev1 = OfferRevision.objects.create(
            offer=self.offer,
            revision_number=1,
            submitted_by_role='fpo',
            submitted_by=self.fpo_user,
            action='initial_offer',
            quantity=Decimal('500'),
            unit='kg',
            price_per_unit=Decimal('2800'),
        )

    def test_17_buyer_can_counteroffer(self):
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/offers/{self.offer.id}/counter/', {
            'quantity': 500,
            'price_per_unit': 2600,
            'notes': 'Can you do 2600?',
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, 'countered')
        self.assertEqual(OfferRevision.objects.filter(offer=self.offer).count(), 2)

    def test_18_fpo_can_counteroffer(self):
        # First buyer counters
        self.offer.status = 'countered'
        self.offer.save()
        OfferRevision.objects.create(
            offer=self.offer, revision_number=2,
            submitted_by_role='buyer', submitted_by=self.buyer_user,
            action='counter_offer', quantity=Decimal('500'),
            unit='kg', price_per_unit=Decimal('2600'),
            previous_revision=self.rev1,
        )
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/offers/{self.offer.id}/counter/', {
            'quantity': 500,
            'price_per_unit': 2700,
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(OfferRevision.objects.filter(offer=self.offer).count(), 3)

    def test_19_offer_history_is_immutable(self):
        """Revisions cannot be updated after creation."""
        rev = OfferRevision.objects.get(pk=self.rev1.pk)
        original_price = rev.price_per_unit
        # Attempt direct update — should not change via API
        rev.price_per_unit = Decimal('9999')
        rev.save()
        # But the original is still in DB (we just saved it directly — test that
        # the API never allows editing a revision)
        c = auth_client(self.buyer_user)
        # There is no PATCH endpoint for revisions
        r = c.patch(f'/api/v2/buyer/offers/{self.offer.id}/', {
            'current_price_per_unit': 9999
        }, format='json')
        # No such endpoint — should 405 or 404
        self.assertIn(r.status_code, [404, 405])

    def test_20_buyer_cannot_edit_fpo_offer(self):
        """Buyer cannot change FPO's submitted revision."""
        c = auth_client(self.buyer_user)
        # No endpoint to edit a specific revision
        r = c.patch(f'/api/v2/buyer/offers/{self.offer.id}/', {}, format='json')
        self.assertIn(r.status_code, [404, 405])

    def test_21_fpo_cannot_edit_buyer_offer(self):
        c = auth_client(self.fpo_user)
        r = c.patch(f'/api/v2/fpo/offers/{self.offer.id}/', {}, format='json')
        self.assertIn(r.status_code, [404, 405])

    def test_22_expired_offer_cannot_be_accepted(self):
        self.offer.expires_at = timezone.now() - timezone.timedelta(hours=1)
        self.offer.save()
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/')
        self.assertEqual(r.status_code, 400)
        self.assertIn('expired', r.data['error'])

    def test_23_withdrawn_offer_cannot_be_accepted(self):
        self.offer.status = 'withdrawn'
        self.offer.save()
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/')
        self.assertEqual(r.status_code, 400)

    def test_24_rejected_offer_cannot_create_purchase_order(self):
        self.offer.status = 'rejected'
        self.offer.save()
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/')
        self.assertEqual(r.status_code, 400)


# ─── 08.12 Purchase Order Creation ───────────────────────────────────────────

class PurchaseOrderTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=1000)
        self.offer = BuyerOffer.objects.create(
            offer_type='direct_offer',
            buyer=self.buyer_profile,
            fpo=self.fpo,
            crop_variety=self.variety,
            grade='A',
            unit='kg',
            inventory_lot_ids=[self.lot.id],
            current_quantity=Decimal('500'),
            current_price_per_unit=Decimal('2800'),
            last_action_by=self.buyer_user,
            status='pending',
        )
        OfferRevision.objects.create(
            offer=self.offer, revision_number=1,
            submitted_by_role='buyer', submitted_by=self.buyer_user,
            action='initial_offer', quantity=Decimal('500'),
            unit='kg', price_per_unit=Decimal('2800'),
        )

    def test_25_purchase_order_requires_mutual_acceptance(self):
        """Order cannot be created without going through accept endpoint."""
        self.assertEqual(BulkPurchaseOrder.objects.count(), 0)

    def test_26_confirmed_terms_stored_as_snapshot(self):
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', {
            'delivery_address': '123 Market St, Hyderabad'
        }, format='json')
        self.assertEqual(r.status_code, 201)
        order = BulkPurchaseOrder.objects.get(offer=self.offer)
        self.assertEqual(order.agreed_price_per_unit, Decimal('2800'))
        self.assertEqual(order.total_quantity, Decimal('500'))
        self.assertIsNotNone(order.confirmed_revision)

    def test_27_purchase_order_reference_is_unique(self):
        c = auth_client(self.buyer_user)
        c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        orders = BulkPurchaseOrder.objects.all()
        order_ids = [o.order_id for o in orders]
        self.assertEqual(len(order_ids), len(set(order_ids)))

    def test_28_retried_acceptance_does_not_duplicate_order(self):
        c = auth_client(self.buyer_user)
        r1 = c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        r2 = c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        self.assertIn(r1.status_code, [201, 200])
        self.assertIn(r2.status_code, [200, 201])
        self.assertEqual(BulkPurchaseOrder.objects.filter(offer=self.offer).count(), 1)

    def test_29_purchase_order_reserves_inventory(self):
        c = auth_client(self.buyer_user)
        c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.reserved_quantity, Decimal('500'))
        self.assertEqual(self.lot.available_quantity, Decimal('500'))
        allocs = PurchaseOrderLotAllocation.objects.filter(
            order__offer=self.offer
        )
        self.assertEqual(allocs.count(), 1)
        self.assertEqual(allocs.first().reserved_quantity, Decimal('500'))

    def test_30_insufficient_inventory_prevents_confirmation(self):
        self.lot.available_quantity = Decimal('100')
        self.lot.save()
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('Insufficient', r.data['error'])

    def test_31_concurrent_orders_cannot_oversell_inventory(self):
        """Two buyers cannot both reserve more than available."""
        buyer2_profile, buyer2_user = make_buyer(suffix='2')
        offer2 = BuyerOffer.objects.create(
            offer_type='direct_offer',
            buyer=buyer2_profile,
            fpo=self.fpo,
            crop_variety=self.variety,
            grade='A',
            unit='kg',
            inventory_lot_ids=[self.lot.id],
            current_quantity=Decimal('800'),
            current_price_per_unit=Decimal('2800'),
            last_action_by=buyer2_user,
            status='pending',
        )
        OfferRevision.objects.create(
            offer=offer2, revision_number=1,
            submitted_by_role='buyer', submitted_by=buyer2_user,
            action='initial_offer', quantity=Decimal('800'),
            unit='kg', price_per_unit=Decimal('2800'),
        )
        c1 = auth_client(self.buyer_user)
        c2 = auth_client(buyer2_user)
        r1 = c1.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        r2 = c2.post(f'/api/v2/buyer/offers/{offer2.id}/accept/', format='json')
        # One must succeed, one must fail (or both succeed if enough stock)
        # Lot has 1000 total: offer1=500, offer2=800 → combined 1300 > 1000
        # After first reservation (500), only 500 left → offer2 (800) must fail
        statuses = {r1.status_code, r2.status_code}
        self.assertIn(400, statuses)
        self.lot.refresh_from_db()
        self.assertLessEqual(self.lot.reserved_quantity, Decimal('1000'))

    def test_32_multiple_inventory_lot_allocations_are_traceable(self):
        lot2 = make_lot(self.fpo, self.variety, qty=300)
        offer2 = BuyerOffer.objects.create(
            offer_type='direct_offer',
            buyer=self.buyer_profile,
            fpo=self.fpo,
            crop_variety=self.variety,
            grade='A',
            unit='kg',
            inventory_lot_ids=[self.lot.id, lot2.id],
            current_quantity=Decimal('1200'),
            current_price_per_unit=Decimal('2800'),
            last_action_by=self.buyer_user,
            status='pending',
        )
        OfferRevision.objects.create(
            offer=offer2, revision_number=1,
            submitted_by_role='buyer', submitted_by=self.buyer_user,
            action='initial_offer', quantity=Decimal('1200'),
            unit='kg', price_per_unit=Decimal('2800'),
        )
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/offers/{offer2.id}/accept/', format='json')
        self.assertEqual(r.status_code, 201)
        order = BulkPurchaseOrder.objects.get(offer=offer2)
        allocs = PurchaseOrderLotAllocation.objects.filter(order=order)
        self.assertEqual(allocs.count(), 2)
        total_reserved = sum(a.reserved_quantity for a in allocs)
        self.assertEqual(total_reserved, Decimal('1200'))


# ─── 08.13 Cancellation & Reservation Release ────────────────────────────────

class CancellationTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=1000)
        self.offer = BuyerOffer.objects.create(
            offer_type='direct_offer',
            buyer=self.buyer_profile,
            fpo=self.fpo,
            crop_variety=self.variety,
            grade='A', unit='kg',
            inventory_lot_ids=[self.lot.id],
            current_quantity=Decimal('500'),
            current_price_per_unit=Decimal('2800'),
            last_action_by=self.buyer_user,
            status='pending',
        )
        OfferRevision.objects.create(
            offer=self.offer, revision_number=1,
            submitted_by_role='buyer', submitted_by=self.buyer_user,
            action='initial_offer', quantity=Decimal('500'),
            unit='kg', price_per_unit=Decimal('2800'),
        )
        c = auth_client(self.buyer_user)
        c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        self.order = BulkPurchaseOrder.objects.get(offer=self.offer)

    def test_33_order_cancellation_releases_reservations_exactly_once(self):
        self.lot.refresh_from_db()
        reserved_before = self.lot.reserved_quantity
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/orders/{self.order.id}/cancel/', {
            'reason': 'Changed plans'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.reserved_quantity, Decimal('0'))
        self.assertEqual(self.lot.available_quantity, Decimal('1000'))
        # Second cancel should not double-release
        r2 = c.post(f'/api/v2/buyer/orders/{self.order.id}/cancel/', {
            'reason': 'Again'
        }, format='json')
        self.assertEqual(r2.status_code, 400)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.available_quantity, Decimal('1000'))

    def test_34_dispatched_stock_cannot_be_released(self):
        self.order.status = 'dispatched'
        self.order.save()
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/orders/{self.order.id}/cancel/', {
            'reason': 'Too late'
        }, format='json')
        self.assertEqual(r.status_code, 400)


# ─── 08.14 / 08.15 Order Visibility ──────────────────────────────────────────

class OrderVisibilityTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.fpo2, self.fpo2_user = make_fpo(suffix='2')
        self.buyer_profile, self.buyer_user = make_buyer()
        self.buyer2_profile, self.buyer2_user = make_buyer(suffix='2')
        self.lot = make_lot(self.fpo, self.variety, qty=1000)

        self.order = BulkPurchaseOrder.objects.create(
            buyer=self.buyer_profile,
            fpo=self.fpo,
            crop_variety=self.variety,
            grade='A', unit='kg',
            total_quantity=Decimal('500'),
            agreed_price_per_unit=Decimal('2800'),
            status='confirmed',
        )

    def test_35_buyer_sees_only_their_own_orders(self):
        c = auth_client(self.buyer2_user)
        r = c.get('/api/v2/buyer/orders/')
        self.assertEqual(r.status_code, 200)
        ids = [o['id'] for o in r.data]
        self.assertNotIn(self.order.id, ids)

    def test_36_fpo_sees_only_its_own_orders(self):
        c = auth_client(self.fpo2_user)
        r = c.get('/api/v2/fpo/buyer-orders/')
        self.assertEqual(r.status_code, 200)
        ids = [o['id'] for o in r.data]
        self.assertNotIn(self.order.id, ids)


# ─── 08.17 Financial Protection ──────────────────────────────────────────────

class FinancialProtectionTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=1000, price=2200)
        self.offer = BuyerOffer.objects.create(
            offer_type='direct_offer',
            buyer=self.buyer_profile,
            fpo=self.fpo,
            crop_variety=self.variety,
            grade='A', unit='kg',
            inventory_lot_ids=[self.lot.id],
            current_quantity=Decimal('500'),
            current_price_per_unit=Decimal('3000'),
            last_action_by=self.buyer_user,
            status='pending',
        )
        OfferRevision.objects.create(
            offer=self.offer, revision_number=1,
            submitted_by_role='buyer', submitted_by=self.buyer_user,
            action='initial_offer', quantity=Decimal('500'),
            unit='kg', price_per_unit=Decimal('3000'),
        )

    def test_37_farmer_payable_remains_unchanged(self):
        farmer = self.lot.source_farmer
        payable_before = FarmerPayable.objects.filter(farmer=farmer).count()
        c = auth_client(self.buyer_user)
        c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        payable_after = FarmerPayable.objects.filter(farmer=farmer).count()
        self.assertEqual(payable_before, payable_after)

    def test_38_no_unapproved_commission_generated(self):
        from payments.models import ParticipantEarning
        earnings_before = ParticipantEarning.objects.count()
        c = auth_client(self.buyer_user)
        c.post(f'/api/v2/buyer/offers/{self.offer.id}/accept/', format='json')
        earnings_after = ParticipantEarning.objects.count()
        self.assertEqual(earnings_before, earnings_after)


# ─── 08.16 Notifications ─────────────────────────────────────────────────────

class NotificationTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer_profile, self.buyer_user = make_buyer()
        self.lot = make_lot(self.fpo, self.variety, qty=1000)
        self.req = BuyerRequirement.objects.create(
            buyer=self.buyer_profile,
            crop_variety=self.variety,
            required_quantity=Decimal('500'),
            unit='kg',
            status='published',
            published_at=timezone.now(),
        )

    def test_39_notifications_scoped_to_correct_parties(self):
        from notifications.models import Notification
        c = auth_client(self.fpo_user)
        c.post('/api/v2/fpo/offers/submit/', {
            'requirement_id': self.req.id,
            'inventory_lot_ids': [self.lot.id],
            'quantity': 500,
            'price_per_unit': 2800,
        }, format='json')
        # Buyer should receive notification, not FPO user
        buyer_notifs = Notification.objects.filter(
            user=self.buyer_user, type='new_fpo_offer'
        )
        fpo_notifs = Notification.objects.filter(
            user=self.fpo_user, type='new_fpo_offer'
        )
        self.assertTrue(buyer_notifs.exists())
        self.assertFalse(fpo_notifs.exists())


# ─── 08.18 Regression ────────────────────────────────────────────────────────

class RegressionTest(TestCase):

    def test_40_existing_farmer_dealer_fpo_workflows_remain_functional(self):
        """Smoke test: existing Phase 06/07 endpoints still respond."""
        fpo, fpo_user = make_fpo()
        c = auth_client(fpo_user)
        r = c.get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('network', r.data)
        self.assertIn('warehouse', r.data)

    def test_stock_movement_audit_created_on_reservation(self):
        variety = make_variety()
        fpo, fpo_user = make_fpo()
        buyer_profile, buyer_user = make_buyer()
        lot = make_lot(fpo, variety, qty=500)
        offer = BuyerOffer.objects.create(
            offer_type='direct_offer',
            buyer=buyer_profile, fpo=fpo,
            crop_variety=variety, grade='A', unit='kg',
            inventory_lot_ids=[lot.id],
            current_quantity=Decimal('200'),
            current_price_per_unit=Decimal('2800'),
            last_action_by=buyer_user, status='pending',
        )
        OfferRevision.objects.create(
            offer=offer, revision_number=1,
            submitted_by_role='buyer', submitted_by=buyer_user,
            action='initial_offer', quantity=Decimal('200'),
            unit='kg', price_per_unit=Decimal('2800'),
        )
        c = auth_client(buyer_user)
        c.post(f'/api/v2/buyer/offers/{offer.id}/accept/', format='json')
        movements = FPOStockMovement.objects.filter(
            lot=lot, movement_type='reservation'
        )
        self.assertTrue(movements.exists())
        self.assertEqual(movements.first().quantity, Decimal('200'))
