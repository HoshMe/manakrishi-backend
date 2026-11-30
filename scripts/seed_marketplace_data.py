"""
ManaKrishi Marketplace E2E Seed
=================================
Seeds all reference and transactional data needed for complete marketplace E2E tests.
Safe to run multiple times.
"""

import os, sys, django
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.db import transaction
from decimal import Decimal

FARMER_PHONE   = '+919990000001'
DEALER_PHONE   = '+919990000010'
FPO_PHONE      = '+919990000020'
BUYER_PHONE    = '+919990000030'
OPERATOR_PHONE = '+919990000040'
SELLER_PHONE   = '+919990000003'

from accounts.models import User

farmer   = User.objects.get(phone=FARMER_PHONE)
dealer   = User.objects.get(phone=DEALER_PHONE)
fpo_user = User.objects.get(phone=FPO_PHONE)
buyer_u  = User.objects.get(phone=BUYER_PHONE)
operator = User.objects.get(phone=OPERATOR_PHONE)

seller, _ = User.objects.get_or_create(
    phone=SELLER_PHONE,
    defaults={
        'username': SELLER_PHONE, 'first_name': 'Seller', 'last_name': 'Test',
        'role': 'seller', 'district': 'Hyderabad', 'state': 'Telangana',
        'is_active': True, 'is_verified': True,
    }
)
seller.set_password('TestPass@2024')
seller.save()

