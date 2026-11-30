from django.db import models
from django.conf import settings


# ─── Multi-Role Support ───────────────────────────────────────────────────────

class UserRole(models.Model):
    """
    Allows a user to hold multiple roles simultaneously.
    Preserves existing role field for backward compatibility.
    """
    ROLE_CHOICES = [
        ('farmer', 'Farmer'),
        ('operator', 'Operator'),
        ('dealer', 'Dealer'),
        ('manager', 'Area Manager'),
        ('admin', 'Admin'),
        ('fpo', 'FPO'),
        ('seller', 'Agricultural Input Seller'),
        ('buyer', 'Bulk Buyer'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Pending Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('suspended', 'Suspended'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='user_roles')
    role = models.CharField(max_length=15, choices=ROLE_CHOICES)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    is_active = models.BooleanField(default=False)  # True only when status='approved'
    rejection_reason = models.TextField(blank=True)
    admin_remarks = models.TextField(blank=True)
    assigned_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='role_assignments'
    )

    class Meta:
        unique_together = [('user', 'role')]
        ordering = ['user', 'role']

    def __str__(self):
        return f"{self.user} — {self.role} ({self.status})"

    @property
    def is_approved(self):
        return self.status == 'approved' and self.is_active


# ─── Wallet Ledger ────────────────────────────────────────────────────────────

class WalletTransaction(models.Model):
    TYPE_CHOICES = [
        ('credit', 'Credit'),
        ('debit', 'Debit'),
    ]
    SOURCE_CHOICES = [
        ('booking_payment', 'Booking Payment'),
        ('commission', 'Commission'),
        ('produce_sale', 'Produce Sale'),
        ('product_sale', 'Product Sale'),
        ('withdrawal', 'Withdrawal'),
        ('refund', 'Refund'),
        ('adjustment', 'Adjustment'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='wallet_transactions')
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    reference_id = models.CharField(max_length=50, blank=True, help_text='booking_id, order_id, etc.')
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user} {self.type} ₹{self.amount}"


# ─── Commission Configuration ─────────────────────────────────────────────────

class MarketplaceCommissionConfig(models.Model):
    """
    Configurable commission percentages for produce marketplace.
    Admin-managed. Does NOT deduct from farmer agreed price.
    Commission is funded separately by admin/platform.

    COMMISSIONABLE BASE — UNRESOLVED:
    The transaction value on which commission is calculated has not been
    explicitly defined by the business. Auto-calculation is NOT activated.
    Admin must manually create CommissionAllocation records via the API.
    This model stores the distribution percentages only.

    Change history is preserved — records are never deleted, only deactivated.
    """
    name = models.CharField(max_length=100)
    farmer_percent = models.DecimalField(max_digits=5, decimal_places=2, default=20)
    dealer_percent = models.DecimalField(max_digits=5, decimal_places=2, default=50)
    fpo_percent = models.DecimalField(max_digits=5, decimal_places=2, default=20)
    platform_percent = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    is_active = models.BooleanField(default=True)
    effective_date = models.DateField(
        null=True, blank=True,
        help_text='Date from which this config is effective. Null = immediately.'
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='commission_configs_created'
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='commission_configs'
    )

    class Meta:
        ordering = ['-created_at']

    def clean(self):
        from django.core.exceptions import ValidationError
        from decimal import Decimal
        for field in ['farmer_percent', 'dealer_percent', 'fpo_percent', 'platform_percent']:
            val = getattr(self, field)
            if val is not None and val < Decimal('0'):
                raise ValidationError(f'{field} cannot be negative.')
        total = (
            (self.farmer_percent or 0) + (self.dealer_percent or 0) +
            (self.fpo_percent or 0) + (self.platform_percent or 0)
        )
        if total != Decimal('100'):
            raise ValidationError('Commission percentages must sum to exactly 100.')

    def __str__(self):
        return (
            f"{self.name} (farmer={self.farmer_percent}% dealer={self.dealer_percent}% "
            f"fpo={self.fpo_percent}% platform={self.platform_percent}%)"
        )


# ─── Participant Earnings ─────────────────────────────────────────────────────

class ParticipantEarning(models.Model):
    """
    Records earnings per participant per transaction.
    Separate from farmer payable — commission source TBD.
    """
    PARTICIPANT_CHOICES = [
        ('farmer', 'Farmer'),
        ('dealer', 'Dealer'),
        ('fpo', 'FPO'),
        ('operator', 'Operator'),
        ('platform', 'ManaKrishi Platform'),
    ]
    SOURCE_CHOICES = [
        ('service_booking', 'Service Booking'),
        ('produce_sale', 'Produce Sale'),
        ('product_sale', 'Product Sale'),
        ('bulk_order', 'Bulk Order'),
    ]

    participant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='earnings')
    participant_type = models.CharField(max_length=10, choices=PARTICIPANT_CHOICES)
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES)
    reference_id = models.CharField(max_length=50, blank=True)
    gross_amount = models.DecimalField(max_digits=12, decimal_places=2)
    commission_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    net_amount = models.DecimalField(max_digits=12, decimal_places=2)
    is_settled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.participant} {self.participant_type} ₹{self.net_amount}"


