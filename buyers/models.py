from django.db import models
from django.conf import settings
from django.db import transaction


# ─── Dealer Village & Farmer Mapping ──────────────────────────────────────────

class DealerVillageMapping(models.Model):
    dealer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assigned_villages')
    village = models.ForeignKey('locations.Village', on_delete=models.CASCADE, related_name='assigned_dealers')
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='dealer_village_assignments')

    class Meta:
        unique_together = [('dealer', 'village')]

    def __str__(self):
        return f"{self.dealer} → {self.village.name}"


class DealerFarmerMapping(models.Model):
    dealer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mapped_farmers')
    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mapped_dealers')
    village = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='farmer_dealer_mappings')
    is_active = models.BooleanField(default=True)
    mapped_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('dealer', 'farmer')]

    def __str__(self):
        return f"{self.dealer} → {self.farmer}"


# ─── Village Collection ────────────────────────────────────────────────────────

class VillageCollectionOrder(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('scheduled', 'Scheduled'),
        ('in_progress', 'In Progress'),
        ('partially_collected', 'Partially Collected'),
        ('collected', 'Collected'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        # Legacy statuses kept for backward compat
        ('open', 'Open'),
        ('collecting', 'Collecting'),
        ('weighing', 'Weighing'),
    ]

    # Unique reference
    collection_reference = models.CharField(max_length=20, unique=True, blank=True, db_index=True)

    dealer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='collection_orders')
    village = models.ForeignKey('locations.Village', on_delete=models.PROTECT, related_name='collection_orders')
    crop_variety = models.ForeignKey('marketplace.CropVariety', on_delete=models.PROTECT, related_name='collection_orders')
    collection_date = models.DateField(null=True, blank=True)
    collection_time = models.TimeField(null=True, blank=True)
    collection_point = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    total_quantity = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    unit = models.CharField(max_length=10, default='kg')
    notes = models.TextField(blank=True)

    # Audit fields
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='confirmed_collection_orders'
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='cancelled_collection_orders'
    )
    cancel_reason = models.TextField(blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    # FPO handover
    fpo_handover_submitted = models.BooleanField(default=False)
    fpo_handover_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.collection_reference:
            # Generate after first save to get PK
            super().save(*args, **kwargs)
            self.collection_reference = f'MKC{10000000 + self.pk}'
            VillageCollectionOrder.objects.filter(pk=self.pk).update(
                collection_reference=self.collection_reference
            )
            return
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.collection_reference or self.pk} - {self.village.name}"


class VillageCollectionItem(models.Model):
    """
    Individual farmer-level record within a village collection order.
    NEVER replaced by consolidated totals — always preserved.
    farmer_agreed_price is immutable after status='confirmed'.
    """
    STATUS_CHOICES = [
        ('listed', 'Listed'),
        ('confirmed', 'Confirmed'),
        ('collected', 'Collected'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('not_collected', 'Not Collected'),
        ('partially_collected', 'Partially Collected'),
        ('paid', 'Paid'),
        ('cancelled', 'Cancelled'),
        # Legacy
        ('weighed', 'Weighed'),
    ]

    collection_order = models.ForeignKey(VillageCollectionOrder, on_delete=models.CASCADE, related_name='items')
    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='collection_items')
    produce_listing = models.ForeignKey('marketplace.ProduceListing', on_delete=models.PROTECT, related_name='collection_items')

    # Quantity tracking — all fields preserved, never silently overwritten
    listed_quantity = models.DecimalField(max_digits=10, decimal_places=2, help_text='Planned collection quantity')
    reserved_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text='Amount reserved on the listing')
    actual_collected_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    final_accepted_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    rejected_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    unit = models.CharField(max_length=10, default='kg')

    # Price — immutable after confirmation
    farmer_agreed_price = models.DecimalField(max_digits=10, decimal_places=2, help_text='Price per unit agreed with farmer — immutable after confirmation')
    payment_entitlement = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text='final_accepted_quantity × farmer_agreed_price')

    # Quality
    grade_observed = models.CharField(max_length=20, blank=True)
    rejection_reason = models.TextField(blank=True)

    # Weighing
    weighing_date = models.DateTimeField(null=True, blank=True)
    weighed_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='weighed_collection_items'
    )
    photo_evidence = models.ImageField(upload_to='collection_evidence/', null=True, blank=True)

    # Farmer acknowledgement
    acknowledged_by_farmer = models.BooleanField(default=False)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    # Cancellation audit
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='cancelled_collection_items'
    )
    cancel_reason = models.TextField(blank=True)
    reservation_released = models.BooleanField(default=False, help_text='Guard: reservation released exactly once')

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='listed')
    collection_status = models.CharField(max_length=50, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        self.payment_entitlement = (
            self.final_accepted_quantity * self.farmer_agreed_price
            if self.final_accepted_quantity and self.farmer_agreed_price else 0
        )
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.collection_order} - {self.farmer} ({self.listed_quantity})"


