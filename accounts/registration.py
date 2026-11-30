"""
Phase 03 — Role-specific registration profiles.
Each profile is linked to a User and a UserRole entry.
Existing FPOProfile and BuyerProfile in Phase 02 are reused/extended via FK.
"""
from django.db import models
from django.conf import settings


class RegistrationStatus(models.TextChoices):
    DRAFT = 'draft', 'Draft'
    SUBMITTED = 'submitted', 'Submitted'
    UNDER_REVIEW = 'under_review', 'Under Review'
    APPROVED = 'approved', 'Approved'
    REJECTED = 'rejected', 'Rejected'
    CORRECTION_REQUIRED = 'correction_required', 'Correction Required'


# ─── Farmer Registration Profile ─────────────────────────────────────────────

class FarmerProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='farmer_profile'
    )
    # Personal
    father_name = models.CharField(max_length=100, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=[('male', 'Male'), ('female', 'Female'), ('other', 'Other')], blank=True)
    profile_photo = models.ImageField(upload_to='farmer_photos/', null=True, blank=True)

    # Location (Phase 02 FKs)
    state_ref = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    district_ref = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    mandal_ref = models.ForeignKey('locations.Mandal', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    village_ref = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='farmer_profiles')
    full_address = models.TextField(blank=True)
    pincode = models.CharField(max_length=10, blank=True)

    # Land & Crops
    land_area_acres = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    land_ownership = models.CharField(max_length=20, choices=[('owned', 'Owned'), ('leased', 'Leased'), ('both', 'Both')], blank=True)
    crops_cultivated = models.JSONField(default=list, blank=True, help_text='List of crop names')
    irrigation_type = models.CharField(max_length=50, blank=True)

    # Registration
    status = models.CharField(max_length=20, choices=RegistrationStatus.choices, default=RegistrationStatus.DRAFT)
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_farmer_profiles'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Farmer: {self.user}"


# ─── Dealer Registration Profile ─────────────────────────────────────────────

class DealerProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='dealer_profile'
    )
    # Business
    business_name = models.CharField(max_length=200, blank=True)
    business_type = models.CharField(max_length=50, blank=True)
    gst_number = models.CharField(max_length=20, blank=True)
    pan_number = models.CharField(max_length=15, blank=True)

    # Location
    state_ref = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    district_ref = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    mandal_ref = models.ForeignKey('locations.Mandal', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    village_ref = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='dealer_profiles')
    business_address = models.TextField(blank=True)
    pincode = models.CharField(max_length=10, blank=True)

    # Service villages requested (admin assigns actual DealerVillageMapping)
    requested_villages = models.ManyToManyField('locations.Village', blank=True, related_name='dealer_requests')

    # Profile photo
    profile_photo = models.ImageField(upload_to='dealer_photos/', null=True, blank=True)

    # Registration
    status = models.CharField(max_length=20, choices=RegistrationStatus.choices, default=RegistrationStatus.DRAFT)
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_dealer_profiles'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Dealer: {self.business_name or self.user}"


# ─── Seller Registration Profile ─────────────────────────────────────────────