# ─── Farmer Payable ───────────────────────────────────────────────────────────

class FarmerPayable(models.Model):
    """
    Tracks what is owed to each farmer from produce sales.
    Farmer agreed price is preserved — not reduced by commissions.
    RULE (non-negotiable): total_payable = quantity × agreed_price_per_unit
    Commission is NEVER deducted from this amount.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
        ('disputed', 'Disputed'),
    ]

    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payables')
    collection_item = models.ForeignKey(
        'buyers.VillageCollectionItem', on_delete=models.PROTECT,
        related_name='farmer_payables', null=True, blank=True
    )
    reference_id = models.CharField(max_length=50, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    agreed_price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    total_payable = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        self.total_payable = self.quantity * self.agreed_price_per_unit
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.farmer} ₹{self.total_payable}"


# ─── Payout ───────────────────────────────────────────────────────────────────

class PayoutRequest(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('rejected', 'Rejected'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payout_requests')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    bank_account = models.CharField(max_length=20, blank=True)
    ifsc_code = models.CharField(max_length=15, blank=True)
    upi_id = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='pending')
    notes = models.TextField(blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='processed_payouts'
    )

    class Meta:
        ordering = ['-requested_at']

    def __str__(self):
        return f"{self.user} ₹{self.amount} ({self.status})"


class Payment(models.Model):
    """
    Unified payment record for all transaction types.
    Exactly one of booking / product_order / bulk_purchase_order must be set.
    razorpay_order_id is unique — prevents duplicate payment records.
    Status transitions are enforced via transition_to(); never set status directly.
    """
    STATUS_CHOICES = [
        ('created', 'Created'),
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
        ('partially_refunded', 'Partially Refunded'),
    ]
    ORDER_TYPE_CHOICES = [
        ('booking', 'Machinery Booking'),
        ('product_order', 'Agricultural Input Order'),
        ('bulk_order', 'Bulk Produce Order'),
    ]
    # Valid transitions: from_status -> set of allowed to_statuses
    VALID_TRANSITIONS = {
        'created':  {'pending', 'paid', 'failed'},
        'pending':  {'paid', 'failed'},
        'paid':     {'refunded', 'partially_refunded'},
        'failed':   set(),
        'refunded': set(),
        'partially_refunded': {'refunded'},
    }

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payments'
    )
    order_type = models.CharField(
        max_length=15, choices=ORDER_TYPE_CHOICES, default='booking'
    )
    # Exactly one of these must be non-null
    booking = models.ForeignKey(
        'bookings.Booking', on_delete=models.CASCADE,
        related_name='payments', null=True, blank=True
    )
    product_order = models.ForeignKey(
        'marketplace.ProductOrder', on_delete=models.CASCADE,
        related_name='payments', null=True, blank=True
    )
    bulk_purchase_order = models.ForeignKey(
        'buyers.BulkPurchaseOrder', on_delete=models.CASCADE,
        related_name='payments', null=True, blank=True
    )
    razorpay_order_id = models.CharField(max_length=100, unique=True)
    razorpay_payment_id = models.CharField(max_length=100, blank=True, db_index=True)
    razorpay_signature = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='created')
    # Idempotency: track webhook events already processed
    webhook_event_id = models.CharField(
        max_length=100, blank=True, db_index=True,
        help_text='Razorpay event ID — prevents duplicate webhook processing'
    )
    failure_reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['razorpay_order_id']),
            models.Index(fields=['razorpay_payment_id']),
            models.Index(fields=['webhook_event_id']),
            models.Index(fields=['user', 'status']),
        ]

    def transition_to(self, new_status):
        """Enforce valid state transitions. Raises ValueError on invalid transition."""
        allowed = self.VALID_TRANSITIONS.get(self.status, set())
        if new_status not in allowed:
            raise ValueError(
                f'Invalid payment transition: {self.status} → {new_status}'
            )
        self.status = new_status

    def __str__(self):
        return f"{self.razorpay_order_id} - ₹{self.amount} ({self.status})"


# ─── Phase 10B — Admin-Funded Commission Engine & Distribution Ledger ─────────

class CommissionFundingRecord(models.Model):
    """
    Ledger entry for admin/platform funding deposits.
    Represents verified money available to cover commission payouts.
    Unverified records CANNOT be used for payouts.

    This is a separate accounting record — it does not move money automatically.
    Admin records the funding here after the actual bank transfer is confirmed.
    """
    VERIFICATION_STATUS_CHOICES = [
        ('pending', 'Pending Verification'),
        ('verified', 'Verified'),
        ('rejected', 'Rejected'),
    ]

    reference = models.CharField(max_length=50, unique=True, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    funding_date = models.DateField()
    funding_source = models.CharField(
        max_length=255, blank=True,
        help_text='Description of funding source (e.g. bank transfer ref, internal budget code)'
    )
    verification_status = models.CharField(
        max_length=10, choices=VERIFICATION_STATUS_CHOICES, default='pending'
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='verified_funding_records'
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='recorded_funding_records'
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-funding_date', '-created_at']

    def save(self, *args, **kwargs):
        if not self.reference:
            super().save(*args, **kwargs)
            self.reference = f'MKF{10000000 + self.pk}'
            CommissionFundingRecord.objects.filter(pk=self.pk).update(reference=self.reference)
            return
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.reference} ₹{self.amount} ({self.verification_status})"


class CommissionPool(models.Model):
    """
    Admin-funded commission pool.
    Represents a funding event where the admin allocates money to cover
    commission distributions. No money is moved automatically.
    Admin must explicitly create pool entries.

    A pool must be linked to a verified CommissionFundingRecord before payouts
    can be approved. is_funded property enforces this.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending Admin Approval'),
        ('approved', 'Approved — Ready for Allocation'),
        ('exhausted', 'Fully Allocated'),
        ('cancelled', 'Cancelled'),
    ]

    reference = models.CharField(max_length=30, unique=True, blank=True)
    amount = models.DecimalField(
        max_digits=14, decimal_places=2,
        help_text='Total amount admin is funding into this pool'
    )
    allocated_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        help_text='Amount already allocated to participants'
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    funding_record = models.ForeignKey(
        CommissionFundingRecord, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='pools',
        help_text='Verified funding record backing this pool'
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='commission_pools_created'
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='commission_pools_approved'
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def remaining_amount(self):
        return self.amount - self.allocated_amount

    @property
    def is_funded(self):
        """True only when backed by a verified funding record."""
        return (
            self.funding_record_id is not None and
            self.funding_record.verification_status == 'verified'
        )

    def save(self, *args, **kwargs):
        if not self.reference:
            super().save(*args, **kwargs)
            self.reference = f'MKP{10000000 + self.pk}'
            CommissionPool.objects.filter(pk=self.pk).update(reference=self.reference)
            return
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.reference} ₹{self.amount} ({self.status})"