class CollectionStatusHistory(models.Model):
    """
    Immutable audit trail for every status transition on a collection order or item.
    """
    ENTITY_CHOICES = [('order', 'Order'), ('item', 'Item')]

    entity_type = models.CharField(max_length=5, choices=ENTITY_CHOICES)
    order = models.ForeignKey(
        VillageCollectionOrder, on_delete=models.CASCADE,
        related_name='status_history', null=True, blank=True
    )
    item = models.ForeignKey(
        VillageCollectionItem, on_delete=models.CASCADE,
        related_name='status_history', null=True, blank=True
    )
    previous_status = models.CharField(max_length=25, blank=True)
    new_status = models.CharField(max_length=25)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='collection_status_changes'
    )
    reason = models.TextField(blank=True)
    previous_quantity = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    new_quantity = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    agreed_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-changed_at']

    def __str__(self):
        return f"{self.entity_type} {self.previous_status}→{self.new_status} by {self.changed_by}"


class WeighingRecord(models.Model):
    collection_item = models.ForeignKey(VillageCollectionItem, on_delete=models.CASCADE, related_name='weighing_records')
    gross_weight = models.DecimalField(max_digits=10, decimal_places=2)
    tare_weight = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    net_weight = models.DecimalField(max_digits=10, decimal_places=2)
    weighed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='weighing_records')
    weighed_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)

    def save(self, *args, **kwargs):
        self.net_weight = self.gross_weight - self.tare_weight
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.collection_item} - {self.net_weight}kg"


class FarmerPriceAgreement(models.Model):
    collection_item = models.OneToOneField(VillageCollectionItem, on_delete=models.CASCADE, related_name='price_agreement')
    agreed_price = models.DecimalField(max_digits=10, decimal_places=2)
    agreed_at = models.DateTimeField(auto_now_add=True)
    agreed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='price_agreements')
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.collection_item} - ₹{self.agreed_price}"


# ─── Bulk Buyer ────────────────────────────────────────────────────────────────

