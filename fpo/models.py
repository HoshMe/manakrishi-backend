from django.db import models
from django.conf import settings
from django.db import transaction


class FPOProfile(models.Model):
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
    ORG_TYPE_CHOICES = [
        ('fpc', 'Farmer Producer Company'),
        ('cooperative', 'Cooperative Society'),
        ('ngo', 'NGO / Trust'),
        ('other', 'Other'),
    ]

    contact_person = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='fpo_profile')
    name = models.CharField(max_length=200)
    registration_number = models.CharField(max_length=100, unique=True, blank=True)
    org_type = models.CharField(max_length=15, choices=ORG_TYPE_CHOICES, blank=True)
    state = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=10, blank=True)

    # Phase 02 location FKs
    state_ref = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    district_ref = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    mandal_ref = models.ForeignKey('locations.Mandal', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    village_ref = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='fpo_profiles')

    # Representative
    representative_name = models.CharField(max_length=100, blank=True)
    representative_phone = models.CharField(max_length=15, blank=True)
    representative_designation = models.CharField(max_length=100, blank=True)

    # Proposed operating villages
    proposed_villages = models.ManyToManyField('locations.Village', blank=True, related_name='fpo_proposals')

    # Registration
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_fpo_profiles'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class FPODocument(models.Model):
    DOC_TYPE_CHOICES = [
        ('registration', 'Registration Certificate'),
        ('pan', 'PAN Card'),
        ('bank', 'Bank Details'),
        ('other', 'Other'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    fpo = models.ForeignKey(FPOProfile, on_delete=models.CASCADE, related_name='documents')
    doc_type = models.CharField(max_length=20, choices=DOC_TYPE_CHOICES)
    doc_image = models.ImageField(upload_to='fpo_documents/')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    remarks = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']


class FPOVillageMapping(models.Model):
    fpo = models.ForeignKey(FPOProfile, on_delete=models.CASCADE, related_name='village_mappings')
    village = models.ForeignKey('locations.Village', on_delete=models.CASCADE, related_name='fpo_mappings')
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('fpo', 'village')]

    def __str__(self):
        return f"{self.fpo.name} → {self.village.name}"


class FPODealerMapping(models.Model):
    fpo = models.ForeignKey(FPOProfile, on_delete=models.CASCADE, related_name='dealer_mappings')
    dealer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='fpo_mappings')
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('fpo', 'dealer')]

    def __str__(self):
        return f"{self.fpo.name} → {self.dealer}"


class FPOCollection(models.Model):
    """FPO-level consolidation of village collection orders / dealer handover container."""
    STATUS_CHOICES = [
        ('open', 'Open — Pending Receipt'),
        ('receiving', 'Receiving'),
        ('received', 'Received — Pending Inspection'),
        ('inspecting', 'Under Inspection'),
        ('partially_accepted', 'Partially Accepted'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('finalized', 'Finalized — Stock Generated'),
        ('consolidated', 'Consolidated'),
        ('dispatched', 'Dispatched'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    fpo = models.ForeignKey(FPOProfile, on_delete=models.CASCADE, related_name='collections')
    crop_variety = models.ForeignKey('marketplace.CropVariety', on_delete=models.PROTECT, related_name='fpo_collections')
    collection_date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    total_quantity = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    unit = models.CharField(max_length=10, default='kg')
    notes = models.TextField(blank=True)

    # Receipt lifecycle
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='fpo_receipts'
    )
    received_at = models.DateTimeField(null=True, blank=True)
    receipt_finalized = models.BooleanField(default=False, help_text='Guard: stock generated exactly once')
    finalized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='fpo_finalizations'
    )
    finalized_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.fpo.name} - {self.crop_variety.name} ({self.collection_date})"


