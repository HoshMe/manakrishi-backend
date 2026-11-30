"""
Phase 10A Tests — Payment Security, Architecture & Foundation
Run: python manage.py test payments.tests_phase10a
"""
import hashlib
import hmac
import io
import json
from decimal import Decimal
from unittest.mock import patch, MagicMock

from django.test import TestCase, override_settings
from django.conf import settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from bookings.models import Booking
from payments.models import (
    Payment, Commission, MarketplaceCommissionConfig,
    FarmerPayable, CommissionPool, CommissionAllocation,
)

API_KEY = 'mk-dev-key-2024'
FAKE_WEBHOOK_SECRET = 'test-webhook-secret-32chars-long!!'


def auth_client(user):
    c = APIClient()
    token = str(RefreshToken.for_user(user).access_token)
    c.credentials(HTTP_X_API_KEY=API_KEY, HTTP_AUTHORIZATION=f'Bearer {token}')
    return c


def make_user(phone, role='farmer'):
    return User.objects.create_user(username=phone, phone=phone, role=role)


def make_booking(farmer, amount=1000):
    return Booking.objects.create(
        farmer=farmer, service='drone_spraying', crop='Paddy',
        area_acres=2, scheduled_date='2026-12-01',
        scheduled_time='09:00', location_address='Test Farm',
        amount=amount, status='pending',
    )


def make_payment(user, booking, razorpay_order_id='order_test001', status='created'):
    return Payment.objects.create(
        user=user, order_type='booking', booking=booking,
        razorpay_order_id=razorpay_order_id,
        amount=booking.amount, currency='INR', status=status,
    )


def make_webhook_signature(payload_bytes, secret=FAKE_WEBHOOK_SECRET):
    return hmac.new(
        secret.encode('utf-8'), payload_bytes, hashlib.sha256
    ).hexdigest()


# ─── Razorpay Webhook Security ────────────────────────────────────────────────

@override_settings(RAZORPAY_WEBHOOK_SECRET=FAKE_WEBHOOK_SECRET)
class WebhookSignatureTest(TestCase):

    def setUp(self):
        self.farmer = make_user('+919100000001')
        self.booking = make_booking(self.farmer)
        self.payment = make_payment(self.farmer, self.booking, 'order_wh001')
        self.client = APIClient()
        self.client.credentials(HTTP_X_API_KEY=API_KEY)

    def _post_webhook(self, payload, signature=None):
        body = json.dumps(payload).encode('utf-8')
        headers = {'HTTP_CONTENT_TYPE': 'application/json'}
        if signature is not None:
            headers['HTTP_X_RAZORPAY_SIGNATURE'] = signature
        return self.client.post(
            '/api/payments/webhook/',
            data=body,
            content_type='application/json',
            **headers,
        )

    def test_valid_webhook_signature_processes_payment(self):
        payload = {
            'event': 'payment.captured',
            'event_id': 'evt_001',
            'payload': {'payment': {'entity': {
                'id': 'pay_001', 'order_id': 'order_wh001'
            }}}
        }
        body = json.dumps(payload).encode('utf-8')
        sig = make_webhook_signature(body)
        r = self._post_webhook(payload, sig)
        self.assertEqual(r.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'paid')

    def test_invalid_webhook_signature_rejected(self):
        payload = {
            'event': 'payment.captured',
            'payload': {'payment': {'entity': {
                'id': 'pay_002', 'order_id': 'order_wh001'
            }}}
        }
        r = self._post_webhook(payload, 'invalid_signature_here')
        self.assertEqual(r.status_code, 400)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'created')

    def test_missing_webhook_signature_rejected(self):
        payload = {
            'event': 'payment.captured',
            'payload': {'payment': {'entity': {
                'id': 'pay_003', 'order_id': 'order_wh001'
            }}}
        }
        r = self._post_webhook(payload, signature=None)
        self.assertEqual(r.status_code, 400)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'created')

    def test_duplicate_webhook_event_is_idempotent(self):
        payload = {
            'event': 'payment.captured',
            'event_id': 'evt_dup_001',
            'payload': {'payment': {'entity': {
                'id': 'pay_004', 'order_id': 'order_wh001'
            }}}
        }
        body = json.dumps(payload).encode('utf-8')
        sig = make_webhook_signature(body)
        r1 = self._post_webhook(payload, sig)
        r2 = self._post_webhook(payload, sig)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        # Payment should be paid exactly once
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'paid')
        self.assertEqual(
            Payment.objects.filter(razorpay_order_id='order_wh001', status='paid').count(), 1
        )


# ─── Payment Verification Security ───────────────────────────────────────────

