from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from accounts.models import User
from payments.models import UserRole


class UserCompatibilityTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.credentials(HTTP_X_API_KEY='mk-dev-key-2024')
        self.user = User.objects.create_user(
            username='+919000000001', phone='+919000000001',
            first_name='Test', last_name='Farmer', role='farmer'
        )
        self.user.set_password('test1234')
        self.user.save()

    def test_existing_user_login_works(self):
        res = self.client.post('/api/auth/login/', {'phone': '+919000000001', 'password': 'test1234'})
        self.assertEqual(res.status_code, 200)
        self.assertIn('tokens', res.data)
        self.assertIn('user', res.data)
        self.assertEqual(res.data['user']['role'], 'farmer')

    def test_role_field_preserved(self):
        self.assertEqual(self.user.role, 'farmer')

    def test_existing_user_id_preserved(self):
        fetched = User.objects.get(phone='+919000000001')
        self.assertEqual(fetched.id, self.user.id)

    def test_profile_endpoint_works(self):
        res = self.client.post('/api/auth/login/', {'phone': '+919000000001', 'password': 'test1234'})
        token = res.data['tokens']['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}', HTTP_X_API_KEY='mk-dev-key-2024')
        res2 = self.client.get('/api/auth/profile/')
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.data['phone'], '+919000000001')


class MultiRoleTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+919000000002', phone='+919000000002',
            first_name='Multi', last_name='Role', role='farmer'
        )

    def test_user_can_have_multiple_roles(self):
        UserRole.objects.create(user=self.user, role='farmer')
        UserRole.objects.create(user=self.user, role='dealer')
        roles = UserRole.objects.filter(user=self.user).values_list('role', flat=True)
        self.assertIn('farmer', roles)
        self.assertIn('dealer', roles)

    def test_existing_role_field_unchanged(self):
        UserRole.objects.create(user=self.user, role='dealer')
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, 'farmer')

    def test_duplicate_role_prevented(self):
        UserRole.objects.create(user=self.user, role='farmer')
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            UserRole.objects.create(user=self.user, role='farmer')

    def test_all_new_roles_valid(self):
        for role in ['fpo', 'seller', 'buyer']:
            UserRole.objects.create(user=self.user, role=role)
        self.assertEqual(UserRole.objects.filter(user=self.user).count(), 3)