with transaction.atomic():

    # ── Locations ─────────────────────────────────────────────────────────────
    from locations.models import State, District, Mandal, Village
    state, _ = State.objects.get_or_create(name='Telangana', defaults={'code': 'TS'})
    district, _ = District.objects.get_or_create(name='Hyderabad', state=state)
    mandal, _ = Mandal.objects.get_or_create(name='Secunderabad', district=district)
    village, _ = Village.objects.get_or_create(name='Test Village', mandal=mandal)
    print(f'Location: {village.name} > {mandal.name} > {district.name} > {state.name}')

    # ── Crop categories + varieties ───────────────────────────────────────────
    from marketplace.models import CropCategory, CropVariety
    veg_cat, _ = CropCategory.objects.get_or_create(name='Vegetables', defaults={'slug': 'vegetables', 'is_active': True, 'order': 1})
    grain_cat, _ = CropCategory.objects.get_or_create(name='Grains', defaults={'slug': 'grains', 'is_active': True, 'order': 2})
    tomato, _ = CropVariety.objects.get_or_create(name='Tomato', category=veg_cat, defaults={'local_name': 'Tamatar', 'is_active': True})
    paddy, _ = CropVariety.objects.get_or_create(name='Paddy', category=grain_cat, defaults={'local_name': 'Chawal', 'is_active': True})
    onion, _ = CropVariety.objects.get_or_create(name='Onion', category=veg_cat, defaults={'local_name': 'Pyaz', 'is_active': True})
    print(f'Crops: {tomato.name}, {paddy.name}, {onion.name}')

    # ── Input categories + products ───────────────────────────────────────────
    from marketplace.models import InputCategory, AgriculturalProduct
    fert_cat, _ = InputCategory.objects.get_or_create(name='Fertilizers', defaults={'slug': 'fertilizers', 'is_active': True, 'order': 1})
    pest_cat, _ = InputCategory.objects.get_or_create(name='Pesticides', defaults={'slug': 'pesticides', 'is_active': True, 'order': 2})

    product, _ = AgriculturalProduct.objects.get_or_create(
        name='NPK Fertilizer 19-19-19', seller=seller,
        defaults={
            'category': fert_cat, 'brand': 'AgriGold',
            'description': 'Balanced NPK fertilizer for all crops',
            'price_per_unit': Decimal('450.00'), 'unit': 'kg',
            'stock_quantity': Decimal('500'),
            'district': 'Hyderabad', 'state': 'Telangana', 'status': 'active',
        }
    )
    product2, _ = AgriculturalProduct.objects.get_or_create(
        name='Chlorpyrifos 20% EC', seller=seller,
        defaults={
            'category': pest_cat, 'brand': 'Bayer',
            'description': 'Broad spectrum insecticide',
            'price_per_unit': Decimal('320.00'), 'unit': 'litre',
            'stock_quantity': Decimal('200'),
            'district': 'Hyderabad', 'state': 'Telangana', 'status': 'active',
        }
    )
    print(f'Products: {product.name}, {product2.name}')

    # ── Service pricing + crops (booking form) ────────────────────────────────
    from bookings.models import ServicePricing, Crop
    for svc, price in [
        ('drone_spraying', 600), ('tractor_rental', 800),
        ('harvester', 1200), ('rotavator', 500), ('fertilizer_spraying', 550),
    ]:
        ServicePricing.objects.get_or_create(service=svc, defaults={'price_per_acre': Decimal(str(price))})
    for crop_name in ['Paddy', 'Wheat', 'Cotton', 'Maize', 'Tomato', 'Onion']:
        Crop.objects.get_or_create(name=crop_name, defaults={'is_active': True, 'order': 1})
    print('ServicePricing and Crops seeded')

    # ── Machine for operator ──────────────────────────────────────────────────
    from accounts.models import Machine
    machine, _ = Machine.objects.get_or_create(
        operator=operator, machine_type='drone',
        defaults={
            'brand': 'DJI', 'model_name': 'Agras T30',
            'rental_price': Decimal('600'), 'pricing_unit': 'per_acre',
            'operating_district': 'Hyderabad', 'operating_state': 'Telangana',
            'availability_status': 'available', 'is_active': True,
            'description': 'Professional agricultural drone',
        }
    )
    print(f'Machine: {machine.get_machine_type_display()} by {operator.first_name}')

    # ── Dealer-village + dealer-farmer mappings ───────────────────────────────
    from buyers.models import DealerVillageMapping, DealerFarmerMapping
    dvm, _ = DealerVillageMapping.objects.get_or_create(dealer=dealer, village=village, defaults={'is_active': True})
    dfm, _ = DealerFarmerMapping.objects.get_or_create(dealer=dealer, farmer=farmer, defaults={'village': village, 'is_active': True})
    print(f'Dealer mappings: {dealer.first_name} → {village.name}, {farmer.first_name}')

    # ── FPO profile linked to test FPO user ───────────────────────────────────
    from fpo.models import FPOProfile, FPOWarehouse
    fpo_profile, _ = FPOProfile.objects.get_or_create(
        contact_person=fpo_user,
        defaults={
            'name': 'ManaKrishi Test FPC',
            'registration_number': 'FPC-TEST-001',
            'org_type': 'fpc',
            'district': 'Hyderabad', 'state': 'Telangana',
            'status': 'approved',
        }
    )
    warehouse, _ = FPOWarehouse.objects.get_or_create(
        fpo=fpo_profile, name='Main Warehouse',
        defaults={
            'location': 'Hyderabad', 'capacity_tonnes': Decimal('100'), 'is_active': True,
        }
    )
    print(f'FPO: {fpo_profile.name} status={fpo_profile.status}')

    # ── Buyer profile linked to test buyer user ───────────────────────────────
    from buyers.models import BuyerProfile
    buyer_profile, created = BuyerProfile.objects.get_or_create(
        user=buyer_u,
        defaults={
            'company_name': 'Test Agro Exports',
            'contact_person': 'Vikram Buyer',
            'buyer_type': 'exporter',
            'district': 'Mumbai', 'state': 'Maharashtra',
            'status': 'approved',
        }
    )
    if not created and buyer_profile.status != 'approved':
        buyer_profile.status = 'approved'
        buyer_profile.save(update_fields=['status'])
    print(f'BuyerProfile: {buyer_profile.company_name} status={buyer_profile.status}')

    # ── Produce listing for farmer ────────────────────────────────────────────
    from marketplace.models import ProduceListing
    listing, _ = ProduceListing.objects.get_or_create(
        farmer=farmer, crop_variety=tomato,
        defaults={
            'available_quantity': Decimal('500'), 'reserved_quantity': Decimal('0'),
            'unit': 'kg', 'farmer_asking_price': Decimal('1500'),
            'grade': 'A', 'district': 'Hyderabad', 'state': 'Telangana',
            'village': village, 'status': 'active',
        }
    )
    print(f'ProduceListing: {listing.crop_variety.name} {listing.available_quantity}{listing.unit} ₹{listing.farmer_asking_price}')

print('\n=== Marketplace seed complete ===')
print('Seller: +919990000003 / TestPass@2024')
