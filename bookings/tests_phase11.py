"""
Phase 11 Tests — Machinery Rental Integration
Run: python manage.py test bookings.tests_phase11 --keepdb
"""
import io
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken
from PIL import Image

from accounts.models import User, Machine, MachinePhoto, MachineBlockedDate
from bookings.models import Booking

API_KEY = 'mk-dev-key-2024'


def auth_client(user):
    c = APIClient()
    token = str(RefreshToken.for_user(user).access_token)
    c.credentials(HTTP_X_API_KEY=API_KEY, HTTP_AUTHORIZATION=f'Bearer {token}')
    return c


def make_user(phone, role='farmer', verified=False, district='Hyderabad', state='Telangana'):
    u = User.objects.create_user(
        username=phone, phone=phone, role=role,
        district=district, state=state,
        is_verified=verified,
    )
    return u


def make_machine(operator, machine_type='drone', active=True, district='Hyderabad', state='Telangana', rental_price=None):
    return Machine.objects.create(
        operator=operator,
        machine_type=machine_type,
        brand='TestBrand',
        model_name='Model X',
        rental_price=rental_price,
        pricing_unit='per_acre',
        operating_district=district,
        operating_state=state,
        is_active=active,
        availability_status='available',
    )


def make_booking(farmer, operator, machine=None, status='pending', scheduled_date=None,
                 rental_start=None, rental_end=None):
    return Booking.objects.create(
        farmer=farmer,
        operator=operator,
        machine=machine,
        service='drone_spraying',
        crop='Paddy',
        area_acres=2,
        scheduled_date=scheduled_date or date.today() + timedelta(days=1),
        scheduled_time='09:00',
        location_address='Test Farm',
        status=status,
        amount=1200,
        rental_start=rental_start,
        rental_end=rental_end,
    )


def make_png():
    img = Image.new('RGB', (10, 10), color=(0, 255, 0))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    buf.name = 'test.png'
    return buf


# ─── Machine Registration ─────────────────────────────────────────────────────

