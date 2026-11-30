from django.test import TestCase
from accounts.models import User
from payments.models import (
    MarketplaceCommissionConfig, FarmerPayable,
    WalletTransaction, ParticipantEarning, PayoutRequest
)


class CommissionConfigTest(TestCase):
    def test_commission_configurable_not_hardcoded(self):
        config = MarketplaceCommissionConfig.objects.create(
            name='Default',
            farmer_percent=20, dealer_percent=50,
            fpo_percent=20, platform_percent=10
        )
        config.farmer_percent = 25
        config.save()
        config.refresh_from_db()
        self.assertEqual(config.farmer_percent, 25)

    def test_percentages_sum_to_100(self):
        config = MarketplaceCommissionConfig.objects.create(
            name='Standard',
            farmer_percent=20, dealer_percent=50,
            fpo_percent=20, platform_percent=10
        )
        total = (config.farmer_percent + config.dealer_percent +
                 config.fpo_percent + config.platform_percent)
        self.assertEqual(total, 100)


class FarmerPayableTest(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username='+919000000040', phone='+919000000040',
            first_name='Farmer', role='farmer'
        )

    def test_farmer_payable_calculated_from_agreed_price(self):
        payable = FarmerPayable.objects.create(
            farmer=self.farmer,
            quantity=100,
            agreed_price_per_unit=2200,
            reference_id='MKB10000001'
        )
        self.assertEqual(payable.total_payable, 220000)

    def test_farmer_payable_not_reduced_by_commission(self):
        payable = FarmerPayable.objects.create(
            farmer=self.farmer,
            quantity=100,
            agreed_price_per_unit=2200,
            reference_id='MKB10000002'
        )
        # total_payable = quantity * agreed_price — no commission deducted
        self.assertEqual(payable.total_payable, payable.quantity * payable.agreed_price_per_unit)


class WalletLedgerTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='+919000000041', phone='+919000000041',
            first_name='User', role='farmer'
        )

    def test_wallet_transaction_recorded(self):
        WalletTransaction.objects.create(
            user=self.user, type='credit', source='produce_sale',
            amount=5000, balance_after=5000, reference_id='MKB10000001'
        )
        WalletTransaction.objects.create(
            user=self.user, type='debit', source='withdrawal',
            amount=2000, balance_after=3000
        )
        txns = WalletTransaction.objects.filter(user=self.user)
        self.assertEqual(txns.count(), 2)
        self.assertEqual(txns.filter(type='credit').first().amount, 5000)


class ExistingBookingCommissionPreservedTest(TestCase):
    """Ensure existing dealer commission for service bookings is untouched."""
    def test_existing_commission_model_intact(self):
        from payments.models import Commission
        from bookings.models import Booking
        farmer = User.objects.create_user(
            username='+919000000050', phone='+919000000050',
            first_name='F', role='farmer'
        )
        dealer = User.objects.create_user(
            username='+919000000051', phone='+919000000051',
            first_name='D', role='dealer'
        )
        booking = Booking.objects.create(
            farmer=farmer, service='drone_spraying', crop='Paddy',
            area_acres=5, scheduled_date='2026-12-01',
            scheduled_time='09:00', location_address='Test',
            amount=2500, commission_amount=250
        )
        commission = Commission.objects.create(
            dealer=dealer, booking=booking, amount=250
        )
        self.assertEqual(commission.amount, 250)
        self.assertFalse(commission.is_withdrawn)
