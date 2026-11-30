"""
Phase 09 Tests — Bulk Order Fulfillment, Dispatch & Delivery
Run: python manage.py test buyers.tests_phase09
"""
import uuid
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from buyers.models import (
    BuyerProfile, BulkPurchaseOrder, PurchaseOrderLotAllocation,
    DispatchRecord, OrderDispatchAllocation, DeliveryRecord,
)
from fpo.models import FPOProfile, FPOInventoryLot, FPOStockMovement
from marketplace.models import CropCategory, CropVariety
from locations.models import State, District, Mandal, Village
from payments.models import FarmerPayable, ParticipantEarning

API_KEY = 'mk-dev-key-2024'


def auth_client(user):
    c = APIClient()
    token = str(RefreshToken.for_user(user).access_token)
    c.credentials(HTTP_X_API_KEY=API_KEY, HTTP_AUTHORIZATION=f'Bearer {token}')
    return c


def make_user(phone, role='farmer'):
    return User.objects.create_user(username=phone, phone=phone, role=role)


def make_variety():
    cat, _ = CropCategory.objects.get_or_create(name='Cereals', defaults={'slug': 'cereals'})
    variety, _ = CropVariety.objects.get_or_create(category=cat, name='Paddy')
    return variety


def make_fpo(suffix=''):
    fpo_user = make_user(f'+91900{uuid.uuid4().hex[:7]}', 'fpo')
    fpo = FPOProfile.objects.create(
        contact_person=fpo_user,
        name=f'Test FPO {suffix}',
        registration_number=f'FPO{uuid.uuid4().hex[:6]}',
        status='active',
    )
    return fpo, fpo_user


def make_buyer(suffix=''):
    user = make_user(f'+91800{uuid.uuid4().hex[:7]}', 'buyer')
    profile = BuyerProfile.objects.create(
        user=user, buyer_type='company',
        company_name=f'Buyer {suffix}', status='active',
    )
    return profile, user


def make_lot(fpo, variety, qty=1000, price=2000):
    farmer = make_user(f'+91700{uuid.uuid4().hex[:7]}', 'farmer')
    state = State.objects.create(name=f'S{uuid.uuid4().hex[:4]}', code=uuid.uuid4().hex[:2].upper())
    district = District.objects.create(state=state, name=f'D{uuid.uuid4().hex[:4]}')
    mandal = Mandal.objects.create(district=district, name=f'M{uuid.uuid4().hex[:4]}')
    village = Village.objects.create(mandal=mandal, name=f'V{uuid.uuid4().hex[:4]}')
    return FPOInventoryLot.objects.create(
        fpo=fpo, crop_variety=variety, grade='A', unit='kg',
        source_farmer=farmer, source_village=village,
        farmer_agreed_price=Decimal(str(price)),
        received_quantity=Decimal(str(qty)),
        available_quantity=Decimal('0'),
        reserved_quantity=Decimal(str(qty)),
        status='reserved',
    )


def make_confirmed_order(buyer_profile, fpo, variety, qty=500, price=2800):
    """Create a confirmed order with lot allocation already in place."""
    lot = make_lot(fpo, variety, qty=qty)
    order = BulkPurchaseOrder.objects.create(
        buyer=buyer_profile, fpo=fpo,
        crop_variety=variety, grade='A', unit='kg',
        total_quantity=Decimal(str(qty)),
        agreed_price_per_unit=Decimal(str(price)),
        status='reserved',
    )
    PurchaseOrderLotAllocation.objects.create(
        order=order, lot=lot,
        reserved_quantity=Decimal(str(qty)),
    )
    return order, lot


# ─── Purchase Order Access ────────────────────────────────────────────────────

class OrderAccessTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.fpo2, self.fpo2_user = make_fpo('2')
        self.buyer, self.buyer_user = make_buyer()
        self.buyer2, self.buyer2_user = make_buyer('2')
        self.order, self.lot = make_confirmed_order(self.buyer, self.fpo, self.variety)

    def test_01_only_confirmed_orders_can_be_fulfilled(self):
        self.order.status = 'pending'
        self.order.save()
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '100',
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_02_fpo_cannot_access_another_fpos_orders(self):
        c = auth_client(self.fpo2_user)
        r = c.get(f'/api/v2/fpo/orders/{self.order.id}/')
        self.assertEqual(r.status_code, 404)

    def test_03_buyer_cannot_access_another_buyers_orders(self):
        c = auth_client(self.buyer2_user)
        r = c.get(f'/api/v2/buyer/orders/{self.order.id}/fulfillment/')
        self.assertEqual(r.status_code, 404)

    def test_04_existing_order_terms_remain_unchanged(self):
        original_qty = self.order.total_quantity
        original_price = self.order.agreed_price_per_unit
        c = auth_client(self.fpo_user)
        c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '200',
        }, format='json')
        self.order.refresh_from_db()
        self.assertEqual(self.order.total_quantity, original_qty)
        self.assertEqual(self.order.agreed_price_per_unit, original_price)