class MachineRegistrationTest(TestCase):

    def setUp(self):
        self.operator = make_user('+919300000001', 'operator', verified=True)
        self.operator_unverified = make_user('+919300000002', 'operator', verified=False)
        self.farmer = make_user('+919300000003', 'farmer')

    def test_verified_operator_can_register_machine(self):
        c = auth_client(self.operator)
        r = c.post('/api/bookings/operator/machines/', {
            'machine_type': 'drone',
            'brand': 'DJI',
            'model_name': 'Agras T30',
            'rental_price': '600',
            'pricing_unit': 'per_acre',
            'operating_district': 'Hyderabad',
            'operating_state': 'Telangana',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['brand'], 'DJI')
        self.assertEqual(r.data['machine_type'], 'drone')

    def test_unverified_operator_cannot_register_machine(self):
        c = auth_client(self.operator_unverified)
        r = c.post('/api/bookings/operator/machines/', {
            'machine_type': 'drone',
        }, format='json')
        self.assertEqual(r.status_code, 403)
        self.assertIn('verified', r.data['error'].lower())

    def test_farmer_cannot_register_machine(self):
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/operator/machines/', {
            'machine_type': 'drone',
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_invalid_machine_type_rejected(self):
        c = auth_client(self.operator)
        r = c.post('/api/bookings/operator/machines/', {
            'machine_type': 'spaceship',
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_operator_can_register_multiple_machines(self):
        c = auth_client(self.operator)
        for mtype in ['drone', 'tractor', 'harvester']:
            r = c.post('/api/bookings/operator/machines/', {
                'machine_type': mtype,
            }, format='json')
            self.assertEqual(r.status_code, 201)
        self.assertEqual(Machine.objects.filter(operator=self.operator).count(), 3)

    def test_operator_can_update_own_machine(self):
        machine = make_machine(self.operator)
        c = auth_client(self.operator)
        r = c.patch(f'/api/bookings/operator/machines/{machine.id}/', {
            'brand': 'Updated Brand',
            'rental_price': '750',
        }, format='json')
        self.assertEqual(r.status_code, 200)
        machine.refresh_from_db()
        self.assertEqual(machine.brand, 'Updated Brand')

    def test_operator_cannot_update_another_operators_machine(self):
        other_op = make_user('+919300000010', 'operator', verified=True)
        machine = make_machine(other_op)
        c = auth_client(self.operator)
        r = c.patch(f'/api/bookings/operator/machines/{machine.id}/', {
            'brand': 'Hacked',
        }, format='json')
        self.assertEqual(r.status_code, 404)

    def test_operator_can_deactivate_own_machine(self):
        machine = make_machine(self.operator)
        c = auth_client(self.operator)
        r = c.delete(f'/api/bookings/operator/machines/{machine.id}/', format='json')
        self.assertEqual(r.status_code, 200)
        machine.refresh_from_db()
        self.assertFalse(machine.is_active)

    def test_operator_lists_own_machines(self):
        make_machine(self.operator)
        make_machine(self.operator, machine_type='tractor')
        other_op = make_user('+919300000011', 'operator', verified=True)
        make_machine(other_op)
        c = auth_client(self.operator)
        r = c.get('/api/bookings/operator/machines/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data), 2)


# ─── Machine Photos ───────────────────────────────────────────────────────────

class MachinePhotoTest(TestCase):

    def setUp(self):
        self.operator = make_user('+919300000020', 'operator', verified=True)
        self.machine = make_machine(self.operator)

    def test_operator_can_upload_photo(self):
        c = auth_client(self.operator)
        r = c.post(
            f'/api/bookings/operator/machines/{self.machine.id}/photos/',
            {'photo': make_png(), 'caption': 'Front view', 'is_primary': 'true'},
            format='multipart',
        )
        self.assertEqual(r.status_code, 201)
        self.assertTrue(MachinePhoto.objects.filter(machine=self.machine).exists())

    def test_other_operator_cannot_upload_to_machine(self):
        other = make_user('+919300000021', 'operator', verified=True)
        c = auth_client(other)
        r = c.post(
            f'/api/bookings/operator/machines/{self.machine.id}/photos/',
            {'photo': make_png()},
            format='multipart',
        )
        self.assertEqual(r.status_code, 404)

    def test_operator_can_delete_photo(self):
        photo = MachinePhoto.objects.create(machine=self.machine, photo='test.jpg')
        c = auth_client(self.operator)
        r = c.delete(
            f'/api/bookings/operator/machines/{self.machine.id}/photos/',
            {'photo_id': photo.id},
            format='json',
        )
        self.assertEqual(r.status_code, 200)
        self.assertFalse(MachinePhoto.objects.filter(id=photo.id).exists())


# ─── Blocked Dates ────────────────────────────────────────────────────────────

class MachineBlockedDateTest(TestCase):

    def setUp(self):
        self.operator = make_user('+919300000030', 'operator', verified=True)
        self.machine = make_machine(self.operator)

    def test_operator_can_block_date(self):
        c = auth_client(self.operator)
        r = c.post(
            f'/api/bookings/operator/machines/{self.machine.id}/blocked-dates/',
            {'blocked_date': '2027-01-15', 'reason': 'Maintenance'},
            format='json',
        )
        self.assertEqual(r.status_code, 201)
        self.assertTrue(MachineBlockedDate.objects.filter(machine=self.machine, blocked_date='2027-01-15').exists())

    def test_operator_can_unblock_date(self):
        MachineBlockedDate.objects.create(machine=self.machine, blocked_date='2027-01-15')
        c = auth_client(self.operator)
        r = c.delete(
            f'/api/bookings/operator/machines/{self.machine.id}/blocked-dates/',
            {'blocked_date': '2027-01-15'},
            format='json',
        )
        self.assertEqual(r.status_code, 200)
        self.assertFalse(MachineBlockedDate.objects.filter(machine=self.machine, blocked_date='2027-01-15').exists())

    def test_other_operator_cannot_block_date(self):
        other = make_user('+919300000031', 'operator', verified=True)
        c = auth_client(other)
        r = c.post(
            f'/api/bookings/operator/machines/{self.machine.id}/blocked-dates/',
            {'blocked_date': '2027-01-20'},
            format='json',
        )
        self.assertEqual(r.status_code, 404)


# ─── Machine Marketplace ──────────────────────────────────────────────────────

class MachineMarketplaceTest(TestCase):

    def setUp(self):
        self.farmer = make_user('+919300000040', 'farmer', district='Hyderabad')
        self.operator = make_user('+919300000041', 'operator', verified=True, district='Hyderabad')
        self.machine = make_machine(self.operator, district='Hyderabad')

    def test_farmer_can_browse_machines(self):
        c = auth_client(self.farmer)
        r = c.get('/api/bookings/machines/marketplace/')
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.data['results']), 1)

    def test_inactive_machine_excluded(self):
        make_machine(self.operator, active=False, district='Hyderabad')
        c = auth_client(self.farmer)
        r = c.get('/api/bookings/machines/marketplace/')
        ids = [m['id'] for m in r.data['results']]
        inactive = Machine.objects.filter(is_active=False).first()
        self.assertNotIn(inactive.id, ids)

    def test_unavailable_machine_excluded(self):
        self.machine.availability_status = 'unavailable'
        self.machine.save()
        c = auth_client(self.farmer)
        r = c.get('/api/bookings/machines/marketplace/')
        ids = [m['id'] for m in r.data['results']]
        self.assertNotIn(self.machine.id, ids)

    def test_filter_by_machine_type(self):
        make_machine(self.operator, machine_type='tractor', district='Hyderabad')
        c = auth_client(self.farmer)
        r = c.get('/api/bookings/machines/marketplace/?machine_type=tractor')
        self.assertEqual(r.status_code, 200)
        for m in r.data['results']:
            self.assertEqual(m['machine_type'], 'tractor')

    def test_filter_by_district(self):
        other_op = make_user('+919300000042', 'operator', verified=True, district='Mumbai')
        make_machine(other_op, district='Mumbai')
        c = auth_client(self.farmer)
        r = c.get('/api/bookings/machines/marketplace/?district=Hyderabad')
        for m in r.data['results']:
            self.assertEqual(m['operator_district'].lower(), 'hyderabad')

    def test_blocked_date_excludes_machine(self):
        check_date = date.today() + timedelta(days=5)
        MachineBlockedDate.objects.create(machine=self.machine, blocked_date=check_date)
        c = auth_client(self.farmer)
        r = c.get(f'/api/bookings/machines/marketplace/?date={check_date.isoformat()}')
        ids = [m['id'] for m in r.data['results']]
        self.assertNotIn(self.machine.id, ids)

    def test_machine_detail_view(self):
        c = auth_client(self.farmer)
        r = c.get(f'/api/bookings/machines/{self.machine.id}/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['id'], self.machine.id)
        self.assertIn('upcoming_bookings', r.data)

    def test_machine_availability_view(self):
        check_date = date.today() + timedelta(days=3)
        MachineBlockedDate.objects.create(machine=self.machine, blocked_date=check_date)
        c = auth_client(self.farmer)
        r = c.get(f'/api/bookings/machines/{self.machine.id}/availability/')
        self.assertEqual(r.status_code, 200)
        self.assertIn(str(check_date), r.data['blocked_dates'])

    def test_unverified_operator_machine_excluded(self):
        unverified_op = make_user('+919300000043', 'operator', verified=False, district='Hyderabad')
        make_machine(unverified_op, district='Hyderabad')
        c = auth_client(self.farmer)
        r = c.get('/api/bookings/machines/marketplace/')
        operator_ids = [m['operator_phone'] for m in r.data['results']]
        self.assertNotIn(unverified_op.phone, operator_ids)


# ─── Machine Booking Workflow ─────────────────────────────────────────────────

class MachineBookingWorkflowTest(TestCase):

    def setUp(self):
        self.farmer = make_user('+919300000050', 'farmer')
        self.operator = make_user('+919300000051', 'operator', verified=True)
        self.machine = make_machine(self.operator)
        self.tomorrow = date.today() + timedelta(days=1)
        self.rental_start = timezone.now() + timedelta(days=1)
        self.rental_end = self.rental_start + timedelta(hours=4)

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_farmer_can_book_machine(self, mock_notif):
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            'crop': 'Paddy',
            'area_acres': '2',
            'scheduled_date': str(self.tomorrow),
            'scheduled_time': '09:00',
            'location_address': 'Test Farm',
            'rental_start': self.rental_start.isoformat(),
            'rental_end': self.rental_end.isoformat(),
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['status'], 'pending')
        self.assertEqual(r.data['machine'], self.machine.id)

    def test_booking_inactive_machine_rejected(self):
        self.machine.is_active = False
        self.machine.save()
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            'crop': 'Paddy',
            'area_acres': '2',
            'scheduled_date': str(self.tomorrow),
            'scheduled_time': '09:00',
            'location_address': 'Test Farm',
        }, format='json')
        self.assertEqual(r.status_code, 404)

    def test_booking_unavailable_machine_rejected(self):
        self.machine.availability_status = 'unavailable'
        self.machine.save()
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            'crop': 'Paddy',
            'area_acres': '2',
            'scheduled_date': str(self.tomorrow),
            'scheduled_time': '09:00',
            'location_address': 'Test Farm',
        }, format='json')
        self.assertEqual(r.status_code, 400)

    def test_booking_blocked_date_rejected(self):
        MachineBlockedDate.objects.create(machine=self.machine, blocked_date=self.tomorrow)
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            'crop': 'Paddy',
            'area_acres': '2',
            'scheduled_date': str(self.tomorrow),
            'scheduled_time': '09:00',
            'location_address': 'Test Farm',
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('not available', r.data['error'].lower())

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_operator_can_accept_machine_booking(self, mock_notif):
        booking = make_booking(
            self.farmer, self.operator, machine=self.machine,
            rental_start=self.rental_start, rental_end=self.rental_end,
        )
        c = auth_client(self.operator)
        r = c.post('/api/bookings/machine-booking/accept/', {
            'booking_id': booking.booking_id,
        }, format='json')
        self.assertEqual(r.status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.status, 'confirmed')

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_operator_can_confirm_handover(self, mock_notif):
        booking = make_booking(
            self.farmer, self.operator, machine=self.machine, status='confirmed',
        )
        c = auth_client(self.operator)
        r = c.post('/api/bookings/machine-booking/handover/', {
            'booking_id': booking.booking_id,
            'notes': 'Machine handed over in good condition',
        }, format='json')
        self.assertEqual(r.status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.status, 'in_progress')
        self.assertIsNotNone(booking.handover_at)
        self.assertEqual(booking.handover_by, self.operator)

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_operator_can_confirm_return(self, mock_notif):
        booking = make_booking(
            self.farmer, self.operator, machine=self.machine, status='in_progress',
        )
        c = auth_client(self.operator)
        r = c.post('/api/bookings/machine-booking/return/', {
            'booking_id': booking.booking_id,
        }, format='json')
        self.assertEqual(r.status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.status, 'completed')
        self.assertIsNotNone(booking.returned_at)
        self.assertIsNotNone(booking.completed_at)

    def test_farmer_cannot_confirm_handover(self):
        booking = make_booking(
            self.farmer, self.operator, machine=self.machine, status='confirmed',
        )
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/machine-booking/handover/', {
            'booking_id': booking.booking_id,
        }, format='json')
        self.assertEqual(r.status_code, 403)

    def test_farmer_cannot_confirm_return(self):
        booking = make_booking(
            self.farmer, self.operator, machine=self.machine, status='in_progress',
        )
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/machine-booking/return/', {
            'booking_id': booking.booking_id,
        }, format='json')
        self.assertEqual(r.status_code, 403)

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_return_releases_machine_availability(self, mock_notif):
        self.machine.availability_status = 'booked'
        self.machine.save()
        booking = make_booking(
            self.farmer, self.operator, machine=self.machine, status='in_progress',
        )
        c = auth_client(self.operator)
        c.post('/api/bookings/machine-booking/return/', {
            'booking_id': booking.booking_id,
        }, format='json')
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.availability_status, 'available')

    def test_booking_missing_required_fields_rejected(self):
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            # missing crop, area_acres, scheduled_date, scheduled_time, location_address
        }, format='json')
        self.assertEqual(r.status_code, 400)


