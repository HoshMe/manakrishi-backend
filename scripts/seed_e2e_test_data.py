"""
ManaKrishi E2E Test Data Seeder
================================
Creates deterministic test accounts for every role used by mobile E2E tests.
Safe to run multiple times — uses get_or_create throughout.

Usage (inside Docker):
    docker exec manakrishi_backend-web-1 python scripts/seed_e2e_test_data.py

All test phones use +91999XXXXXXX range.
All test passwords: TestPass@2024
"""

import os
import sys

# Ensure project root is on path when run as a plain script
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

import django
django.setup()

from django.db import transaction
from accounts.models import User

PASSWORD = 'TestPass@2024'

TEST_USERS = [
    # (phone, first_name, last_name, role, district, state)
    ('+919990000001', 'Arjun',  'Farmer',   'farmer',   'Hyderabad', 'Telangana'),
    ('+919990000002', 'Priya',  'Farmer2',  'farmer',   'Hyderabad', 'Telangana'),
    ('+919990000010', 'Ravi',   'Dealer',   'dealer',   'Hyderabad', 'Telangana'),
    ('+919990000020', 'Sunita', 'FPO',      'fpo',      'Hyderabad', 'Telangana'),
    ('+919990000030', 'Vikram', 'Buyer',    'buyer',    'Mumbai',    'Maharashtra'),
    ('+919990000040', 'Kiran',  'Operator', 'operator', 'Hyderabad', 'Telangana'),
    ('+919990000050', 'Admin',  'Test',     'admin',    'Hyderabad', 'Telangana'),
]

created = []
updated = []

with transaction.atomic():
    for phone, first, last, role, district, state in TEST_USERS:
        user, is_new = User.objects.get_or_create(
            phone=phone,
            defaults={
                'username': phone,
                'first_name': first,
                'last_name': last,
                'role': role,
                'district': district,
                'state': state,
                'is_active': True,
                'is_verified': True,
            }
        )
        user.set_password(PASSWORD)
        if role == 'admin':
            user.is_superuser = True
            user.is_staff = True
        user.is_active = True
        user.is_verified = True
        user.district = district
        user.state = state
        user.save()
        (created if is_new else updated).append(f'{phone} ({role})')

print(f'Created {len(created)} users: {created}')
print(f'Updated {len(updated)} users: {updated}')
print()
print('Test credentials:')
print(f'  Password for all: {PASSWORD}')
for phone, _, _, role, _, _ in TEST_USERS:
    print(f'  {role:10s}  {phone}')