class FPOCollectionItem(models.Model):
    """
    Individual farmer-level item within an FPO collection/handover.
    References the original VillageCollectionItem — never replaces it.
    farmer_agreed_price is read-only after creation.
    """
    STATUS_CHOICES = [
        ('pending', 'Pending Receipt'),
        ('received', 'Received'),
        ('inspecting', 'Under Inspection'),
        ('accepted', 'Accepted'),
        ('partially_accepted', 'Partially Accepted'),
        ('rejected', 'Rejected'),
        ('collected', 'Collected'),   # legacy
        ('verified', 'Verified'),     # legacy
    ]

    fpo_collection = models.ForeignKey(FPOCollection, on_delete=models.CASCADE, related_name='items')
    village_collection_item = models.ForeignKey(
        'buyers.VillageCollectionItem', on_delete=models.PROTECT,
        related_name='fpo_items', null=True, blank=True
    )
    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='fpo_collection_items')
    produce_listing = models.ForeignKey('marketplace.ProduceListing', on_delete=models.PROTECT, related_name='fpo_items')

    # Quantities — all preserved separately
    listed_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    collected_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0,
                                             help_text='Dealer-reported accepted quantity')
    fpo_received_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0,
                                                help_text='Physically received by FPO')
    fpo_accepted_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0,
                                                help_text='FPO accepted after inspection')
    fpo_rejected_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0,
                                                help_text='FPO rejected after inspection')
    verified_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)  # legacy
    unit = models.CharField(max_length=10, default='kg')

    # Price — immutable after creation, never modified by FPO
    farmer_agreed_price = models.DecimalField(max_digits=10, decimal_places=2)

    # Inspection
    grade_observed = models.CharField(max_length=20, blank=True)
    inspection_notes = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    weighing_slip_ref = models.CharField(max_length=100, blank=True)
    weighing_photo = models.ImageField(upload_to='fpo_weighing/', null=True, blank=True)
    weighed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='fpo_weighed_items'
    )
    weighed_at = models.DateTimeField(null=True, blank=True)

    # Idempotency guard
    stock_generated = models.BooleanField(default=False, help_text='Inventory lot created exactly once')

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.fpo_collection} - {self.farmer} ({self.fpo_received_quantity})"


# ─── Phase 07 — Warehouse & Inventory ────────────────────────────────────────

class FPOWarehouse(models.Model):
    fpo = models.ForeignKey(FPOProfile, on_delete=models.CASCADE, related_name='warehouses')
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=20, blank=True)
    location = models.TextField(blank=True)
    village = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='fpo_warehouses')
    capacity_tonnes = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        unique_together = [('fpo', 'code')]

    def __str__(self):
        return f"{self.fpo.name} — {self.name}"


class FPOInventoryLot(models.Model):
    """
    Traceable inventory lot created from an accepted FPOCollectionItem.
    Retains full source chain: FPOCollectionItem → VillageCollectionItem → farmer.
    Never merges incompatible grades or units.
    """
    STATUS_CHOICES = [
        ('available', 'Available'),
        ('reserved', 'Reserved'),
        ('dispatched', 'Dispatched'),
        ('damaged', 'Damaged'),
        ('lost', 'Lost'),
        ('adjusted', 'Adjusted'),
    ]

    fpo = models.ForeignKey(FPOProfile, on_delete=models.CASCADE, related_name='inventory_lots')
    warehouse = models.ForeignKey(FPOWarehouse, on_delete=models.PROTECT, related_name='lots', null=True, blank=True)
    fpo_collection_item = models.OneToOneField(
        FPOCollectionItem, on_delete=models.PROTECT,
        related_name='inventory_lot', null=True, blank=True
    )

    # Source traceability
    crop_variety = models.ForeignKey('marketplace.CropVariety', on_delete=models.PROTECT, related_name='fpo_lots')
    grade = models.CharField(max_length=20, blank=True)
    unit = models.CharField(max_length=10, default='kg')
    source_village = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='fpo_lots')
    source_farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='fpo_lots')
    source_dealer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='fpo_dealer_lots')
    farmer_agreed_price = models.DecimalField(max_digits=10, decimal_places=2, help_text='Immutable — from original collection')

    # Quantities
    received_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    available_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    reserved_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    dispatched_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    damaged_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='available')
    receipt_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.fpo.name} — {self.crop_variety.name} {self.grade} {self.available_quantity}{self.unit}"


class FPOStockMovement(models.Model):
    """
    Immutable audit record for every inventory change.
    Every quantity change on FPOInventoryLot must produce one record.
    """
    MOVEMENT_CHOICES = [
        ('receipt', 'Receipt'),
        ('reservation', 'Reservation'),
        ('reservation_release', 'Reservation Release'),
        ('dispatch', 'Dispatch'),
        ('damage', 'Damage'),
        ('loss', 'Loss'),
        ('adjustment', 'Authorized Adjustment'),
        ('transfer_out', 'Transfer Out'),
        ('transfer_in', 'Transfer In'),
    ]

    lot = models.ForeignKey(FPOInventoryLot, on_delete=models.PROTECT, related_name='movements')
    movement_type = models.CharField(max_length=20, choices=MOVEMENT_CHOICES)
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    unit = models.CharField(max_length=10, default='kg')
    quantity_before = models.DecimalField(max_digits=10, decimal_places=2)
    quantity_after = models.DecimalField(max_digits=10, decimal_places=2)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='fpo_stock_movements')
    reason = models.TextField(blank=True)
    reference_id = models.CharField(max_length=100, blank=True, help_text='handover id, order id, etc.')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.lot} {self.movement_type} {self.quantity}"
