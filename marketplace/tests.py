from django.test import TestCase
from accounts.models import User
from .models import (
    InputCategory, AgriculturalProduct,
    CropCategory, CropVariety, ProduceListing
)


class InputMarketplaceTest(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user(
            username='+919000000010', phone='+919000000010',
            first_name='Seller', role='seller'
        )
        self.category = InputCategory.objects.create(name='Seeds', slug='seeds')

    def test_seller_owns_product(self):
        product = AgriculturalProduct.objects.create(
            seller=self.seller, category=self.category,
            name='Paddy Seeds BPT 5204', unit='kg',
            price_per_unit=120, stock_quantity=500, status='active'
        )
        self.assertEqual(product.seller, self.seller)
        self.assertTrue(product.is_available)

    def test_input_category_separate_from_crop_category(self):
        crop_cat = CropCategory.objects.create(name='Paddy', slug='paddy')
        self.assertNotEqual(self.category.__class__, crop_cat.__class__)
        self.assertEqual(InputCategory.objects.count(), 1)
        self.assertEqual(CropCategory.objects.count(), 1)


class FarmerProduceTest(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username='+919000000011', phone='+919000000011',
            first_name='Farmer', role='farmer'
        )
        self.category = CropCategory.objects.create(name='Paddy', slug='paddy')
        self.variety = CropVariety.objects.create(category=self.category, name='BPT 5204')

    def test_farmer_owns_produce_listing(self):
        listing = ProduceListing.objects.create(
            farmer=self.farmer, crop_variety=self.variety,
            available_quantity=100, unit='quintal',
            farmer_asking_price=2200, state='Telangana', district='Warangal'
        )
        self.assertEqual(listing.farmer, self.farmer)
        self.assertEqual(listing.farmer_asking_price, 2200)

    def test_farmer_asking_price_preserved(self):
        listing = ProduceListing.objects.create(
            farmer=self.farmer, crop_variety=self.variety,
            available_quantity=50, unit='quintal',
            farmer_asking_price=2500
        )
        listing.refresh_from_db()
        self.assertEqual(listing.farmer_asking_price, 2500)