class BuyerProfile(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('under_review', 'Under Review'),
        ('pending', 'Pending Verification'),
        ('active', 'Active'),
        ('suspended', 'Suspended'),
        ('rejected', 'Rejected'),
        ('correction_required', 'Correction Required'),
    ]
    BUYER_TYPE_CHOICES = [
        ('individual', 'Individual Trader'),
        ('company', 'Company / Organization'),
        ('processor', 'Food Processor'),
        ('exporter', 'Exporter'),
        ('retailer', 'Retailer'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='buyer_profile')
    buyer_type = models.CharField(max_length=15, choices=BUYER_TYPE_CHOICES, blank=True)
    company_name = models.CharField(max_length=200, blank=True)
    contact_person = models.CharField(max_length=100, blank=True)
    alternate_phone = models.CharField(max_length=15, blank=True)
    email = models.EmailField(blank=True)
    gst_number = models.CharField(max_length=20, blank=True)
    pan_number = models.CharField(max_length=15, blank=True)
    state = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=10, blank=True)

    # Phase 02 location FKs
    state_ref = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    district_ref = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    mandal_ref = models.ForeignKey('locations.Mandal', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    # Procurement preferences
    procurement_categories = models.JSONField(default=list, blank=True, help_text='List of CropCategory IDs')
    preferred_locations = models.ManyToManyField('locations.District', blank=True, related_name='buyer_preferences')

    # Registration
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_buyer_profiles'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.company_name or str(self.user)


class BuyerDocument(models.Model):
    DOC_TYPE_CHOICES = [
        ('gst', 'GST Certificate'),
        ('pan', 'PAN Card'),
        ('trade_license', 'Trade License'),
        ('other', 'Other'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    buyer = models.ForeignKey(BuyerProfile, on_delete=models.CASCADE, related_name='documents')
    doc_type = models.CharField(max_length=20, choices=DOC_TYPE_CHOICES)
    doc_image = models.ImageField(upload_to='buyer_documents/')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    remarks = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']


class BuyerRequirement(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('published', 'Published'),
        ('offers_received', 'Offers Received'),
        ('negotiating', 'Negotiating'),
        ('fulfilled', 'Fulfilled'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
        # Legacy
        ('open', 'Open'),
    ]

    buyer = models.ForeignKey(BuyerProfile, on_delete=models.CASCADE, related_name='requirements')
    crop_variety = models.ForeignKey('marketplace.CropVariety', on_delete=models.PROTECT, related_name='buyer_requirements')
    required_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit = models.CharField(max_length=10, default='kg')
    max_price_per_unit = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                             help_text='Maximum price buyer is willing to pay (optional)')
    preferred_grade = models.CharField(max_length=20, blank=True)
    # Location
    delivery_state = models.CharField(max_length=100, blank=True)
    delivery_district = models.CharField(max_length=100, blank=True)
    delivery_mandal = models.CharField(max_length=100, blank=True)
    delivery_address = models.TextField(blank=True)
    # Timing
    required_by_date = models.DateField(null=True, blank=True)
    preferred_date_from = models.DateField(null=True, blank=True)
    preferred_date_to = models.DateField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text='Requirement auto-expires after this')
    # Specs
    packaging_requirements = models.TextField(blank=True)
    additional_specifications = models.TextField(blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='draft')
    published_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.buyer} - {self.crop_variety.name} ({self.required_quantity} {self.unit})"


class PriceNegotiation(models.Model):
    """Legacy model — kept for backward compat. Phase 08 uses BuyerOffer."""
    STATUS_CHOICES = [
        ('open', 'Open'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('countered', 'Countered'),
        ('expired', 'Expired'),
    ]

    requirement = models.ForeignKey(BuyerRequirement, on_delete=models.CASCADE, related_name='negotiations')
    initiated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='initiated_negotiations')
    proposed_price = models.DecimalField(max_digits=10, decimal_places=2)
    proposed_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='open')
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']


class NegotiationMessage(models.Model):
    """Legacy model — kept for backward compat. Phase 08 uses OfferRevision."""
    negotiation = models.ForeignKey(PriceNegotiation, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='negotiation_messages')
    message = models.TextField()
    proposed_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


# ─── Phase 08 — Buyer Offer & Negotiation ─────────────────────────────────────

