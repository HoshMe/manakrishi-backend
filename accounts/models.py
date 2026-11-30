from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    ROLE_CHOICES = [
        ('farmer', 'Farmer'),
        ('operator', 'Operator'),
        ('dealer', 'Dealer'),
        ('manager', 'Area Manager'),
        ('admin', 'Admin'),
    ]

    phone = models.CharField(max_length=15, unique=True, null=True, blank=True)
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='farmer')
    push_token = models.CharField(max_length=255, blank=True, default='')
    language = models.CharField(max_length=5, default='en')
    location_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    location_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    address = models.TextField(blank=True)
    state = models.CharField(max_length=50, blank=True)
    district = models.CharField(max_length=50, blank=True)
    services = models.JSONField(default=list, blank=True)
    login_methods = models.JSONField(default=list, blank=True)
    biometric_devices = models.JSONField(default=list, blank=True)
    is_on_duty = models.BooleanField(default=False)
    is_verified = models.BooleanField(default=False)
    needs_license = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = ['username']

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = 'admin'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_full_name()} ({self.role})"


class OTP(models.Model):
    phone = models.CharField(max_length=15)
    otp = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    resend_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']


class LoginAttempt(models.Model):
    """Track failed login attempts per phone for rate limiting."""
    phone = models.CharField(max_length=15, db_index=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    last_attempt_at = models.DateTimeField(auto_now=True)
    locked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-last_attempt_at']

    def __str__(self):
        return f"{self.phone} — {self.attempt_count} attempts"


class Address(models.Model):
    user = models.ForeignKey('User', on_delete=models.CASCADE, related_name='saved_addresses')
    address = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user} - {self.address[:50]}"


class KYCDocument(models.Model):
    DOC_TYPE_CHOICES = [
        ('aadhaar', 'Aadhaar Card'),
        ('pan', 'PAN Card'),
        ('driving_license', 'Driving License'),
        ('gst', 'GST Certificate'),
        ('trade_license', 'Trade License'),
        ('fpo_registration', 'FPO Registration Certificate'),
        ('bank_statement', 'Bank Statement'),
        ('land_record', 'Land Record / Patta'),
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

    user = models.ForeignKey('User', on_delete=models.CASCADE, related_name='kyc_documents')
    doc_type = models.CharField(max_length=20, choices=DOC_TYPE_CHOICES)
    doc_number = models.CharField(max_length=20, blank=True)
    doc_image = models.ImageField(upload_to='kyc_documents/')
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default='pending')
    remarks = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-uploaded_at']
        unique_together = ['user', 'doc_type']

    def __str__(self):
        return f"{self.user} - {self.get_doc_type_display()} ({self.status})"


class Machine(models.Model):
    MACHINE_TYPE_CHOICES = [
        ('drone', 'Drone'),
        ('tractor', 'Tractor'),
        ('harvester', 'Harvester'),
        ('rotavator', 'Rotavator'),
        ('seed_drill', 'Seed Drill'),
        ('water_tanker', 'Water Tanker'),
        ('cultivator', 'Cultivator'),
        ('fertilizer_sprayer', 'Fertilizer Sprayer'),
    ]
    PRICING_UNIT_CHOICES = [
        ('per_acre', 'Per Acre'),
        ('per_hour', 'Per Hour'),
        ('per_day', 'Per Day'),
        ('per_trip', 'Per Trip'),
    ]
    AVAILABILITY_STATUS_CHOICES = [
        ('available', 'Available'),
        ('unavailable', 'Unavailable'),
        ('booked', 'Currently Booked'),
    ]

    operator = models.ForeignKey('User', on_delete=models.CASCADE, related_name='machines')
    machine_type = models.CharField(max_length=30, choices=MACHINE_TYPE_CHOICES)
    # Extended fields — Phase 11
    brand = models.CharField(max_length=100, blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    registration_number = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    specifications = models.TextField(blank=True, help_text='Capacity, HP, tank size, etc.')
    manufacturing_year = models.PositiveSmallIntegerField(null=True, blank=True)
    rental_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    pricing_unit = models.CharField(max_length=10, choices=PRICING_UNIT_CHOICES, default='per_acre')
    operating_state = models.CharField(max_length=100, blank=True)
    operating_district = models.CharField(max_length=100, blank=True)
    availability_status = models.CharField(
        max_length=15, choices=AVAILABILITY_STATUS_CHOICES, default='available'
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['machine_type']

    def __str__(self):
        return f"{self.operator} - {self.get_machine_type_display()} ({self.brand or 'No brand'})"


class MachinePhoto(models.Model):
    """Machine photographs — multiple per machine."""
    machine = models.ForeignKey(Machine, on_delete=models.CASCADE, related_name='photos')
    photo = models.ImageField(upload_to='machine_photos/')
    caption = models.CharField(max_length=200, blank=True)
    is_primary = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_primary', '-uploaded_at']

    def __str__(self):
        return f"{self.machine} photo"


class MachineBlockedDate(models.Model):
    """Operator-set blocked dates — machine unavailable on these dates."""
    machine = models.ForeignKey(Machine, on_delete=models.CASCADE, related_name='blocked_dates')
    blocked_date = models.DateField()
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['blocked_date']
        unique_together = [('machine', 'blocked_date')]

    def __str__(self):
        return f"{self.machine} blocked on {self.blocked_date}"


class TrainingApplication(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('completed', 'Completed'),
    ]
    TRAINING_TYPE_CHOICES = [
        ('drone_pilot', 'Drone Pilot Certification'),
        ('pesticide', 'Pesticide Application License'),
        ('tractor', 'Tractor Operator Certification'),
    ]

    user = models.ForeignKey('User', on_delete=models.CASCADE, related_name='training_applications')
    training_type = models.CharField(max_length=20, choices=TRAINING_TYPE_CHOICES)
    preferred_date = models.DateField(null=True, blank=True)
    preferred_location = models.CharField(max_length=100, blank=True)
    experience_years = models.PositiveSmallIntegerField(default=0)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    remarks = models.TextField(blank=True)
    applied_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-applied_at']

    def __str__(self):
        return f"{self.user} - {self.get_training_type_display()} ({self.status})"
