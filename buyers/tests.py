from django.test import TestCase
from accounts.models import User
from locations.models import State, District, Mandal, Village
from marketplace.models import CropCategory, CropVariety, ProduceListing
from .models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionOrder, VillageCollectionItem,
    BuyerProfile, BulkPurchaseOrder, BulkOrderAllocation
)


class VillageCollectionTest(TestCase):
    def setUp(self):
        self.dealer = User.objects.create_user(
            username='+919000000020', phone='+919000000020',
            first_name='Dealer', role='dealer'
        )
        self.farmer1 = User.objects.create_user(
            username='+919000000021', phone='+919000000021',
            first_name='Farmer1', role='farmer'
        )
        self.farmer2 = User.objects.create_user(
            username='+919000000022', phone='+919000000022',
            first_name='Farmer2', role='farmer'
        )
        state = State.objects.create(name='Telangana', code='TS')
        district = District.objects.create(state=state, name='Warangal')
        mandal = Mandal.objects.create(district=district, name='Hanamkonda')
        self.village = Village.objects.create(mandal=mandal, name='Kazipet')
        category = CropCategory.objects.create(name='Paddy', slug='paddy')
        self.variety = CropVariety.objects.create(category=category, name='BPT 5204')
        self.listing1 = ProduceListing.objects.create(
            farmer=self.farmer1, crop_variety=self.variety,
            available_quantity=100, unit='quintal', farmer_asking_price=2200
        )
        self.listing2 = ProduceListing.objects.create(
            farmer=self.farmer2, crop_variety=self.variety,
            available_quantity=80, unit='quintal', farmer_asking_price=2100
        )

    def test_farmer_records_preserved_in_collection(self):
        order = VillageCollectionOrder.objects.create(
            dealer=self.dealer, village=self.village,
            crop_variety=self.variety, collection_date='2026-12-01'
        )
        item1 = VillageCollectionItem.objects.create(
            collection_order=order, farmer=self.farmer1,
            produce_listing=self.listing1,
            listed_quantity=100, farmer_agreed_price=2200
        )
        item2 = VillageCollectionItem.objects.create(
            collection_order=order, farmer=self.farmer2,
            produce_listing=self.listing2,
            listed_quantity=80, farmer_agreed_price=2100
        )
        self.assertEqual(order.items.count(), 2)
        self.assertEqual(item1.farmer, self.farmer1)
        self.assertEqual(item2.farmer, self.farmer2)
        self.assertEqual(item1.farmer_agreed_price, 2200)
        self.assertEqual(item2.farmer_agreed_price, 2100)

    def test_farmer_agreed_price_not_modified(self):
        order = VillageCollectionOrder.objects.create(
            dealer=self.dealer, village=self.village,
            crop_variety=self.variety, collection_date='2026-12-01'
        )
        item = VillageCollectionItem.objects.create(
            collection_order=order, farmer=self.farmer1,
            produce_listing=self.listing1,
            listed_quantity=100, farmer_agreed_price=2200
        )
        item.actual_collected_quantity = 95
        item.final_accepted_quantity = 95
        item.save()
        item.refresh_from_db()
        self.assertEqual(item.farmer_agreed_price, 2200)
        self.assertEqual(item.payment_entitlement, 95 * 2200)

    def test_bulk_order_allocation_preserves_farmer_records(self):
        order = VillageCollectionOrder.objects.create(
            dealer=self.dealer, village=self.village,
            crop_variety=self.variety, collection_date='2026-12-01'
        )
        item1 = VillageCollectionItem.objects.create(
            collection_order=order, farmer=self.farmer1,
            produce_listing=self.listing1,
            listed_quantity=100, farmer_agreed_price=2200,
            final_accepted_quantity=100
        )
        buyer_user = User.objects.create_user(
            username='+919000000030', phone='+919000000030',
            first_name='Buyer', role='buyer'
        )
        buyer = BuyerProfile.objects.create(user=buyer_user, company_name='Agro Traders')
        bulk_order = BulkPurchaseOrder.objects.create(
            buyer=buyer, crop_variety=self.variety,
            total_quantity=100, unit='quintal', agreed_price_per_unit=2300
        )
        allocation = BulkOrderAllocation.objects.create(
            bulk_order=bulk_order, collection_item=item1,
            farmer=self.farmer1, allocated_quantity=100,
            farmer_payment_amount=100 * 2200
        )
        self.assertEqual(allocation.farmer, self.farmer1)
        self.assertEqual(allocation.farmer_payment_amount, 220000)
        # Bulk order price != farmer agreed price — both preserved
        self.assertEqual(bulk_order.agreed_price_per_unit, 2300)
        self.assertEqual(item1.farmer_agreed_price, 2200)