class BuyerOffer(models.Model):
    """
    Negotiation thread between a buyer and an FPO.
    Can be initiated by either party:
      - FPO responding to a buyer requirement
      - Buyer making a direct offer against FPO inventory
    Each round of negotiation is stored as an immutable OfferRevision.
    """
    OFFER_TYPE_CHOICES = [
        ('requirement_response', 'FPO Response to Buyer Requirement'),
        ('direct_offer', 'Buyer Direct Offer on FPO Inventory'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Pending — Awaiting Response'),
        ('countered', 'Countered'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('withdrawn', 'Withdrawn'),
        ('expired', 'Expired'),
        ('order_created', 'Purchase Order Created'),
    ]

    offer_type = models.CharField(max_length=25, choices=OFFER_TYPE_CHOICES)
    # Parties
    buyer = models.ForeignKey(BuyerProfile, on_delete=models.CASCADE, related_name='offers')
    fpo = models.ForeignKey('fpo.FPOProfile', on_delete=models.CASCADE, related_name='buyer_offers')
    # Source — one of these must be set
    requirement = models.ForeignKey(
        BuyerRequirement, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='offers'
    )
    # Produce details (snapshot at offer creation)
    crop_variety = models.ForeignKey('marketplace.CropVariety', on_delete=models.PROTECT, related_name='buyer_offers')
    grade = models.CharField(max_length=20, blank=True)
    unit = models.CharField(max_length=10, default='kg')
    # Inventory references — FPO lot IDs that back this offer
    inventory_lot_ids = models.JSONField(default=list, blank=True,
                                         help_text='FPOInventoryLot PKs backing this offer')
    # Current agreed state (updated on each revision)
    current_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    current_price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    current_total_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # Whose turn it is to respond
    last_action_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='last_offer_actions'
    )
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='pending')
    expires_at = models.DateTimeField(null=True, blank=True)
    # Idempotency guard — order created exactly once
    order_created = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.current_quantity and self.current_price_per_unit:
            self.current_total_value = self.current_quantity * self.current_price_per_unit
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Offer {self.id}: {self.buyer} ↔ {self.fpo} ({self.status})"


class OfferRevision(models.Model):
    """
    Immutable record of each offer round.
    Never updated after creation — append-only negotiation history.
    """
    SUBMITTED_BY_CHOICES = [
        ('buyer', 'Buyer'),
        ('fpo', 'FPO'),
    ]
    ACTION_CHOICES = [
        ('initial_offer', 'Initial Offer'),
        ('counter_offer', 'Counter Offer'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('withdrawn', 'Withdrawn'),
    ]

    offer = models.ForeignKey(BuyerOffer, on_delete=models.CASCADE, related_name='revisions')
    revision_number = models.PositiveIntegerField(help_text='1-based, increments per offer')
    submitted_by_role = models.CharField(max_length=5, choices=SUBMITTED_BY_CHOICES)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='offer_revisions'
    )
    action = models.CharField(max_length=15, choices=ACTION_CHOICES)
    # Snapshot of terms at this revision
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit = models.CharField(max_length=10, default='kg')
    price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    total_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    commercial_terms = models.TextField(blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    # Reference to previous revision
    previous_revision = models.ForeignKey(
        'self', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='next_revisions'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['offer', 'revision_number']
        unique_together = [('offer', 'revision_number')]

    def save(self, *args, **kwargs):
        if self.quantity and self.price_per_unit:
            self.total_value = self.quantity * self.price_per_unit
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Offer {self.offer_id} Rev {self.revision_number} by {self.submitted_by_role}"


class BulkPurchaseOrder(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('reserved', 'Inventory Reserved'),
        ('fulfilling', 'Fulfillment In Progress'),
        ('partially_dispatched', 'Partially Dispatched'),
        ('dispatched', 'Fully Dispatched'),
        ('partially_delivered', 'Partially Delivered'),
        ('delivered', 'Fully Delivered'),
        ('cancelled', 'Cancelled'),
        ('refunded', 'Refunded'),
    ]

    order_id = models.CharField(max_length=20, unique=True, editable=False)
    buyer = models.ForeignKey(BuyerProfile, on_delete=models.CASCADE, related_name='bulk_orders')
    fpo = models.ForeignKey('fpo.FPOProfile', on_delete=models.SET_NULL, null=True, blank=True, related_name='bulk_orders')
    crop_variety = models.ForeignKey('marketplace.CropVariety', on_delete=models.PROTECT, related_name='bulk_orders')
    grade = models.CharField(max_length=20, blank=True)
    total_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit = models.CharField(max_length=10, default='kg')
    agreed_price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default='pending')
    delivery_address = models.TextField(blank=True)
    commercial_terms = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    # Negotiation traceability
    offer = models.OneToOneField(
        BuyerOffer, on_delete=models.PROTECT,
        null=True, blank=True, related_name='purchase_order'
    )
    confirmed_revision = models.ForeignKey(
        OfferRevision, on_delete=models.PROTECT,
        null=True, blank=True, related_name='purchase_orders'
    )
    # Cancellation audit
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='cancelled_bulk_orders'
    )
    cancel_reason = models.TextField(blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Reservation guard — released exactly once
    reservation_released = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.order_id:
            super().save(*args, **kwargs)
            self.order_id = f'MKB{10000000 + self.pk}'
            BulkPurchaseOrder.objects.filter(pk=self.pk).update(order_id=self.order_id)
            return
        if self.total_quantity and self.agreed_price_per_unit:
            self.total_amount = self.total_quantity * self.agreed_price_per_unit
        super().save(*args, **kwargs)

    def __str__(self):
        return self.order_id


class BulkOrderAllocation(models.Model):
    """
    Legacy: links bulk order to VillageCollectionItem.
    Phase 08 uses PurchaseOrderLotAllocation for FPOInventoryLot.
    """
    bulk_order = models.ForeignKey(BulkPurchaseOrder, on_delete=models.CASCADE, related_name='allocations')
    collection_item = models.ForeignKey(VillageCollectionItem, on_delete=models.PROTECT, related_name='bulk_allocations')
    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='bulk_allocations')
    allocated_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    farmer_payment_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.bulk_order.order_id} - {self.farmer} ({self.allocated_quantity})"