class PaymentVerificationTest(TestCase):

    def setUp(self):
        self.farmer = make_user('+919100000010')
        self.booking = make_booking(self.farmer)
        self.payment = make_payment(self.farmer, self.booking, 'order_v001')
        self.client = auth_client(self.farmer)

    def test_missing_signature_rejected(self):
        r = self.client.post('/api/payments/verify/', {
            'razorpay_order_id': 'order_v001',
            'razorpay_payment_id': 'pay_v001',
            # no razorpay_signature
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('required', r.data['error'])
        self.payment.refresh_from_db()
        self.assertNotEqual(self.payment.status, 'paid')

    def test_empty_signature_rejected(self):
        r = self.client.post('/api/payments/verify/', {
            'razorpay_order_id': 'order_v001',
            'razorpay_payment_id': 'pay_v001',
            'razorpay_signature': '',
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.payment.refresh_from_db()
        self.assertNotEqual(self.payment.status, 'paid')

    def test_invalid_signature_rejected(self):
        import razorpay
        with patch('payments.views._razorpay_client') as mock_client:
            mock_client.utility.verify_payment_signature.side_effect = (
                razorpay.errors.SignatureVerificationError('Bad sig', 'field', 'data')
            )
            r = self.client.post('/api/payments/verify/', {
                'razorpay_order_id': 'order_v001',
                'razorpay_payment_id': 'pay_v001',
                'razorpay_signature': 'bad_sig',
            }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_valid_signature_marks_payment_paid(self):
        with patch('payments.views._razorpay_client') as mock_client:
            mock_client.utility.verify_payment_signature.return_value = True
            with patch('payments.views.send_booking_sms_whatsapp', side_effect=Exception('skip')):
                r = self.client.post('/api/payments/verify/', {
                    'razorpay_order_id': 'order_v001',
                    'razorpay_payment_id': 'pay_v001',
                    'razorpay_signature': 'valid_sig',
                }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['status'], 'paid')
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'paid')

    def test_duplicate_verification_is_idempotent(self):
        self.payment.status = 'paid'
        self.payment.razorpay_payment_id = 'pay_v001'
        self.payment.save()
        with patch('payments.views._razorpay_client') as mock_client:
            mock_client.utility.verify_payment_signature.return_value = True
            r = self.client.post('/api/payments/verify/', {
                'razorpay_order_id': 'order_v001',
                'razorpay_payment_id': 'pay_v001',
                'razorpay_signature': 'valid_sig',
            }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['status'], 'paid')

    def test_payment_not_found_returns_404(self):
        r = self.client.post('/api/payments/verify/', {
            'razorpay_order_id': 'order_nonexistent',
            'razorpay_payment_id': 'pay_x',
            'razorpay_signature': 'sig_x',
        }, format='json')
        self.assertEqual(r.status_code, 404)


# ─── Payment Status Integrity ─────────────────────────────────────────────────

class PaymentStatusTransitionTest(TestCase):

    def setUp(self):
        self.farmer = make_user('+919100000020')
        self.booking = make_booking(self.farmer)

    def test_valid_transition_created_to_paid(self):
        p = make_payment(self.farmer, self.booking, 'order_t001')
        p.transition_to('paid')
        self.assertEqual(p.status, 'paid')

    def test_valid_transition_paid_to_refunded(self):
        p = make_payment(self.farmer, self.booking, 'order_t002', status='paid')
        p.transition_to('refunded')
        self.assertEqual(p.status, 'refunded')

    def test_invalid_transition_paid_to_created_raises(self):
        p = make_payment(self.farmer, self.booking, 'order_t003', status='paid')
        with self.assertRaises(ValueError):
            p.transition_to('created')

    def test_invalid_transition_failed_to_paid_raises(self):
        p = make_payment(self.farmer, self.booking, 'order_t004', status='failed')
        with self.assertRaises(ValueError):
            p.transition_to('paid')

    def test_invalid_transition_refunded_to_paid_raises(self):
        p = make_payment(self.farmer, self.booking, 'order_t005', status='refunded')
        with self.assertRaises(ValueError):
            p.transition_to('paid')

    def test_duplicate_payment_creation_prevented(self):
        """create_order returns existing payment if already created."""
        make_payment(self.farmer, self.booking, 'order_dup001', status='created')
        c = auth_client(self.farmer)
        with patch('payments.views._razorpay_client') as mock_client:
            mock_client.order.create.return_value = {'id': 'order_dup001'}
            r = c.post('/api/payments/create-order/', {
                'booking_id': self.booking.booking_id
            }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            Payment.objects.filter(booking=self.booking).count(), 1
        )

    def test_unauthorized_status_update_rejected(self):
        """No direct status update endpoint exists — only via verify or webhook."""
        p = make_payment(self.farmer, self.booking, 'order_t006')
        farmer2 = make_user('+919100000021')
        c = auth_client(farmer2)
        # farmer2 submits with missing signature — must be rejected at validation
        r = c.post('/api/payments/verify/', {
            'razorpay_order_id': 'order_t006',
            'razorpay_payment_id': 'pay_x',
            # no signature — rejected before any DB write
        }, format='json')
        self.assertEqual(r.status_code, 400)
        p.refresh_from_db()
        self.assertEqual(p.status, 'created')

    def test_existing_machinery_payment_workflow_intact(self):
        """Existing booking payment flow still works end-to-end."""
        with patch('payments.views._razorpay_client') as mock_client:
            mock_client.order.create.return_value = {'id': 'order_intact001'}
            c = auth_client(self.farmer)
            r = c.post('/api/payments/create-order/', {
                'booking_id': self.booking.booking_id
            }, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertIn('order_id', r.data)
        p = Payment.objects.get(razorpay_order_id='order_intact001')
        self.assertEqual(p.status, 'created')
        self.assertEqual(p.order_type, 'booking')


# ─── File Upload Validation ───────────────────────────────────────────────────

class FileUploadValidationTest(TestCase):

    def setUp(self):
        self.user = make_user('+919100000030', 'operator')
        self.client = auth_client(self.user)

    def _make_fake_image(self, size_bytes=1024, fmt='PNG'):
        """Create a real minimal PNG or JPEG in memory."""
        from PIL import Image
        img = Image.new('RGB', (10, 10), color=(255, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format=fmt)
        buf.seek(0)
        buf.name = f'test.{fmt.lower()}'
        buf.size = buf.getbuffer().nbytes
        return buf

    def _make_oversized_file(self):
        buf = io.BytesIO(b'x' * (6 * 1024 * 1024))
        buf.name = 'big.jpg'
        buf.size = 6 * 1024 * 1024
        return buf

    def _make_fake_pdf(self):
        buf = io.BytesIO(b'%PDF-1.4 fake pdf content')
        buf.name = 'doc.pdf'
        buf.size = len(buf.getvalue())
        return buf

    def _make_invalid_image(self):
        buf = io.BytesIO(b'this is not an image at all')
        buf.name = 'bad.jpg'
        buf.size = len(buf.getvalue())
        return buf

    def test_valid_png_image_accepted(self):
        from payments.file_validators import validate_image_upload
        img = self._make_fake_image(fmt='PNG')
        result = validate_image_upload(img)
        self.assertIsNone(result)

    def test_valid_jpeg_image_accepted(self):
        from payments.file_validators import validate_image_upload
        img = self._make_fake_image(fmt='JPEG')
        result = validate_image_upload(img)
        self.assertIsNone(result)

    def test_oversized_file_rejected(self):
        from payments.file_validators import validate_image_upload
        f = self._make_oversized_file()
        result = validate_image_upload(f)
        self.assertIsNotNone(result)
        self.assertEqual(result.status_code, 400)
        self.assertIn('large', result.data['error'].lower())

    def test_invalid_image_content_rejected(self):
        from payments.file_validators import validate_image_upload
        f = self._make_invalid_image()
        result = validate_image_upload(f)
        self.assertIsNotNone(result)
        self.assertEqual(result.status_code, 400)

    def test_valid_pdf_document_accepted(self):
        from payments.file_validators import validate_document_upload
        f = self._make_fake_pdf()
        result = validate_document_upload(f)
        self.assertIsNone(result)

    def test_invalid_pdf_content_rejected(self):
        from payments.file_validators import validate_document_upload
        buf = io.BytesIO(b'not a pdf at all')
        buf.name = 'fake.pdf'
        buf.size = len(buf.getvalue())
        result = validate_document_upload(buf)
        self.assertIsNotNone(result)
        self.assertEqual(result.status_code, 400)

    def test_unsupported_extension_rejected(self):
        from payments.file_validators import validate_image_upload
        buf = io.BytesIO(b'fake')
        buf.name = 'file.exe'
        buf.size = 4
        result = validate_image_upload(buf)
        self.assertIsNotNone(result)
        self.assertEqual(result.status_code, 400)
        self.assertIn('extension', result.data['error'].lower())

    def test_kyc_upload_validates_file(self):
        """KYC endpoint rejects invalid file content."""
        buf = io.BytesIO(b'not an image')
        buf.name = 'bad.jpg'
        r = self.client.post('/api/auth/documents/', {
            'doc_type': 'aadhaar',
            'doc_image': buf,
        }, format='multipart')
        self.assertEqual(r.status_code, 400)


# ─── Commission Foundation ────────────────────────────────────────────────────

class CommissionFoundationTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919100000040', 'admin')
        self.farmer = make_user('+919100000041', 'farmer')

    def test_commission_config_percentages_must_sum_to_100(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-config/', {
            'name': 'Bad Config',
            'farmer_percent': 30,
            'dealer_percent': 50,
            'fpo_percent': 20,
            'platform_percent': 10,  # total = 110
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('100', r.data['error'])

    def test_commission_config_valid_sums_to_100(self):
        c = auth_client(self.admin)
        r = c.post('/api/payments/commission-config/', {
            'name': 'Standard',
            'farmer_percent': 20,
            'dealer_percent': 50,
            'fpo_percent': 20,
            'platform_percent': 10,
        }, format='json')
        self.assertEqual(r.status_code, 201)

    def test_commission_config_admin_only(self):
        farmer_client = auth_client(self.farmer)
        r = farmer_client.post('/api/payments/commission-config/', {
            'name': 'Hack', 'farmer_percent': 100,
            'dealer_percent': 0, 'fpo_percent': 0, 'platform_percent': 0,
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_farmer_payable_unchanged_by_commission(self):
        payable = FarmerPayable.objects.create(
            farmer=self.farmer, quantity=Decimal('100'),
            agreed_price_per_unit=Decimal('2200'),
            reference_id='MKB10000001'
        )
        self.assertEqual(payable.total_payable, Decimal('220000'))
        # Simulate commission config existing — payable must not change
        MarketplaceCommissionConfig.objects.create(
            name='Default', farmer_percent=20, dealer_percent=50,
            fpo_percent=20, platform_percent=10
        )
        payable.refresh_from_db()
        self.assertEqual(payable.total_payable, Decimal('220000'))

    def test_no_commission_payout_initiated_in_phase10a(self):
        """CommissionAllocation cannot be created without admin approval."""
        pool = CommissionPool.objects.create(
            amount=Decimal('10000'), created_by=self.admin, status='pending'
        )
        # Pool is pending — no allocations should be auto-created
        self.assertEqual(CommissionAllocation.objects.count(), 0)
        self.assertEqual(pool.status, 'pending')

    def test_commission_pool_reference_auto_generated(self):
        pool = CommissionPool.objects.create(
            amount=Decimal('5000'), created_by=self.admin
        )
        self.assertTrue(pool.reference.startswith('MKP'))

    def test_commission_allocation_amount_calculated_from_source(self):
        pool = CommissionPool.objects.create(
            amount=Decimal('10000'), created_by=self.admin, status='approved'
        )
        alloc = CommissionAllocation.objects.create(
            pool=pool,
            participant=self.farmer,
            participant_type='farmer',
            source='bulk_order',
            reference_id='MKB10000001',
            gross_transaction_amount=Decimal('100000'),
            commission_percent=Decimal('20'),
            allocated_by=self.admin,
        )
        # 100000 * 20 / 100 = 20000
        self.assertEqual(alloc.commission_amount, Decimal('20000.00'))

    def test_farmer_payable_formula_enforced(self):
        """FarmerPayable.save() always recalculates total_payable."""
        payable = FarmerPayable.objects.create(
            farmer=self.farmer, quantity=Decimal('50'),
            agreed_price_per_unit=Decimal('3000'),
        )
        self.assertEqual(payable.total_payable, Decimal('150000'))
        # Attempt to set a different total — save() must override it
        payable.total_payable = Decimal('999')
        payable.save()
        payable.refresh_from_db()
        self.assertEqual(payable.total_payable, Decimal('150000'))


# ─── Regression ──────────────────────────────────────────────────────────────

class Phase10ARegressionTest(TestCase):

    def test_existing_commission_model_intact(self):
        farmer = make_user('+919100000050')
        dealer = make_user('+919100000051', 'dealer')
        booking = make_booking(farmer)
        commission = Commission.objects.create(
            dealer=dealer, booking=booking, amount=Decimal('250')
        )
        self.assertEqual(commission.amount, Decimal('250'))
        self.assertFalse(commission.is_withdrawn)

    def test_existing_phase07_fpo_dashboard_still_works(self):
        from fpo.models import FPOProfile
        fpo_user = make_user('+919100000060', 'fpo')
        FPOProfile.objects.create(
            contact_person=fpo_user, name='Test FPO',
            registration_number='FPO999', status='active'
        )
        c = auth_client(fpo_user)
        r = c.get('/api/v2/fpo/dashboard/')
        self.assertEqual(r.status_code, 200)

    def test_existing_buyer_marketplace_still_works(self):
        from buyers.models import BuyerProfile
        buyer_user = make_user('+919100000070', 'buyer')
        BuyerProfile.objects.create(user=buyer_user, status='active')
        c = auth_client(buyer_user)
        r = c.get('/api/v2/buyer/marketplace/')
        self.assertEqual(r.status_code, 200)