# ─── Fulfillment ──────────────────────────────────────────────────────────────

class FulfillmentTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer, self.buyer_user = make_buyer()
        self.order, self.lot = make_confirmed_order(
            self.buyer, self.fpo, self.variety, qty=500
        )

    def test_05_fulfillment_cannot_exceed_confirmed_quantity(self):
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '9999',
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('exceeds', r.data['error'])

    def test_06_fulfillment_uses_correct_fpo_inventory(self):
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '200',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.dispatched_quantity, Decimal('200'))

    def test_07_reserved_inventory_reconciled_correctly(self):
        c = auth_client(self.fpo_user)
        c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '300',
        }, format='json')
        self.lot.refresh_from_db()
        alloc = PurchaseOrderLotAllocation.objects.get(order=self.order, lot=self.lot)
        self.assertEqual(alloc.dispatched_quantity, Decimal('300'))
        self.assertEqual(self.lot.dispatched_quantity, Decimal('300'))
        # reserved should decrease
        self.assertEqual(self.lot.reserved_quantity, Decimal('200'))

    def test_08_duplicate_dispatch_does_not_deduct_inventory_twice(self):
        c = auth_client(self.fpo_user)
        r1 = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '500',
        }, format='json')
        self.assertEqual(r1.status_code, 201)
        # Second dispatch should fail — no remaining quantity
        r2 = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '1',
        }, format='json')
        self.assertEqual(r2.status_code, 400)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.dispatched_quantity, Decimal('500'))

    def test_09_partial_fulfillment_works_correctly(self):
        c = auth_client(self.fpo_user)
        r1 = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '200',
        }, format='json')
        self.assertEqual(r1.status_code, 201)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'partially_dispatched')

        r2 = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '300',
        }, format='json')
        self.assertEqual(r2.status_code, 201)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'dispatched')


# ─── Dispatch ─────────────────────────────────────────────────────────────────

class DispatchTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer, self.buyer_user = make_buyer()
        self.order, self.lot = make_confirmed_order(
            self.buyer, self.fpo, self.variety, qty=600
        )

    def _dispatch(self, qty):
        c = auth_client(self.fpo_user)
        return c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': str(qty),
        }, format='json')

    def test_10_dispatch_cannot_exceed_remaining_fulfillable_quantity(self):
        self._dispatch(400)
        r = self._dispatch(300)  # 400+300=700 > 600
        self.assertEqual(r.status_code, 400)

    def test_11_inventory_updated_correctly_after_dispatch(self):
        self._dispatch(600)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.dispatched_quantity, Decimal('600'))
        self.assertEqual(self.lot.reserved_quantity, Decimal('0'))
        movements = FPOStockMovement.objects.filter(lot=self.lot, movement_type='dispatch')
        self.assertTrue(movements.exists())

    def test_12_duplicate_dispatch_does_not_deduct_inventory_twice(self):
        self._dispatch(600)
        r = self._dispatch(1)
        self.assertEqual(r.status_code, 400)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.dispatched_quantity, Decimal('600'))

    def test_13_multiple_dispatches_work_correctly(self):
        r1 = self._dispatch(200)
        r2 = self._dispatch(200)
        r3 = self._dispatch(200)
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r3.status_code, 201)
        self.assertEqual(DispatchRecord.objects.filter(bulk_order=self.order).count(), 3)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.dispatched_quantity, Decimal('600'))

    def test_14_dispatched_quantities_cannot_become_available_again(self):
        self._dispatch(600)
        self.lot.refresh_from_db()
        # available_quantity should not increase after dispatch
        self.assertEqual(self.lot.available_quantity, Decimal('0'))
        # status should be dispatched
        self.assertEqual(self.lot.status, 'dispatched')


# ─── Delivery ─────────────────────────────────────────────────────────────────

class DeliveryTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer, self.buyer_user = make_buyer()
        self.order, self.lot = make_confirmed_order(
            self.buyer, self.fpo, self.variety, qty=500
        )
        # Create a dispatch
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '500',
        }, format='json')
        self.dispatch_id = r.data['dispatch_id']

    def test_15_delivery_status_can_be_updated_by_authorized_fpo(self):
        c = auth_client(self.fpo_user)
        r = c.patch(f'/api/v2/fpo/dispatches/{self.dispatch_id}/status/', {
            'status': 'in_transit',
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['status'], 'in_transit')

    def test_16_buyers_can_only_view_their_own_delivery_info(self):
        buyer2, buyer2_user = make_buyer('2')
        c = auth_client(buyer2_user)
        r = c.get(f'/api/v2/buyer/orders/{self.order.id}/fulfillment/')
        self.assertEqual(r.status_code, 404)

    def test_17_delivery_confirmation_cannot_exceed_dispatched_quantity(self):
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/dispatches/{self.dispatch_id}/delivery/', {
            'received_quantity': '9999',
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('exceeds dispatched', r.data['error'])

    def test_18_partial_delivery_works_correctly(self):
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/dispatches/{self.dispatch_id}/delivery/', {
            'received_quantity': '300',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'partially_delivered')

    def test_19_multiple_dispatches_reconciled_correctly(self):
        """Two dispatches, each partially delivered — order not complete until all delivered."""
        order2, lot2 = make_confirmed_order(self.buyer, self.fpo, self.variety, qty=400)
        c = auth_client(self.fpo_user)
        r1 = c.post(f'/api/v2/fpo/orders/{order2.id}/dispatch/', {
            'dispatched_quantity': '200',
        }, format='json')
        r2 = c.post(f'/api/v2/fpo/orders/{order2.id}/dispatch/', {
            'dispatched_quantity': '200',
        }, format='json')
        d1_id = r1.data['dispatch_id']
        d2_id = r2.data['dispatch_id']
        # Deliver first dispatch only
        c.post(f'/api/v2/fpo/dispatches/{d1_id}/delivery/', {
            'received_quantity': '200',
        }, format='json')
        order2.refresh_from_db()
        self.assertEqual(order2.status, 'partially_delivered')
        # Deliver second dispatch
        c.post(f'/api/v2/fpo/dispatches/{d2_id}/delivery/', {
            'received_quantity': '200',
        }, format='json')
        order2.refresh_from_db()
        self.assertEqual(order2.status, 'delivered')

    def test_20_one_completed_dispatch_does_not_complete_entire_order(self):
        """Partial dispatch delivered should not mark order as fully delivered."""
        order2, lot2 = make_confirmed_order(self.buyer, self.fpo, self.variety, qty=600)
        c = auth_client(self.fpo_user)
        r1 = c.post(f'/api/v2/fpo/orders/{order2.id}/dispatch/', {
            'dispatched_quantity': '300',
        }, format='json')
        d1_id = r1.data['dispatch_id']
        c.post(f'/api/v2/fpo/dispatches/{d1_id}/delivery/', {
            'received_quantity': '300',
        }, format='json')
        order2.refresh_from_db()
        # 300 delivered out of 600 total — should be partially_delivered, not delivered
        self.assertEqual(order2.status, 'partially_delivered')


# ─── Traceability & Financial Integrity ──────────────────────────────────────

class TraceabilityTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer, self.buyer_user = make_buyer()
        self.order, self.lot = make_confirmed_order(
            self.buyer, self.fpo, self.variety, qty=500
        )

    def test_21_dispatched_inventory_retains_original_references(self):
        c = auth_client(self.fpo_user)
        c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '500',
        }, format='json')
        dispatch = DispatchRecord.objects.get(bulk_order=self.order)
        allocs = OrderDispatchAllocation.objects.filter(dispatch=dispatch)
        self.assertTrue(allocs.exists())
        # Each dispatch allocation links back to the original lot
        for da in allocs:
            self.assertEqual(da.order_allocation.lot, self.lot)

    def test_22_farmer_level_collection_traceability_preserved(self):
        """Dispatch allocation → PurchaseOrderLotAllocation → FPOInventoryLot → source_farmer."""
        c = auth_client(self.fpo_user)
        c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '500',
        }, format='json')
        dispatch = DispatchRecord.objects.get(bulk_order=self.order)
        da = OrderDispatchAllocation.objects.get(dispatch=dispatch)
        # Trace back to farmer
        lot = da.order_allocation.lot
        self.assertIsNotNone(lot.source_farmer)
        self.assertIsNotNone(lot.source_farmer.phone)

    def test_23_farmer_payable_records_remain_unchanged(self):
        farmer = self.lot.source_farmer
        payable_before = FarmerPayable.objects.filter(farmer=farmer).count()
        c = auth_client(self.fpo_user)
        c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '500',
        }, format='json')
        payable_after = FarmerPayable.objects.filter(farmer=farmer).count()
        self.assertEqual(payable_before, payable_after)

    def test_24_commission_records_remain_unchanged(self):
        earnings_before = ParticipantEarning.objects.count()
        c = auth_client(self.fpo_user)
        c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '500',
        }, format='json')
        earnings_after = ParticipantEarning.objects.count()
        self.assertEqual(earnings_before, earnings_after)