class PurchaseOrderLotAllocation(models.Model):
    """
    Phase 08: links a confirmed BulkPurchaseOrder to specific FPOInventoryLots.
    Preserves full source traceability: order → lot → collection item → farmer.
    Sum of reserved_quantity across allocations == order.total_quantity.
    """
    order = models.ForeignKey(BulkPurchaseOrder, on_delete=models.CASCADE, related_name='lot_allocations')
    lot = models.ForeignKey('fpo.FPOInventoryLot', on_delete=models.PROTECT, related_name='order_allocations')
    reserved_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    released_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0,
                                            help_text='Released back on cancellation')
    dispatched_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0,
                                              help_text='Set in next phase on dispatch')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = [('order', 'lot')]

    def __str__(self):
        return f"{self.order.order_id} → Lot {self.lot_id} ({self.reserved_quantity})"


class BuyerVerificationHistory(models.Model):
    """Immutable audit trail for every admin decision on a BuyerProfile."""
    ACTION_CHOICES = [
        ('submitted', 'Submitted for Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('suspended', 'Suspended'),
        ('correction_required', 'Correction Required'),
        ('under_review', 'Placed Under Review'),
    ]

    buyer = models.ForeignKey(BuyerProfile, on_delete=models.CASCADE, related_name='verification_history')
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    previous_status = models.CharField(max_length=20, blank=True)
    new_status = models.CharField(max_length=20)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='buyer_verification_actions'
    )
    remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.buyer} {self.action} by {self.actor}"


class DispatchRecord(models.Model):
    """
    Phase 09: FPO records a dispatch against a confirmed purchase order.
    Multiple dispatches per order are supported (partial fulfillment).
    Linked to PurchaseOrderLotAllocation for full inventory traceability.
    """
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('dispatched', 'Dispatched'),
        ('in_transit', 'In Transit'),
        ('delivered', 'Delivered'),
        ('failed', 'Failed'),
    ]

    bulk_order = models.ForeignKey(BulkPurchaseOrder, on_delete=models.CASCADE, related_name='dispatches')
    dispatch_reference = models.CharField(max_length=30, unique=True, blank=True, db_index=True)
    dispatched_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit = models.CharField(max_length=10, default='kg')
    dispatch_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='dispatched')
    vehicle_number = models.CharField(max_length=20, blank=True)
    driver_name = models.CharField(max_length=100, blank=True)
    driver_phone = models.CharField(max_length=15, blank=True)
    dispatch_remarks = models.TextField(blank=True)
    notes = models.TextField(blank=True)  # kept for DB backward compat
    dispatched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='dispatches'
    )
    dispatched_at = models.DateTimeField(auto_now_add=True)
    # Idempotency guard
    inventory_deducted = models.BooleanField(default=False,
                                             help_text='Guard: inventory deducted exactly once')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-dispatched_at']

    def save(self, *args, **kwargs):
        if not self.dispatch_reference:
            super().save(*args, **kwargs)
            self.dispatch_reference = f'MKD{10000000 + self.pk}'
            DispatchRecord.objects.filter(pk=self.pk).update(
                dispatch_reference=self.dispatch_reference
            )
            return
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.dispatch_reference or self.pk} — {self.bulk_order.order_id}"


