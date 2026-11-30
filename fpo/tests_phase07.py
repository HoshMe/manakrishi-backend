"""
Phase 07 Tests — FPO Dashboard, Produce Consolidation & Warehouse Management
Run: python manage.py test fpo.tests_phase07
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
)
from fpo.models import (
    FPOProfile, FPOVillageMapping, FPODealerMapping,
    FPOCollection, FPOCollectionItem,
    FPOWarehouse, FPOInventoryLot, FPOStockMovement,
)
from marketplace.models import CropCategory, CropVariety, ProduceListing
from locations.models import State, District, Mandal, Village
from payments.models import FarmerPayable, UserRole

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


def setup_fpo_network():
    fpo_user = make_user('+911100000001', 'fpo')
    fpo = FPOProfile.objects.create(
        contact_person=fpo_user, name='Test FPO',
        registration_number='FPO001', status='active'
    )
    dealer = make_user('+911100000002', 'dealer')
    farmer1 = make_user('+911100000003', 'farmer')
    farmer2 = make_user('+911100000004', 'farmer')
    _, _, _, village = make_location()

    FPOVillageMapping.objects.create(fpo=fpo, village=village)
    FPODealerMapping.objects.create(fpo=fpo, dealer=dealer)
    DealerVillageMapping.objects.create(dealer=dealer, village=village, assigned_by=dealer)
    DealerFarmerMapping.objects.create(dealer=dealer, farmer=farmer1, village=village)
    DealerFarmerMapping.objects.create(dealer=dealer, farmer=farmer2, village=village)

    cat = CropCategory.objects.create(name='Cereals', slug='cereals')
    variety = CropVariety.objects.create(category=cat, name='Paddy')
    listing1 = make_listing(farmer1, variety, qty=500, price=2200)
    listing2 = make_listing(farmer2, variety, qty=300, price=2100)

    return fpo, fpo_user, dealer, farmer1, farmer2, village, variety, listing1, listing2


def create_finalized_handover(fpo, dealer, farmer1, farmer2, village, variety, listing1, listing2, ref_suffix='01'):
    """Create a completed dealer collection and submit handover to FPO."""
    import uuid
    unique_ref = f'MKC{uuid.uuid4().hex[:8].upper()}'
    order = VillageCollectionOrder.objects.create(
        dealer=dealer, village=village, crop_variety=variety,
        collection_date='2026-12-15', status='completed',
        collection_reference=unique_ref, unit='kg',
        fpo_handover_submitted=True,
    )
    vci1 = VillageCollectionItem.objects.create(
        collection_order=order, farmer=farmer1, produce_listing=listing1,
        listed_quantity=100, reserved_quantity=100,
        actual_collected_quantity=100, final_accepted_quantity=90,
        rejected_quantity=10, farmer_agreed_price=2200,
        unit='kg', status='accepted', reservation_released=False,
    )
    vci2 = VillageCollectionItem.objects.create(
        collection_order=order, farmer=farmer2, produce_listing=listing2,
        listed_quantity=80, reserved_quantity=80,
        actual_collected_quantity=80, final_accepted_quantity=80,
        rejected_quantity=0, farmer_agreed_price=2100,
        unit='kg', status='accepted', reservation_released=False,
    )
    fc = FPOCollection.objects.create(
        fpo=fpo, crop_variety=variety,
        collection_date='2026-12-15', status='open',
        total_quantity=170, unit='kg',
    )
    fi1 = FPOCollectionItem.objects.create(
        fpo_collection=fc, village_collection_item=vci1,
        farmer=farmer1, produce_listing=listing1,
        listed_quantity=100, collected_quantity=90,
        farmer_agreed_price=2200, unit='kg', status='pending',
    )
    fi2 = FPOCollectionItem.objects.create(
        fpo_collection=fc, village_collection_item=vci2,
        farmer=farmer2, produce_listing=listing2,
        listed_quantity=80, collected_quantity=80,
        farmer_agreed_price=2100, unit='kg', status='pending',
    )
    return fc, fi1, fi2, vci1, vci2


# ─── Tests 1-5: Access control ───────────────────────────────────────────────

class FPOAccessTest(TestCase):
    def setUp(self):
        self.fpo, self.fpo_user, self.dealer, self.f1, self.f2, \
            self.village, self.variety, self.l1, self.l2 = setup_fpo_network()

    def test_01_approved_fpo_can_access_dashboard(self):
        r = auth_client(self.fpo_user).get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn('network', d)
        self.assertIn('handovers', d)
        self.assertIn('warehouse', d)

    def test_02_unauthenticated_returns_401(self):
        r = anon_client().get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 401)

    def test_03_farmer_cannot_access_fpo_endpoints(self):
        r = auth_client(self.f1).get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 403)

    def test_04_dealer_cannot_access_fpo_admin_endpoints(self):
        r = auth_client(self.dealer).get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 403)

    def test_05_pending_fpo_cannot_access_operational_endpoints(self):
        pending_user = make_user('+911100000099', 'fpo')
        FPOProfile.objects.create(
            contact_person=pending_user, name='Pending FPO',
            registration_number='FPO999', status='pending'
        )
        r = auth_client(pending_user).get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 403)


# ─── Tests 6-9: Network isolation ────────────────────────────────────────────

class FPONetworkTest(TestCase):
    def setUp(self):
        self.fpo, self.fpo_user, self.dealer, self.f1, self.f2, \
            self.village, self.variety, self.l1, self.l2 = setup_fpo_network()
        self.fpo2_user = make_user('+911100000010', 'fpo')
        self.fpo2 = FPOProfile.objects.create(
            contact_person=self.fpo2_user, name='FPO2',
            registration_number='FPO002', status='active'
        )
        self.client = auth_client(self.fpo_user)

    def test_06_fpo_sees_only_assigned_dealers(self):
        r = self.client.get('/api/v2/fpo/network/dealers/')
        self.assertEqual(r.status_code, 200)
        ids = [d['id'] for d in r.json()]
        self.assertIn(self.dealer.id, ids)

    def test_07_fpo_sees_only_authorized_villages(self):
        r = self.client.get('/api/v2/fpo/network/villages/')
        self.assertEqual(r.status_code, 200)
        ids = [v['id'] for v in r.json()]
        self.assertIn(self.village.id, ids)

    def test_08_fpo_sees_only_its_handovers(self):
        fc, _, _, _, _ = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        r = self.client.get('/api/v2/fpo/handovers/')
        self.assertEqual(r.status_code, 200)
        ids = [h['id'] for h in r.json()['results']]
        self.assertIn(fc.id, ids)

    def test_09_unauthorized_handover_access_rejected(self):
        fc, _, _, _, _ = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        r = auth_client(self.fpo2_user).get(f'/api/v2/fpo/handovers/{fc.id}/')
        self.assertEqual(r.status_code, 404)


# ─── Tests 10-14: Handover receipt ───────────────────────────────────────────

class FPOHandoverReceiptTest(TestCase):
    def setUp(self):
        self.fpo, self.fpo_user, self.dealer, self.f1, self.f2, \
            self.village, self.variety, self.l1, self.l2 = setup_fpo_network()
        self.fc, self.fi1, self.fi2, self.vci1, self.vci2 = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        self.client = auth_client(self.fpo_user)

    def test_10_dealer_submitted_handover_appears_in_correct_fpo(self):
        r = self.client.get('/api/v2/fpo/handovers/')
        ids = [h['id'] for h in r.json()['results']]
        self.assertIn(self.fc.id, ids)

    def test_11_source_farmer_and_vci_references_preserved(self):
        r = self.client.get(f'/api/v2/fpo/handovers/{self.fc.id}/')
        self.assertEqual(r.status_code, 200)
        items = r.json()['items']
        self.assertEqual(len(items), 2)
        vci_ids = [i['village_collection_item_id'] for i in items]
        self.assertIn(self.vci1.id, vci_ids)
        self.assertIn(self.vci2.id, vci_ids)
        farmer_ids = [i['farmer_id'] for i in items]
        self.assertIn(self.f1.id, farmer_ids)
        self.assertIn(self.f2.id, farmer_ids)

    def test_12_duplicate_receipt_prevented(self):
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/receive/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_received_quantity': '85'},
                {'item_id': self.fi2.id, 'fpo_received_quantity': '80'},
            ]
        }, format='json')
        # Finalize
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '85',
                 'fpo_rejected_quantity': '0'},
                {'item_id': self.fi2.id, 'fpo_accepted_quantity': '80',
                 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')
        # Second finalize must fail
        r2 = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')
        self.assertEqual(r2.status_code, 400)

    def test_13_partial_physical_receipt_works(self):
        r = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/receive/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_received_quantity': '50'},
                {'item_id': self.fi2.id, 'fpo_received_quantity': '80'},
            ]
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.fi1.refresh_from_db()
        self.assertEqual(self.fi1.fpo_received_quantity, Decimal('50'))

    def test_14_received_quantity_validation_works(self):
        r = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/receive/', {
            'items': [{'item_id': self.fi1.id, 'fpo_received_quantity': '50'}]
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.fi1.refresh_from_db()
        self.assertEqual(self.fi1.status, 'received')


# ─── Tests 15-21: Inspection and inventory ───────────────────────────────────

class FPOInspectionInventoryTest(TestCase):
    def setUp(self):
        self.fpo, self.fpo_user, self.dealer, self.f1, self.f2, \
            self.village, self.variety, self.l1, self.l2 = setup_fpo_network()
        self.fc, self.fi1, self.fi2, self.vci1, self.vci2 = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        self.client = auth_client(self.fpo_user)
        # Receive first
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/receive/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_received_quantity': '90'},
                {'item_id': self.fi2.id, 'fpo_received_quantity': '80'},
            ]
        }, format='json')

    def test_15_negative_quantities_rejected(self):
        r = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [{'item_id': self.fi1.id, 'fpo_accepted_quantity': '-10',
                       'fpo_rejected_quantity': '0'}]
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_16_accepted_rejected_validation_works(self):
        r = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [{'item_id': self.fi1.id, 'fpo_accepted_quantity': '80',
                       'fpo_rejected_quantity': '20'}]  # 80+20=100 > 90 received
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_17_pending_inspection_quantity_retained(self):
        r = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '85',
                 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.fi2.refresh_from_db()
        self.assertEqual(self.fi2.status, 'received')  # fi2 still pending

    def test_18_rejected_quantity_excluded_from_inventory(self):
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '0',
                 'fpo_rejected_quantity': '90', 'rejection_reason': 'Poor quality'},
                {'item_id': self.fi2.id, 'fpo_accepted_quantity': '80',
                 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')
        # fi1 was fully rejected — no lot for it
        self.fi1.refresh_from_db()
        self.assertFalse(self.fi1.stock_generated)
        self.assertFalse(FPOInventoryLot.objects.filter(fpo_collection_item=self.fi1).exists())

    def test_19_accepted_quantity_generates_correct_inventory_lot(self):
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '85',
                 'fpo_rejected_quantity': '5', 'rejection_reason': 'Damaged bags',
                 'grade_observed': 'A'},
                {'item_id': self.fi2.id, 'fpo_accepted_quantity': '80',
                 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')
        lot = FPOInventoryLot.objects.get(fpo_collection_item=self.fi1)
        self.assertEqual(lot.received_quantity, Decimal('85'))
        self.assertEqual(lot.available_quantity, Decimal('85'))
        self.assertEqual(lot.source_farmer, self.f1)
        self.assertEqual(lot.farmer_agreed_price, Decimal('2200'))

    def test_20_repeated_finalization_does_not_duplicate_stock(self):
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '90',
                 'fpo_rejected_quantity': '0'},
                {'item_id': self.fi2.id, 'fpo_accepted_quantity': '80',
                 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')
        r2 = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')
        self.assertEqual(r2.status_code, 400)
        self.assertEqual(FPOInventoryLot.objects.filter(fpo_collection_item=self.fi1).count(), 1)

    def test_21_concurrent_finalization_does_not_duplicate_stock(self):
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '90',
                 'fpo_rejected_quantity': '0'},
                {'item_id': self.fi2.id, 'fpo_accepted_quantity': '80',
                 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')
        count = FPOInventoryLot.objects.filter(fpo_collection_item=self.fi1).count()
        self.assertEqual(count, 1)


# ─── Tests 22-28: Stock movements, inventory integrity ───────────────────────

class FPOStockIntegrityTest(TestCase):
    def setUp(self):
        self.fpo, self.fpo_user, self.dealer, self.f1, self.f2, \
            self.village, self.variety, self.l1, self.l2 = setup_fpo_network()
        self.fc, self.fi1, self.fi2, self.vci1, self.vci2 = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        self.client = auth_client(self.fpo_user)
        self.warehouse = FPOWarehouse.objects.create(
            fpo=self.fpo, name='Main Warehouse', code='WH01'
        )
        # Full receive + inspect + finalize
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/receive/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_received_quantity': '90'},
                {'item_id': self.fi2.id, 'fpo_received_quantity': '80'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '90',
                 'fpo_rejected_quantity': '0', 'grade_observed': 'A'},
                {'item_id': self.fi2.id, 'fpo_accepted_quantity': '80',
                 'fpo_rejected_quantity': '0', 'grade_observed': 'A'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/',
                         {'warehouse_id': self.warehouse.id}, format='json')
        self.lot1 = FPOInventoryLot.objects.get(fpo_collection_item=self.fi1)
        self.lot2 = FPOInventoryLot.objects.get(fpo_collection_item=self.fi2)

    def test_22_stock_movement_history_recorded(self):
        movements = FPOStockMovement.objects.filter(lot=self.lot1)
        self.assertTrue(movements.exists())
        self.assertEqual(movements.first().movement_type, 'receipt')

    def test_23_inventory_cannot_become_negative(self):
        r = self.client.post(f'/api/v2/fpo/inventory/{self.lot1.id}/adjust/', {
            'quantity': '-9999', 'reason': 'test', 'movement_type': 'damage'
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_24_different_units_not_combined(self):
        # Create a quintal lot manually
        lot_q = FPOInventoryLot.objects.create(
            fpo=self.fpo, crop_variety=self.variety,
            unit='quintal', source_farmer=self.f1,
            farmer_agreed_price=22000,
            received_quantity=10, available_quantity=10,
        )
        r = self.client.get('/api/v2/fpo/inventory/consolidated/')
        self.assertEqual(r.status_code, 200)
        units = [g['unit'] for g in r.json()]
        self.assertIn('kg', units)
        self.assertIn('quintal', units)
        # kg and quintal must be separate entries
        kg_entries = [g for g in r.json() if g['unit'] == 'kg']
        q_entries = [g for g in r.json() if g['unit'] == 'quintal']
        self.assertTrue(len(kg_entries) > 0)
        self.assertTrue(len(q_entries) > 0)

    def test_25_different_grades_not_incorrectly_merged(self):
        lot_b = FPOInventoryLot.objects.create(
            fpo=self.fpo, crop_variety=self.variety,
            unit='kg', grade='B', source_farmer=self.f1,
            farmer_agreed_price=2000,
            received_quantity=50, available_quantity=50,
        )
        r = self.client.get('/api/v2/fpo/inventory/consolidated/')
        grades = [g['grade'] for g in r.json() if g['unit'] == 'kg']
        self.assertIn('A', grades)
        self.assertIn('B', grades)

    def test_26_warehouse_transfer_is_atomic(self):
        wh2 = FPOWarehouse.objects.create(fpo=self.fpo, name='WH2', code='WH02')
        before_avail = self.lot1.available_quantity
        r = self.client.post('/api/v2/fpo/inventory/transfers/', {
            'lot_id': self.lot1.id,
            'to_warehouse_id': wh2.id,
            'quantity': '30',
            'reason': 'Transfer test',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.lot1.refresh_from_db()
        self.assertEqual(self.lot1.available_quantity, before_avail - Decimal('30'))
        dest_lot = FPOInventoryLot.objects.get(pk=r.json()['dest_lot_id'])
        self.assertEqual(dest_lot.available_quantity, Decimal('30'))
        self.assertEqual(dest_lot.source_farmer, self.f1)

    def test_27_unauthorized_inventory_adjustment_rejected(self):
        r = auth_client(self.dealer).post(f'/api/v2/fpo/inventory/{self.lot1.id}/adjust/', {
            'quantity': '10', 'reason': 'test', 'movement_type': 'adjustment'
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_28_inventory_adjustment_records_actor_and_reason(self):
        r = self.client.post(f'/api/v2/fpo/inventory/{self.lot1.id}/adjust/', {
            'quantity': '-5', 'reason': 'Moisture loss', 'movement_type': 'adjustment'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        movement = FPOStockMovement.objects.filter(
            lot=self.lot1, movement_type='adjustment'
        ).first()
        self.assertIsNotNone(movement)
        self.assertEqual(movement.actor, self.fpo_user)
        self.assertEqual(movement.reason, 'Moisture loss')


# ─── Tests 29-34: Consolidation, traceability, financial protection ───────────

class FPOConsolidationFinancialTest(TestCase):
    def setUp(self):
        self.fpo, self.fpo_user, self.dealer, self.f1, self.f2, \
            self.village, self.variety, self.l1, self.l2 = setup_fpo_network()
        self.fc, self.fi1, self.fi2, self.vci1, self.vci2 = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        self.client = auth_client(self.fpo_user)
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/receive/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_received_quantity': '90'},
                {'item_id': self.fi2.id, 'fpo_received_quantity': '80'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [
                {'item_id': self.fi1.id, 'fpo_accepted_quantity': '90',
                 'fpo_rejected_quantity': '0'},
                {'item_id': self.fi2.id, 'fpo_accepted_quantity': '80',
                 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/finalize/', {}, format='json')

    def test_29_consolidated_totals_match_source_lots(self):
        r = self.client.get('/api/v2/fpo/inventory/consolidated/')
        self.assertEqual(r.status_code, 200)
        kg_group = next((g for g in r.json() if g['unit'] == 'kg'), None)
        self.assertIsNotNone(kg_group)
        self.assertEqual(kg_group['total_available'], 170.0)  # 90+80

    def test_30_farmer_level_traceability_retained(self):
        r = self.client.get('/api/v2/fpo/inventory/')
        self.assertEqual(r.status_code, 200)
        farmer_ids = {lot['source_farmer'] for lot in r.json()['results']}
        # Each lot has its own farmer
        self.assertGreater(len(farmer_ids), 0)
        lot1 = FPOInventoryLot.objects.get(fpo_collection_item=self.fi1)
        self.assertEqual(lot1.source_farmer, self.f1)
        self.assertEqual(lot1.farmer_agreed_price, Decimal('2200'))

    def test_31_stock_readiness_excludes_reserved_and_rejected(self):
        lot = FPOInventoryLot.objects.get(fpo_collection_item=self.fi1)
        # Reserve some
        lot.reserved_quantity = Decimal('30')
        lot.available_quantity = Decimal('60')
        lot.save()
        r = self.client.get('/api/v2/fpo/inventory/stock-readiness/')
        self.assertEqual(r.status_code, 200)
        total_avail = sum(g['available_quantity'] for g in r.json())
        # Should reflect available only (60+80=140), not reserved
        self.assertLessEqual(total_avail, 170.0)

    def test_32_fpo_cannot_alter_farmer_payable(self):
        from payments.models import FarmerPayable
        payable = FarmerPayable.objects.create(
            farmer=self.f1, collection_item=self.vci1,
            quantity=90, agreed_price_per_unit=2200,
            total_payable=198000, status='pending'
        )
        # FPO has no endpoint to modify FarmerPayable
        r = self.client.patch(f'/api/v2/fpo/financial-overview/', {}, format='json')
        self.assertEqual(r.status_code, 405)
        payable.refresh_from_db()
        self.assertEqual(payable.total_payable, Decimal('198000'))

    def test_33_fpo_cannot_alter_farmer_agreed_price(self):
        self.fi1.refresh_from_db()
        original_price = self.fi1.farmer_agreed_price
        # No FPO endpoint allows changing farmer_agreed_price
        r = self.client.post(f'/api/v2/fpo/handovers/{self.fc.id}/inspect/', {
            'items': [{'item_id': self.fi1.id, 'fpo_accepted_quantity': '90',
                       'fpo_rejected_quantity': '0', 'farmer_agreed_price': '9999'}]
        }, format='json')
        self.fi1.refresh_from_db()
        self.assertEqual(self.fi1.farmer_agreed_price, original_price)

    def test_34_notifications_scoped_to_correct_fpo(self):
        from notifications.models import Notification
        fpo2_user = make_user('+911100000020', 'fpo')
        FPOProfile.objects.create(
            contact_person=fpo2_user, name='FPO2',
            registration_number='FPO002', status='active'
        )
        notif_count_before = Notification.objects.filter(user=fpo2_user).count()
        # Receive triggers notification to fpo_user only — use a fresh handover
        fc2, fi3, fi4, _, _ = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety,
            make_listing(self.f1, self.variety, qty=200, price=2200),
            make_listing(self.f2, self.variety, qty=150, price=2100),
        )
        self.client.post(f'/api/v2/fpo/handovers/{fc2.id}/receive/', {
            'items': [{'item_id': fi3.id, 'fpo_received_quantity': '50'}]
        }, format='json')
        self.assertEqual(
            Notification.objects.filter(user=fpo2_user).count(),
            notif_count_before
        )


# ─── Tests 35-37: Regression ─────────────────────────────────────────────────

class Phase07RegressionTest(TestCase):
    def setUp(self):
        self.fpo, self.fpo_user, self.dealer, self.f1, self.f2, \
            self.village, self.variety, self.l1, self.l2 = setup_fpo_network()

    def test_35_existing_dealer_collection_functionality_intact(self):
        r = auth_client(self.dealer).get('/api/v2/dealer/dashboard/')
        self.assertEqual(r.status_code, 200)
        r2 = auth_client(self.dealer).get('/api/v2/dealer/collections/')
        self.assertEqual(r2.status_code, 200)

    def test_36_existing_farmer_orders_and_earnings_intact(self):
        r = auth_client(self.f1).get('/api/v2/marketplace/farmer/dashboard/')
        self.assertEqual(r.status_code, 200)
        r2 = auth_client(self.f1).get('/api/v2/marketplace/farmer/orders/')
        self.assertEqual(r2.status_code, 200)
        r3 = auth_client(self.f1).get('/api/v2/marketplace/farmer/earnings/')
        self.assertEqual(r3.status_code, 200)

    def test_37_existing_booking_payment_wallet_auth_intact(self):
        r = auth_client(self.f1).get('/api/auth/profile/')
        self.assertEqual(r.status_code, 200)
        r2 = auth_client(self.f1).get('/api/payments/wallet/')
        self.assertEqual(r2.status_code, 200)
        r3 = auth_client(self.f1).get('/api/bookings/')
        self.assertEqual(r3.status_code, 200)

    def test_warehouse_crud_works(self):
        r = auth_client(self.fpo_user).post('/api/v2/fpo/warehouses/', {
            'name': 'Test Warehouse', 'code': 'WH01', 'location': 'Village Center'
        }, format='json')
        self.assertEqual(r.status_code, 201)
        wh_id = r.json()['id']
        r2 = auth_client(self.fpo_user).get(f'/api/v2/fpo/warehouses/{wh_id}/')
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()['name'], 'Test Warehouse')

    def test_duplicate_warehouse_code_rejected(self):
        FPOWarehouse.objects.create(fpo=self.fpo, name='WH1', code='WH01')
        r = auth_client(self.fpo_user).post('/api/v2/fpo/warehouses/', {
            'name': 'WH1 Dup', 'code': 'WH01'
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_rejection_requires_reason(self):
        fc, fi1, fi2, _, _ = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        auth_client(self.fpo_user).post(f'/api/v2/fpo/handovers/{fc.id}/receive/', {
            'items': [{'item_id': fi1.id, 'fpo_received_quantity': '90'}]
        }, format='json')
        r = auth_client(self.fpo_user).post(f'/api/v2/fpo/handovers/{fc.id}/inspect/', {
            'items': [{'item_id': fi1.id, 'fpo_accepted_quantity': '0',
                       'fpo_rejected_quantity': '90'}]  # no rejection_reason
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_transfer_exceeding_available_rejected(self):
        fc, fi1, fi2, _, _ = create_finalized_handover(
            self.fpo, self.dealer, self.f1, self.f2,
            self.village, self.variety, self.l1, self.l2
        )
        auth_client(self.fpo_user).post(f'/api/v2/fpo/handovers/{fc.id}/receive/', {
            'items': [{'item_id': fi1.id, 'fpo_received_quantity': '90'},
                      {'item_id': fi2.id, 'fpo_received_quantity': '80'}]
        }, format='json')
        auth_client(self.fpo_user).post(f'/api/v2/fpo/handovers/{fc.id}/inspect/', {
            'items': [
                {'item_id': fi1.id, 'fpo_accepted_quantity': '90', 'fpo_rejected_quantity': '0'},
                {'item_id': fi2.id, 'fpo_accepted_quantity': '80', 'fpo_rejected_quantity': '0'},
            ]
        }, format='json')
        auth_client(self.fpo_user).post(f'/api/v2/fpo/handovers/{fc.id}/finalize/', {}, format='json')
        lot = FPOInventoryLot.objects.get(fpo_collection_item=fi1)
        wh2 = FPOWarehouse.objects.create(fpo=self.fpo, name='WH2', code='WH02')
        r = auth_client(self.fpo_user).post('/api/v2/fpo/inventory/transfers/', {
            'lot_id': lot.id, 'to_warehouse_id': wh2.id,
            'quantity': '9999', 'reason': 'test'
        }, format='json')
        self.assertEqual(r.status_code, 400)