# ─── Overlap Prevention ───────────────────────────────────────────────────────

class BookingOverlapPreventionTest(TestCase):

    def setUp(self):
        self.farmer1 = make_user('+919300000060', 'farmer')
        self.farmer2 = make_user('+919300000061', 'farmer')
        self.operator = make_user('+919300000062', 'operator', verified=True)
        self.machine = make_machine(self.operator)
        self.base_start = timezone.now() + timedelta(days=2)
        self.base_end = self.base_start + timedelta(hours=4)

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_overlapping_booking_rejected(self, mock_notif):
        # First booking accepted
        booking1 = make_booking(
            self.farmer1, self.operator, machine=self.machine,
            status='confirmed',
            rental_start=self.base_start,
            rental_end=self.base_end,
        )
        # Second booking overlaps
        c = auth_client(self.farmer2)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            'crop': 'Cotton',
            'area_acres': '1',
            'scheduled_date': str(self.base_start.date()),
            'scheduled_time': '10:00',
            'location_address': 'Farm 2',
            'rental_start': (self.base_start + timedelta(hours=1)).isoformat(),
            'rental_end': (self.base_end + timedelta(hours=1)).isoformat(),
        }, format='json')
        self.assertEqual(r.status_code, 409)
        self.assertIn('already booked', r.data['error'].lower())

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_non_overlapping_booking_allowed(self, mock_notif):
        # First booking accepted
        make_booking(
            self.farmer1, self.operator, machine=self.machine,
            status='confirmed',
            rental_start=self.base_start,
            rental_end=self.base_end,
        )
        # Second booking starts after first ends — no overlap
        c = auth_client(self.farmer2)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            'crop': 'Cotton',
            'area_acres': '1',
            'scheduled_date': str((self.base_end + timedelta(hours=1)).date()),
            'scheduled_time': '14:00',
            'location_address': 'Farm 2',
            'rental_start': (self.base_end + timedelta(hours=1)).isoformat(),
            'rental_end': (self.base_end + timedelta(hours=5)).isoformat(),
        }, format='json')
        self.assertEqual(r.status_code, 201)

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_overlap_check_at_accept_time(self, mock_notif):
        """Two pending bookings for same slot — only first accept succeeds."""
        booking1 = make_booking(
            self.farmer1, self.operator, machine=self.machine,
            rental_start=self.base_start, rental_end=self.base_end,
        )
        booking2 = make_booking(
            self.farmer2, self.operator, machine=self.machine,
            rental_start=self.base_start + timedelta(hours=1),
            rental_end=self.base_end + timedelta(hours=1),
        )
        # Accept first
        c = auth_client(self.operator)
        r1 = c.post('/api/bookings/machine-booking/accept/', {
            'booking_id': booking1.booking_id,
        }, format='json')
        self.assertEqual(r1.status_code, 200)

        # Accept second — should fail due to overlap
        r2 = c.post('/api/bookings/machine-booking/accept/', {
            'booking_id': booking2.booking_id,
        }, format='json')
        self.assertEqual(r2.status_code, 409)

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_cancelled_booking_does_not_block_slot(self, mock_notif):
        """Cancelled bookings must not prevent new bookings for same slot."""
        make_booking(
            self.farmer1, self.operator, machine=self.machine,
            status='cancelled',
            rental_start=self.base_start,
            rental_end=self.base_end,
        )
        c = auth_client(self.farmer2)
        r = c.post('/api/bookings/machine-booking/', {
            'machine_id': self.machine.id,
            'service': 'drone_spraying',
            'crop': 'Paddy',
            'area_acres': '2',
            'scheduled_date': str(self.base_start.date()),
            'scheduled_time': '09:00',
            'location_address': 'Farm',
            'rental_start': self.base_start.isoformat(),
            'rental_end': self.base_end.isoformat(),
        }, format='json')
        self.assertEqual(r.status_code, 201)


