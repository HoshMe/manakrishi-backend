from django.db import models
from django.conf import settings


class Booking(models.Model):
    SERVICE_CHOICES = [
        ('drone_spraying', 'Drone Spraying'),
        ('tractor_rental', 'Tractor Rental'),
        ('rotavator', 'Rotavator'),
        ('harvester', 'Harvester'),
        ('seed_drill', 'Seed Drill'),
        ('water_tanker', 'Water Tanker'),
        ('cultivator', 'Cultivator'),
        ('fertilizer_spraying', 'Fertilizer Spraying'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('operator_assigned', 'Operator Assigned'),
        ('on_the_way', 'On The Way'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    booking_id = models.CharField(max_length=20, unique=True, editable=False)
    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='bookings')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_bookings')
    dealer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='dealer_bookings')
    booked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='proxy_bookings', help_text='Set when operator/manager books on behalf of farmer')
    # Phase 11 — machine reference
    machine = models.ForeignKey(
        'accounts.Machine', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='bookings',
        help_text='Specific machine booked (optional — may be assigned later)'
    )

    service = models.CharField(max_length=30, choices=SERVICE_CHOICES)
    crop = models.CharField(max_length=50)
    area_acres = models.DecimalField(max_digits=6, decimal_places=2)
    scheduled_date = models.DateField()
    scheduled_time = models.CharField(max_length=50)
    # Phase 11 — rental period (required for overlap prevention)
    rental_start = models.DateTimeField(
        null=True, blank=True,
        help_text='Rental start datetime — used for overlap prevention'
    )
    rental_end = models.DateTimeField(
        null=True, blank=True,
        help_text='Rental end datetime — used for overlap prevention'
    )
    location_address = models.TextField()
    location_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    location_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    field_photo = models.ImageField(upload_to='field_photos/', blank=True)
    spray_type = models.CharField(max_length=50, blank=True)
    delivery_address = models.TextField(blank=True)
    invoice_address = models.TextField(blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    commission_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    # Phase 11 — handover/return
    handover_at = models.DateTimeField(null=True, blank=True, help_text='When machine was handed over to farmer')
    handover_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='handover_bookings'
    )
    returned_at = models.DateTimeField(null=True, blank=True, help_text='When machine was returned / service completed')
    operator_notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.booking_id:
            last = Booking.objects.order_by('-id').first()
            num = (last.id + 1) if last else 1
            self.booking_id = f'MK{10000000 + num}'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.booking_id} - {self.get_service_display()}"


class Rating(models.Model):
    booking = models.OneToOneField('Booking', on_delete=models.CASCADE, related_name='rating')
    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='given_ratings')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='received_ratings')
    rating = models.IntegerField()  # 1-5
    review = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.booking.booking_id} - {self.rating} stars"


class Crop(models.Model):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    order = models.IntegerField(default=0)

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class ServicePricing(models.Model):
    service = models.CharField(max_length=30, unique=True)
    price_per_acre = models.DecimalField(max_digits=10, decimal_places=2)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.service} - ₹{self.price_per_acre}/acre"


class CommissionRule(models.Model):
    """Admin-defined commission rules per service and/or district.
    More specific rules (service + district) take priority over general ones.
    """
    service = models.CharField(max_length=30, choices=Booking.SERVICE_CHOICES, blank=True, help_text='Leave blank to apply to all services')
    district = models.CharField(max_length=100, blank=True, help_text='Leave blank to apply to all districts')
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, help_text='e.g. 10 for 10%')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-service', '-district']  # more specific first
        unique_together = [('service', 'district')]

    def __str__(self):
        svc = self.service or 'All Services'
        dist = self.district or 'All Districts'
        return f"{svc} / {dist} — {self.commission_percent}%"

    @classmethod
    def get_rate(cls, service, district):
        """Return best matching commission percent. Falls back to 10% default."""
        # Most specific: service + district
        rule = cls.objects.filter(service=service, district__iexact=district).first()
        if rule:
            return float(rule.commission_percent)
        # Service only
        rule = cls.objects.filter(service=service, district='').first()
        if rule:
            return float(rule.commission_percent)
        # District only
        rule = cls.objects.filter(service='', district__iexact=district).first()
        if rule:
            return float(rule.commission_percent)
        # Global fallback
        rule = cls.objects.filter(service='', district='').first()
        if rule:
            return float(rule.commission_percent)
        return 10.0  # default 10%