class CommissionAllocation(models.Model):
    """
    Records a commission allocation from a pool to a specific participant
    for a specific transaction.
    Created only after admin approval — never automatically.
    Does NOT initiate any money transfer.

    funding_status: whether the backing pool has verified funding.
    payout_status: whether the participant has been paid.
    config_snapshot: immutable JSON snapshot of MarketplaceCommissionConfig at allocation time.

    commission_amount is always recalculated server-side from
    gross_transaction_amount × commission_percent / 100.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
        ('reversed', 'Reversed'),
    ]
    FUNDING_STATUS_CHOICES = [
        ('unfunded', 'Unfunded — Pool Not Verified'),
        ('funded', 'Funded — Verified Pool Available'),
    ]
    PAYOUT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved for Payout'),
        ('paid', 'Paid'),
        ('failed', 'Payout Failed'),
    ]
    PARTICIPANT_CHOICES = [
        ('farmer', 'Farmer'),
        ('dealer', 'Village Dealer'),
        ('fpo', 'FPO'),
        ('platform', 'ManaKrishi Platform'),
        ('operator', 'Machinery Operator'),
    ]
    SOURCE_CHOICES = [
        ('booking', 'Machinery Booking'),
        ('produce_sale', 'Produce Sale'),
        ('bulk_order', 'Bulk Produce Order'),
        ('product_sale', 'Agricultural Input Sale'),
    ]

    pool = models.ForeignKey(
        CommissionPool, on_delete=models.PROTECT, related_name='allocations'
    )
    participant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='commission_allocations'
    )
    participant_type = models.CharField(max_length=10, choices=PARTICIPANT_CHOICES)
    source = models.CharField(max_length=15, choices=SOURCE_CHOICES)
    reference_id = models.CharField(
        max_length=50, blank=True,
        help_text='booking_id, order_id, etc.'
    )
    gross_transaction_amount = models.DecimalField(
        max_digits=14, decimal_places=2,
        help_text='Total transaction value this commission is based on'
    )
    commission_percent = models.DecimalField(
        max_digits=5, decimal_places=2,
        help_text='Snapshot of the percent at time of allocation'
    )
    commission_amount = models.DecimalField(
        max_digits=12, decimal_places=2,
        help_text='Calculated: gross_transaction_amount × commission_percent / 100'
    )
    # Immutable config snapshot stored at allocation time
    config_snapshot = models.JSONField(
        default=dict, blank=True,
        help_text='Snapshot of MarketplaceCommissionConfig at allocation time'
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    funding_status = models.CharField(
        max_length=10, choices=FUNDING_STATUS_CHOICES, default='unfunded'
    )
    payout_status = models.CharField(
        max_length=10, choices=PAYOUT_STATUS_CHOICES, default='pending'
    )
    notes = models.TextField(blank=True)
    allocated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='commission_allocations_made'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        from decimal import Decimal
        is_new = self.pk is None
        old_amount = Decimal('0')
        if not is_new:
            try:
                old_amount = CommissionAllocation.objects.get(pk=self.pk).commission_amount
            except CommissionAllocation.DoesNotExist:
                pass

        # Always recalculate from source fields — never trust client-submitted amount
        self.commission_amount = (
            self.gross_transaction_amount * self.commission_percent / Decimal('100')
        ).quantize(Decimal('0.01'))
        # Sync funding_status from pool's verified state
        if self.pool_id:
            try:
                pool = CommissionPool.objects.select_related('funding_record').get(pk=self.pool_id)
                self.funding_status = 'funded' if pool.is_funded else 'unfunded'
            except CommissionPool.DoesNotExist:
                pass
        super().save(*args, **kwargs)
        # Update pool allocated_amount for new allocations (delta update)
        if self.pool_id and is_new and self.commission_amount > 0:
            CommissionPool.objects.filter(pk=self.pool_id).update(
                allocated_amount=models.F('allocated_amount') + self.commission_amount
            )

    def __str__(self):
        return (
            f"{self.participant_type} {self.participant} "
            f"₹{self.commission_amount} ({self.status})"
        )


class CommissionPayout(models.Model):
    """
    Records a payout attempt for a specific CommissionAllocation.

    A payout can only be initiated when:
      1. The allocation status is 'approved'.
      2. The pool has a verified funding record (pool.is_funded is True).
      3. No prior successful payout exists for this allocation.

    Does NOT initiate real bank transfers — records admin approval and
    payment reference for audit purposes only.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending Approval'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ]

    allocation = models.ForeignKey(
        CommissionAllocation, on_delete=models.PROTECT, related_name='payouts'
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_reference = models.CharField(
        max_length=100, blank=True,
        help_text='Bank transfer ref, UPI ref, or settlement ID — required before marking paid'
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='initiated_commission_payouts'
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='approved_commission_payouts'
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Payout {self.id} for allocation {self.allocation_id} ₹{self.amount} ({self.status})"


class CommissionReversal(models.Model):
    """
    Accounting adjustment when an eligible transaction is cancelled or reversed
    after commission allocation.

    Never deletes historical records — creates a linked reversal entry.
    If money was already paid, records the outstanding recovery amount for
    admin review. No automatic recovery from participants.
    """
    allocation = models.OneToOneField(
        CommissionAllocation, on_delete=models.PROTECT, related_name='reversal'
    )
    reason = models.TextField()
    reversed_amount = models.DecimalField(
        max_digits=12, decimal_places=2,
        help_text='Amount being reversed (= allocation.commission_amount for full reversal)'
    )
    already_paid_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Amount already paid out — cannot be auto-recovered'
    )
    outstanding_recovery = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Requires manual admin recovery action'
    )
    reversed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='commission_reversals'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        from decimal import Decimal
        self.outstanding_recovery = max(Decimal('0'), self.already_paid_amount)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Reversal for allocation {self.allocation_id} ₹{self.reversed_amount}"


# ─── Legacy machinery commission (preserved unchanged) ────────────────────────

class Commission(models.Model):
    dealer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='commissions')
    booking = models.ForeignKey('bookings.Booking', on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    is_withdrawn = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
