"""
Phase 03 Tests — Authentication, Registration & Role Management
Run: python manage.py test accounts.tests_phase03
"""
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from datetime import timedelta

from accounts.models import User, OTP, LoginAttempt
from accounts.registration import (
    FarmerProfile, DealerProfile, SellerProfile, OperatorProfile,
    RegistrationDocument, RoleApplication, RegistrationStatus,
)
from payments.models import UserRole

API_KEY = 'mk-dev-key-2024'


def auth_client(user):
    from rest_framework_simplejwt.tokens import RefreshToken
    c = APIClient()
    c.credentials(HTTP_X_API_KEY=API_KEY, HTTP_AUTHORIZATION=f'Bearer {str(RefreshToken.for_user(user).access_token)}')
    return c


def anon_client():
    c = APIClient()
    c.credentials(HTTP_X_API_KEY=API_KEY)
    return c


class OTPEnhancementTest(TestCase):
    def setUp(self):
        self.client = anon_client()
        self.phone = '+919876543210'

    def test_send_otp_creates_record(self):
        r = self.client.post('/api/v2/auth/send-otp/', {'phone': self.phone})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(OTP.objects.filter(phone=self.phone, is_used=False).exists())

    def test_send_otp_invalidates_previous(self):
        self.client.post('/api/v2/auth/send-otp/', {'phone': self.phone})
        self.client.post('/api/v2/auth/send-otp/', {'phone': self.phone})
        # Only 1 unused OTP should exist
        self.assertEqual(OTP.objects.filter(phone=self.phone, is_used=False).count(), 1)

    def test_otp_resend_rate_limit(self):
        for _ in range(5):
            self.client.post('/api/v2/auth/send-otp/', {'phone': self.phone})
        r = self.client.post('/api/v2/auth/send-otp/', {'phone': self.phone})
        self.assertEqual(r.status_code, 429)

    def test_expired_otp_rejected(self):
        user = User.objects.create_user(username=self.phone, phone=self.phone, role='farmer')
        otp = OTP.objects.create(
            phone=self.phone, otp='123456',
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        r = self.client.post('/api/v2/auth/login/otp/', {'phone': self.phone, 'otp': '123456'})
        self.assertEqual(r.status_code, 400)

    def test_used_otp_rejected(self):
        user = User.objects.create_user(username=self.phone, phone=self.phone, role='farmer')
        otp = OTP.objects.create(
            phone=self.phone, otp='654321',
            expires_at=timezone.now() + timedelta(minutes=5),
            is_used=True
        )
        r = self.client.post('/api/v2/auth/login/otp/', {'phone': self.phone, 'otp': '654321'})
        self.assertEqual(r.status_code, 400)

    def test_valid_otp_login_returns_tokens_and_roles(self):
        user = User.objects.create_user(username=self.phone, phone=self.phone, role='farmer')
        UserRole.objects.create(user=user, role='farmer', status='approved', is_active=True)
        otp = OTP.objects.create(
            phone=self.phone, otp='111222',
            expires_at=timezone.now() + timedelta(minutes=5)
        )
        r = self.client.post('/api/v2/auth/login/otp/', {'phone': self.phone, 'otp': '111222'})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn('tokens', data)
        self.assertIn('active_roles', data['user'])
        self.assertIn('farmer', data['user']['active_roles'])

    def test_deactivated_account_blocked(self):
        user = User.objects.create_user(username=self.phone, phone=self.phone, role='farmer', is_active=False)
        otp = OTP.objects.create(
            phone=self.phone, otp='999888',
            expires_at=timezone.now() + timedelta(minutes=5)
        )
        r = self.client.post('/api/v2/auth/login/otp/', {'phone': self.phone, 'otp': '999888'})
        self.assertEqual(r.status_code, 403)


class MultiRoleTest(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username='+911111111111', phone='+911111111111', role='farmer'
        )
        self.admin = User.objects.create_user(
            username='+910000000000', phone='+910000000000', role='admin', is_superuser=True
        )
        self.farmer_client = auth_client(self.farmer)
        self.admin_client = auth_client(self.admin)

    def test_my_roles_returns_primary_role(self):
        r = self.farmer_client.get('/api/v2/auth/roles/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['primary_role'], 'farmer')

    def test_apply_for_allowed_role(self):
        r = self.farmer_client.post('/api/v2/auth/roles/apply/', {'role': 'dealer', 'motivation': 'I want to expand'})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(RoleApplication.objects.filter(user=self.farmer, requested_role='dealer').exists())

    def test_cannot_apply_for_admin_role(self):
        r = self.farmer_client.post('/api/v2/auth/roles/apply/', {'role': 'admin'})
        self.assertEqual(r.status_code, 400)

    def test_cannot_apply_for_manager_role(self):
        r = self.farmer_client.post('/api/v2/auth/roles/apply/', {'role': 'manager'})
        self.assertEqual(r.status_code, 400)

    def test_cannot_apply_for_same_primary_role(self):
        r = self.farmer_client.post('/api/v2/auth/roles/apply/', {'role': 'farmer'})
        self.assertEqual(r.status_code, 400)

    def test_admin_approves_role_application(self):
        app = RoleApplication.objects.create(
            user=self.farmer, requested_role='dealer',
            status=RegistrationStatus.SUBMITTED
        )
        r = self.admin_client.post('/api/v2/auth/admin/roles/applications/', {
            'id': app.id, 'action': 'approve', 'remarks': 'Looks good'
        })
        self.assertEqual(r.status_code, 200)
        app.refresh_from_db()
        self.assertEqual(app.status, RegistrationStatus.APPROVED)
        role_obj = UserRole.objects.get(user=self.farmer, role='dealer')
        self.assertTrue(role_obj.is_active)
        self.assertEqual(role_obj.status, 'approved')

    def test_admin_rejects_role_application(self):
        app = RoleApplication.objects.create(
            user=self.farmer, requested_role='seller',
            status=RegistrationStatus.SUBMITTED
        )
        r = self.admin_client.post('/api/v2/auth/admin/roles/applications/', {
            'id': app.id, 'action': 'reject', 'rejection_reason': 'Incomplete info'
        })
        self.assertEqual(r.status_code, 200)
        app.refresh_from_db()
        self.assertEqual(app.status, RegistrationStatus.REJECTED)

    def test_pending_role_not_in_active_roles(self):
        UserRole.objects.create(user=self.farmer, role='dealer', status='pending', is_active=False)
        r = self.farmer_client.get('/api/v2/auth/roles/')
        active = r.json()['active_roles']
        self.assertNotIn('dealer', active)

    def test_rejected_role_not_in_active_roles(self):
        UserRole.objects.create(user=self.farmer, role='seller', status='rejected', is_active=False)
        r = self.farmer_client.get('/api/v2/auth/roles/')
        active = r.json()['active_roles']
        self.assertNotIn('seller', active)

    def test_approved_role_in_active_roles(self):
        UserRole.objects.create(user=self.farmer, role='buyer', status='approved', is_active=True)
        r = self.farmer_client.get('/api/v2/auth/roles/')
        active = r.json()['active_roles']
        self.assertIn('buyer', active)

    def test_admin_suspend_role(self):
        UserRole.objects.create(user=self.farmer, role='dealer', status='approved', is_active=True)
        r = self.admin_client.post('/api/v2/auth/admin/roles/suspend/', {
            'user_id': self.farmer.id, 'role': 'dealer', 'action': 'suspend', 'remarks': 'Violation'
        })
        self.assertEqual(r.status_code, 200)
        role_obj = UserRole.objects.get(user=self.farmer, role='dealer')
        self.assertFalse(role_obj.is_active)
        self.assertEqual(role_obj.status, 'suspended')

    def test_non_admin_cannot_access_admin_endpoints(self):
        r = self.farmer_client.get('/api/v2/auth/admin/registrations/')
        self.assertEqual(r.status_code, 403)


class FarmerRegistrationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+912222222222', phone='+912222222222', role='farmer'
        )
        self.client = auth_client(self.user)

    def test_get_creates_empty_profile(self):
        r = self.client.get('/api/v2/auth/register/farmer/')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(FarmerProfile.objects.filter(user=self.user).exists())

    def test_patch_updates_profile(self):
        r = self.client.patch('/api/v2/auth/register/farmer/', {
            'father_name': 'Ramaiah', 'land_area_acres': '5.5',
            'land_ownership': 'owned', 'full_address': 'Village Road, Nalgonda'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        p = FarmerProfile.objects.get(user=self.user)
        self.assertEqual(p.father_name, 'Ramaiah')
        self.assertEqual(str(p.land_area_acres), '5.50')

    def test_submit_changes_status(self):
        r = self.client.post('/api/v2/auth/register/farmer/', {
            'father_name': 'Ramaiah', 'submit': True
        }, format='json')
        self.assertEqual(r.status_code, 200)
        p = FarmerProfile.objects.get(user=self.user)
        self.assertEqual(p.status, RegistrationStatus.SUBMITTED)


class DealerRegistrationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+913333333333', phone='+913333333333', role='dealer'
        )
        self.client = auth_client(self.user)

    def test_dealer_registration_submit(self):
        r = self.client.post('/api/v2/auth/register/dealer/', {
            'business_name': 'Ravi Agro Traders',
            'business_type': 'retail', 'submit': True
        }, format='json')
        self.assertEqual(r.status_code, 200)
        p = DealerProfile.objects.get(user=self.user)
        self.assertEqual(p.business_name, 'Ravi Agro Traders')
        self.assertEqual(p.status, RegistrationStatus.SUBMITTED)


class SellerRegistrationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+914444444444', phone='+914444444444', role='farmer'
        )
        self.client = auth_client(self.user)

    def test_seller_registration_submit(self):
        r = self.client.post('/api/v2/auth/register/seller/', {
            'seller_type': 'organization', 'business_name': 'Green Inputs Ltd',
            'gst_number': '36AABCG1234A1Z5', 'submit': True
        }, format='json')
        self.assertEqual(r.status_code, 200)
        p = SellerProfile.objects.get(user=self.user)
        self.assertEqual(p.seller_type, 'organization')
        self.assertEqual(p.status, RegistrationStatus.SUBMITTED)


class OperatorRegistrationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+915555555555', phone='+915555555555', role='operator'
        )
        self.client = auth_client(self.user)

    def test_operator_registration_submit(self):
        r = self.client.post('/api/v2/auth/register/operator/', {
            'experience_years': 3, 'has_license': True,
            'license_number': 'DL123456', 'submit': True
        }, format='json')
        self.assertEqual(r.status_code, 200)
        p = OperatorProfile.objects.get(user=self.user)
        self.assertEqual(p.experience_years, 3)
        self.assertEqual(p.status, RegistrationStatus.SUBMITTED)


class DocumentVerificationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+916666666666', phone='+916666666666', role='farmer'
        )
        self.admin = User.objects.create_user(
            username='+910000000001', phone='+910000000001', role='admin', is_superuser=True
        )
        self.user_client = auth_client(self.user)
        self.admin_client = auth_client(self.admin)

    def test_list_documents_empty(self):
        r = self.user_client.get('/api/v2/auth/documents/?role=farmer')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])

    def test_admin_review_document_approve(self):
        doc = RegistrationDocument.objects.create(
            user=self.user, role='farmer', doc_type='aadhaar',
            doc_number='1234', doc_file='test.jpg', status='pending'
        )
        r = self.admin_client.post('/api/v2/auth/documents/review/', {
            'doc_id': doc.id, 'action': 'approve', 'remarks': 'Clear copy'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        doc.refresh_from_db()
        self.assertEqual(doc.status, 'approved')

    def test_admin_review_document_reject(self):
        doc = RegistrationDocument.objects.create(
            user=self.user, role='farmer', doc_type='pan',
            doc_number='ABCDE1234F', doc_file='test.jpg', status='pending'
        )
        r = self.admin_client.post('/api/v2/auth/documents/review/', {
            'doc_id': doc.id, 'action': 'reject', 'rejection_reason': 'Blurry image'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        doc.refresh_from_db()
        self.assertEqual(doc.status, 'rejected')
        self.assertEqual(doc.rejection_reason, 'Blurry image')

    def test_non_admin_cannot_review_documents(self):
        doc = RegistrationDocument.objects.create(
            user=self.user, role='farmer', doc_type='aadhaar',
            doc_file='test.jpg', status='pending'
        )
        r = self.user_client.post('/api/v2/auth/documents/review/', {
            'doc_id': doc.id, 'action': 'approve'
        }, format='json')
        self.assertEqual(r.status_code, 403)


class AdminApprovalTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+917777777777', phone='+917777777777', role='farmer'
        )
        self.admin = User.objects.create_user(
            username='+910000000002', phone='+910000000002', role='admin', is_superuser=True
        )
        self.admin_client = auth_client(self.admin)
        self.user_client = auth_client(self.user)

    def test_admin_list_registrations(self):
        FarmerProfile.objects.create(user=self.user, status='submitted', submitted_at=timezone.now())
        r = self.admin_client.get('/api/v2/auth/admin/registrations/?role=farmer&status=submitted')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['role'], 'farmer')

    def test_admin_approve_farmer_registration(self):
        profile = FarmerProfile.objects.create(
            user=self.user, status='submitted', submitted_at=timezone.now()
        )
        r = self.admin_client.post('/api/v2/auth/admin/registrations/approve/', {
            'role': 'farmer', 'profile_id': profile.id,
            'action': 'approve', 'remarks': 'All documents verified'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        profile.refresh_from_db()
        self.assertEqual(profile.status, RegistrationStatus.APPROVED)
        # UserRole should be created and active
        role_obj = UserRole.objects.get(user=self.user, role='farmer')
        self.assertTrue(role_obj.is_active)
        self.assertEqual(role_obj.status, 'approved')

    def test_admin_reject_farmer_registration(self):
        profile = FarmerProfile.objects.create(
            user=self.user, status='submitted', submitted_at=timezone.now()
        )
        r = self.admin_client.post('/api/v2/auth/admin/registrations/approve/', {
            'role': 'farmer', 'profile_id': profile.id,
            'action': 'reject', 'rejection_reason': 'Invalid documents'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        profile.refresh_from_db()
        self.assertEqual(profile.status, RegistrationStatus.REJECTED)

    def test_admin_request_correction(self):
        profile = FarmerProfile.objects.create(
            user=self.user, status='submitted', submitted_at=timezone.now()
        )
        r = self.admin_client.post('/api/v2/auth/admin/registrations/approve/', {
            'role': 'farmer', 'profile_id': profile.id,
            'action': 'request_correction', 'remarks': 'Please upload clearer Aadhaar'
        }, format='json')
        self.assertEqual(r.status_code, 200)
        profile.refresh_from_db()
        self.assertEqual(profile.status, RegistrationStatus.CORRECTION_REQUIRED)

    def test_user_cannot_change_verification_status(self):
        """Users must not be able to approve their own registration."""
        profile = FarmerProfile.objects.create(
            user=self.user, status='submitted', submitted_at=timezone.now()
        )
        r = self.user_client.post('/api/v2/auth/admin/registrations/approve/', {
            'role': 'farmer', 'profile_id': profile.id, 'action': 'approve'
        }, format='json')
        self.assertEqual(r.status_code, 403)


class ProfileSummaryTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+918888888888', phone='+918888888888', role='farmer'
        )
        self.client = auth_client(self.user)

    def test_my_profiles_returns_all_role_profiles(self):
        FarmerProfile.objects.create(user=self.user, status='approved')
        SellerProfile.objects.create(user=self.user, status='submitted')
        r = self.client.get('/api/v2/auth/profiles/')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn('farmer', data['profiles'])
        self.assertIn('seller', data['profiles'])
        self.assertEqual(data['profiles']['farmer']['status'], 'approved')

    def test_existing_apis_still_work(self):
        """Regression: existing /api/auth/ endpoints must still respond."""
        c = anon_client()
        r = c.post('/api/auth/send-otp/', {'phone': '+910000099999'})
        self.assertIn(r.status_code, [200, 429, 503])  # 503=SMS not configured, 429=throttled