class SellerProfile(models.Model):
    SELLER_TYPE_CHOICES = [
        ('individual', 'Individual'),
        ('organization', 'Organization / Company'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='seller_profile'
    )
    seller_type = models.CharField(max_length=15, choices=SELLER_TYPE_CHOICES, default='individual')
    business_name = models.CharField(max_length=200, blank=True)
    contact_person = models.CharField(max_length=100, blank=True)
    alternate_phone = models.CharField(max_length=15, blank=True)
    email = models.EmailField(blank=True)

    # Location
    state_ref = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    district_ref = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    mandal_ref = models.ForeignKey('locations.Mandal', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    village_ref = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='seller_profiles')
    business_address = models.TextField(blank=True)
    pincode = models.CharField(max_length=10, blank=True)

    # Business details
    gst_number = models.CharField(max_length=20, blank=True)
    pan_number = models.CharField(max_length=15, blank=True)
    product_categories = models.JSONField(default=list, blank=True, help_text='List of InputCategory IDs')

    # Bank / settlement (stored encrypted in production via env-level encryption)
    bank_account_number = models.CharField(max_length=25, blank=True)
    bank_ifsc = models.CharField(max_length=15, blank=True)
    bank_name = models.CharField(max_length=100, blank=True)
    upi_id = models.CharField(max_length=100, blank=True)

    profile_photo = models.ImageField(upload_to='seller_photos/', null=True, blank=True)

    # Registration
    status = models.CharField(max_length=20, choices=RegistrationStatus.choices, default=RegistrationStatus.DRAFT)
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_seller_profiles'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Seller: {self.business_name or self.user}"


# ─── Operator Registration Profile (extends existing Machine/KYC) ─────────────

class OperatorProfile(models.Model):
    """
    Extends existing operator registration.
    Existing Machine model and KYCDocument remain unchanged.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='operator_profile'
    )
    # Location (Phase 02 FKs — existing state/district on User preserved)
    state_ref = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    district_ref = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    mandal_ref = models.ForeignKey('locations.Mandal', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    village_ref = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='operator_profiles')

    # Service area
    service_radius_km = models.PositiveSmallIntegerField(default=30)
    service_villages = models.ManyToManyField('locations.Village', blank=True, related_name='operator_service_areas')

    # Experience
    experience_years = models.PositiveSmallIntegerField(default=0)
    has_license = models.BooleanField(default=False)
    license_number = models.CharField(max_length=50, blank=True)

    profile_photo = models.ImageField(upload_to='operator_photos/', null=True, blank=True)

    # Registration
    status = models.CharField(max_length=20, choices=RegistrationStatus.choices, default=RegistrationStatus.DRAFT)
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_operator_profiles'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Operator: {self.user}"


# ─── Registration Document (unified across all roles) ─────────────────────────

class RegistrationDocument(models.Model):
    """
    Unified document model for Phase 03 role registrations.
    Separate from existing KYCDocument (which handles operator/farmer KYC).
    """
    DOC_TYPE_CHOICES = [
        ('aadhaar', 'Aadhaar Card'),
        ('pan', 'PAN Card'),
        ('driving_license', 'Driving License'),
        ('gst', 'GST Certificate'),
        ('trade_license', 'Trade License'),
        ('fpo_registration', 'FPO Registration Certificate'),
        ('bank_statement', 'Bank Statement'),
        ('land_record', 'Land Record / Patta'),
        ('profile_photo', 'Profile Photograph'),
        ('other', 'Other Document'),
    ]
    STATUS_CHOICES = [
        ('not_submitted', 'Not Submitted'),
        ('pending', 'Pending Review'),
        ('under_review', 'Under Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('resubmission_required', 'Resubmission Required'),
    ]
    ROLE_CHOICES = [
        ('farmer', 'Farmer'),
        ('dealer', 'Dealer'),
        ('fpo', 'FPO'),
        ('seller', 'Seller'),
        ('buyer', 'Buyer'),
        ('operator', 'Operator'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='registration_documents')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    doc_type = models.CharField(max_length=20, choices=DOC_TYPE_CHOICES)
    doc_number = models.CharField(max_length=50, blank=True)
    doc_file = models.ImageField(upload_to='registration_docs/')
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default='pending')
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_documents'
    )

    class Meta:
        ordering = ['-uploaded_at']
        # One document per type per role per user
        unique_together = [('user', 'role', 'doc_type')]

    def __str__(self):
        return f"{self.user} — {self.role}/{self.doc_type} ({self.status})"


# ─── Role Application (additional role request) ───────────────────────────────

class RoleApplication(models.Model):
    """
    A user requests an additional role.
    Admin approves/rejects → UserRole entry is created/updated.
    Privileged roles (admin, manager) cannot be self-applied.
    """
    RESTRICTED_ROLES = {'admin', 'manager'}

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='role_applications')
    requested_role = models.CharField(max_length=15, choices=[
        ('farmer', 'Farmer'),
        ('dealer', 'Dealer'),
        ('fpo', 'FPO'),
        ('seller', 'Agricultural Input Seller'),
        ('buyer', 'Bulk Buyer'),
        ('operator', 'Machinery Operator'),
    ])
    status = models.CharField(max_length=20, choices=RegistrationStatus.choices, default=RegistrationStatus.SUBMITTED)
    motivation = models.TextField(blank=True, help_text='Why the user wants this role')
    admin_remarks = models.TextField(blank=True)
    rejection_reason = models.TextField(blank=True)
    applied_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_role_applications'
    )

    class Meta:
        ordering = ['-applied_at']
        # One active application per role per user
        unique_together = [('user', 'requested_role')]

    def __str__(self):
        return f"{self.user} → {self.requested_role} ({self.status})"