class OrderDispatchAllocation(models.Model):
    """
    Phase 09: links a DispatchRecord to specific PurchaseOrderLotAllocations.
    Preserves farmer-level traceability through dispatch:
      DispatchRecord → OrderDispatchAllocation → PurchaseOrderLotAllocation
        → FPOInventoryLot → FPOCollectionItem → VillageCollectionItem → Farmer
    """
    dispatch = models.ForeignKey(DispatchRecord, on_delete=models.CASCADE,
                                 related_name='lot_allocations')
    order_allocation = models.ForeignKey(PurchaseOrderLotAllocation, on_delete=models.PROTECT,
                                         related_name='dispatch_allocations')
    dispatched_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        unique_together = [('dispatch', 'order_allocation')]

    def __str__(self):
        return (f"{self.dispatch.dispatch_reference} → "
                f"Lot {self.order_allocation.lot_id} ({self.dispatched_quantity})")


class DeliveryRecord(models.Model):
    """
    Phase 09: delivery confirmation against a specific dispatch.
    ForeignKey (not OneToOne) to support partial delivery per dispatch.
    Buyer confirms receipt; FPO can also update delivery status.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('partial', 'Partially Delivered'),
        ('delivered', 'Delivered'),
        ('rejected', 'Rejected at Delivery'),
    ]

    dispatch = models.ForeignKey(DispatchRecord, on_delete=models.CASCADE,
                                 related_name='deliveries', null=True)
    received_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit = models.CharField(max_length=10, default='kg')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='delivered')
    delivery_date = models.DateField(null=True, blank=True)
    delivery_remarks = models.TextField(blank=True)
    confirmed_by_buyer = models.BooleanField(default=False)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='deliveries'
    )
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-received_at']

    def __str__(self):
        return f"Delivery for {self.dispatch.bulk_order.order_id} ({self.received_quantity})"


# ─── Dealer-Assisted Farmer Onboarding ────────────────────────────────────────

class FarmerInvitation(models.Model):
    """
    Dealer-initiated farmer onboarding record.
    Does NOT create a farmer account — sends an invitation.
    Farmer must complete OTP verification independently.
    Records which dealer initiated the onboarding and into which village.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending — Farmer Not Registered'),
        ('registered', 'Farmer Registered'),
        ('mapped', 'Farmer Mapped to Dealer'),
        ('cancelled', 'Cancelled'),
    ]

    dealer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='farmer_invitations'
    )
    village = models.ForeignKey(
        'locations.Village', on_delete=models.PROTECT,
        related_name='farmer_invitations'
    )
    # Farmer details entered by dealer — not a User FK until farmer registers
    farmer_name = models.CharField(max_length=100)
    farmer_phone = models.CharField(max_length=15, db_index=True)
    farmer_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='dealer_invitations'
    )
    # Optional farm info
    land_area_acres = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    crops_cultivated = models.JSONField(default=list, blank=True)
    notes = models.TextField(blank=True)

    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='pending')
    invited_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-invited_at']
        # One active invitation per phone per dealer
        unique_together = [('dealer', 'farmer_phone')]

    def __str__(self):
        return f"{self.dealer} invited {self.farmer_name} ({self.farmer_phone}) → {self.village.name}"