# ─── Buyer Delivery Confirmation ─────────────────────────────────────────────

class BuyerDeliveryConfirmationTest(TestCase):

    def setUp(self):
        self.variety = make_variety()
        self.fpo, self.fpo_user = make_fpo()
        self.buyer, self.buyer_user = make_buyer()
        self.order, self.lot = make_confirmed_order(
            self.buyer, self.fpo, self.variety, qty=300
        )
        c = auth_client(self.fpo_user)
        r = c.post(f'/api/v2/fpo/orders/{self.order.id}/dispatch/', {
            'dispatched_quantity': '300',
        }, format='json')
        self.dispatch_id = r.data['dispatch_id']
        c2 = auth_client(self.fpo_user)
        r2 = c2.post(f'/api/v2/fpo/dispatches/{self.dispatch_id}/delivery/', {
            'received_quantity': '300',
        }, format='json')
        self.delivery_id = r2.data['delivery_id']

    def test_buyer_can_confirm_receipt(self):
        c = auth_client(self.buyer_user)
        r = c.post(f'/api/v2/buyer/deliveries/{self.delivery_id}/confirm/', {
            'remarks': 'Received in good condition',
        }, format='json')
        self.assertEqual(r.status_code, 200)
        delivery = DeliveryRecord.objects.get(pk=self.delivery_id)
        self.assertTrue(delivery.confirmed_by_buyer)

    def test_buyer_confirm_is_idempotent(self):
        c = auth_client(self.buyer_user)
        c.post(f'/api/v2/buyer/deliveries/{self.delivery_id}/confirm/', format='json')
        r2 = c.post(f'/api/v2/buyer/deliveries/{self.delivery_id}/confirm/', format='json')
        self.assertIn(r2.status_code, [200])
        self.assertEqual(r2.data['status'], 'already_confirmed')


# ─── Regression ──────────────────────────────────────────────────────────────

class Phase09RegressionTest(TestCase):

    def test_existing_fpo_dashboard_still_works(self):
        fpo, fpo_user = make_fpo()
        c = auth_client(fpo_user)
        r = c.get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('warehouse', r.data)

    def test_existing_buyer_marketplace_still_works(self):
        buyer, buyer_user = make_buyer()
        c = auth_client(buyer_user)
        r = c.get('/api/v2/buyer/marketplace/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('results', r.data)

    def test_admin_order_overview(self):
        admin = make_user('+91999' + uuid.uuid4().hex[:7], 'admin')
        c = auth_client(admin)
        r = c.get('/api/v2/admin/orders/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('results', r.data)

    def test_fpo_order_list_accessible(self):
        fpo, fpo_user = make_fpo()
        buyer, buyer_user = make_buyer()
        variety = make_variety()
        order, lot = make_confirmed_order(buyer, fpo, variety)
        c = auth_client(fpo_user)
        r = c.get('/api/v2/fpo/orders/')
        self.assertEqual(r.status_code, 200)
        ids = [o['id'] for o in r.data['results']]
        self.assertIn(order.id, ids)

    def test_dispatch_creates_stock_movement_audit(self):
        fpo, fpo_user = make_fpo()
        buyer, buyer_user = make_buyer()
        variety = make_variety()
        order, lot = make_confirmed_order(buyer, fpo, variety, qty=200)
        c = auth_client(fpo_user)
        c.post(f'/api/v2/fpo/orders/{order.id}/dispatch/', {
            'dispatched_quantity': '200',
        }, format='json')
        movements = FPOStockMovement.objects.filter(lot=lot, movement_type='dispatch')
        self.assertTrue(movements.exists())
        self.assertEqual(movements.first().quantity, Decimal('200'))