# ─── Admin Machine Management ─────────────────────────────────────────────────

class AdminMachineManagementTest(TestCase):

    def setUp(self):
        self.admin = make_user('+919300000070', 'admin')
        self.operator = make_user('+919300000071', 'operator', verified=True)
        self.farmer = make_user('+919300000072', 'farmer')
        self.machine = make_machine(self.operator)

    def test_admin_can_list_all_machines(self):
        c = auth_client(self.admin)
        r = c.get('/api/bookings/admin/machines/')
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.data), 1)

    def test_admin_can_deactivate_machine(self):
        c = auth_client(self.admin)
        r = c.patch(f'/api/bookings/admin/machines/{self.machine.id}/', {
            'is_active': False,
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.machine.refresh_from_db()
        self.assertFalse(self.machine.is_active)

    def test_admin_can_activate_machine(self):
        self.machine.is_active = False
        self.machine.save()
        c = auth_client(self.admin)
        r = c.patch(f'/api/bookings/admin/machines/{self.machine.id}/', {
            'is_active': True,
        }, format='json')
        self.assertEqual(r.status_code, 200)
        self.machine.refresh_from_db()
        self.assertTrue(self.machine.is_active)

    def test_farmer_cannot_access_admin_machines(self):
        c = auth_client(self.farmer)
        r = c.get('/api/bookings/admin/machines/')
        self.assertEqual(r.status_code, 403)

    def test_admin_can_filter_machines_by_type(self):
        make_machine(self.operator, machine_type='tractor')
        c = auth_client(self.admin)
        r = c.get('/api/bookings/admin/machines/?machine_type=tractor')
        self.assertEqual(r.status_code, 200)
        for m in r.data:
            self.assertEqual(m['machine_type'], 'tractor')


# ─── Permissions ─────────────────────────────────────────────────────────────

class Phase11PermissionsTest(TestCase):

    def setUp(self):
        self.farmer1 = make_user('+919300000080', 'farmer')
        self.farmer2 = make_user('+919300000081', 'farmer')
        self.operator1 = make_user('+919300000082', 'operator', verified=True)
        self.operator2 = make_user('+919300000083', 'operator', verified=True)
        self.machine1 = make_machine(self.operator1)
        self.machine2 = make_machine(self.operator2)

    def test_farmer_cannot_see_another_farmers_bookings(self):
        booking = make_booking(self.farmer1, self.operator1, machine=self.machine1)
        c = auth_client(self.farmer2)
        r = c.get(f'/api/bookings/{booking.booking_id}/')
        self.assertIn(r.status_code, [403, 404])

    def test_operator_cannot_modify_another_operators_machine(self):
        c = auth_client(self.operator1)
        r = c.patch(f'/api/bookings/operator/machines/{self.machine2.id}/', {
            'brand': 'Stolen',
        }, format='json')
        self.assertEqual(r.status_code, 404)

    def test_operator_cannot_accept_booking_not_assigned_to_them(self):
        booking = make_booking(self.farmer1, self.operator1, machine=self.machine1)
        c = auth_client(self.operator2)
        r = c.post('/api/bookings/machine-booking/accept/', {
            'booking_id': booking.booking_id,
        }, format='json')
        self.assertIn(r.status_code, [403, 404])

    def test_unapproved_operator_machine_not_in_marketplace(self):
        unverified = make_user('+919300000084', 'operator', verified=False)
        make_machine(unverified)
        c = auth_client(self.farmer1)
        r = c.get('/api/bookings/machines/marketplace/')
        phones = [m['operator_phone'] for m in r.data['results']]
        self.assertNotIn(unverified.phone, phones)


# ─── Regression ──────────────────────────────────────────────────────────────

class Phase11RegressionTest(TestCase):

    def setUp(self):
        self.farmer = make_user('+919300000090', 'farmer')
        self.operator = make_user('+919300000091', 'operator', verified=True)

    @patch('notifications.tasks.assign_booking_to_nearby_operators.delay')
    @patch('notifications.tasks.send_booking_notification.delay')
    def test_existing_booking_creation_still_works(self, mock_notif, mock_assign):
        c = auth_client(self.farmer)
        r = c.post('/api/bookings/', {
            'service': 'drone_spraying',
            'crop': 'Paddy',
            'area_acres': '2',
            'scheduled_date': str(date.today() + timedelta(days=1)),
            'scheduled_time': '09:00',
            'location_address': 'Test Farm',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertIn('booking_id', r.data)

    @patch('notifications.tasks.send_booking_notification.delay')
    def test_existing_accept_booking_still_works(self, mock_notif):
        from unittest.mock import MagicMock
        booking = make_booking(self.farmer, None, status='pending')
        with patch('redis.from_url') as mock_redis:
            mock_r = MagicMock()
            mock_r.get.return_value = str(self.operator.id).encode()
            mock_redis.return_value = mock_r
            c = auth_client(self.operator)
            r = c.post('/api/bookings/accept/', {
                'booking_id': booking.booking_id,
            }, format='json')
        self.assertEqual(r.status_code, 200)

    def test_existing_machine_api_still_works(self):
        c = auth_client(self.operator)
        r = c.get('/api/auth/machines/')
        self.assertEqual(r.status_code, 200)

    def test_commission_rule_get_rate_unchanged(self):
        from bookings.models import CommissionRule
        rate = CommissionRule.get_rate('drone_spraying', 'Hyderabad')
        self.assertEqual(rate, 10.0)

    def test_farmer_payable_unaffected(self):
        from payments.models import FarmerPayable
        payable = FarmerPayable.objects.create(
            farmer=self.farmer,
            quantity=Decimal('100'),
            agreed_price_per_unit=Decimal('2000'),
        )
        self.assertEqual(payable.total_payable, Decimal('200000'))
        # Machine booking does not touch payable
        make_machine(self.operator)
        payable.refresh_from_db()
        self.assertEqual(payable.total_payable, Decimal('200000'))

    def test_booking_serializer_includes_machine_detail(self):
        machine = make_machine(self.operator)
        booking = make_booking(self.farmer, self.operator, machine=machine)
        from bookings.serializers import BookingSerializer
        data = BookingSerializer(booking).data
        self.assertIn('machine_detail', data)
        self.assertIsNotNone(data['machine_detail'])
        self.assertEqual(data['machine_detail']['id'], machine.id)
