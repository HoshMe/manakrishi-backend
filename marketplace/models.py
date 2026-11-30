from django.db import models
from django.conf import settings
from django.db import transaction


# ─── Agricultural Input Marketplace (Seller → Farmer) ─────────────────────────

class InputCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    icon = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'Input Category'
        verbose_name_plural = 'Input Categories'

    def __str__(self):
        return self.name


class AgriculturalProduct(models.Model):
    UNIT_CHOICES = [
        ('kg', 'Kilogram'),
        ('g', 'Gram'),
        ('litre', 'Litre'),
        ('ml', 'Millilitre'),
        ('bag', 'Bag'),
        ('packet', 'Packet'),
        ('piece', 'Piece'),
        ('box', 'Box'),
    ]
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('active', 'Active'),
        ('inactive', 'Inactive'),
        ('out_of_stock', 'Out of Stock'),
    ]

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='input_products')
    category = models.ForeignKey(InputCategory, on_delete=models.PROTECT, related_name='products')
    name = models.CharField(max_length=200)
    brand = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)
    unit = models.CharField(max_length=10, choices=UNIT_CHOICES, default='kg')
    price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    mrp = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    min_order_qty = models.DecimalField(max_digits=8, decimal_places=2, default=1)
    max_order_qty = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    stock_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    state = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='draft')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} by {self.seller}"

    @property
    def is_available(self):
        return self.status == 'active' and self.stock_quantity > 0


class ProductImage(models.Model):
    product = models.ForeignKey(AgriculturalProduct, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='product_images/')
    is_primary = models.BooleanField(default=False)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order']


class ProductOrder(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('processing', 'Processing'),
        ('shipped', 'Shipped'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled'),
        ('refunded', 'Refunded'),
    ]

    order_id = models.CharField(max_length=20, unique=True, editable=False)
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='product_orders')
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='received_product_orders')
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='pending')
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    delivery_address = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.order_id:
            last = ProductOrder.objects.order_by('-id').first()
            num = (last.id + 1) if last else 1
            self.order_id = f'MKP{10000000 + num}'
        super().save(*args, **kwargs)

    def __str__(self):
        return self.order_id


class ProductOrderItem(models.Model):
    order = models.ForeignKey(ProductOrder, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(AgriculturalProduct, on_delete=models.PROTECT, related_name='order_items')
    quantity = models.DecimalField(max_digits=8, decimal_places=2)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    total_price = models.DecimalField(max_digits=12, decimal_places=2)

    def save(self, *args, **kwargs):
        self.total_price = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.order.order_id} - {self.product.name}"


class ProductReview(models.Model):
    product = models.ForeignKey(AgriculturalProduct, on_delete=models.CASCADE, related_name='reviews')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='product_reviews')
    rating = models.IntegerField()  # 1-5
    review = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('product', 'reviewer')]
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.product.name} - {self.rating}★"


# ─── Farmer Produce Marketplace (Farmer → Dealer/FPO/Buyer) ───────────────────

class CropCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    icon = models.CharField(max_length=50, blank=True)
    is_active = models.BooleanField(default=True)
    order = models.IntegerField(default=0)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'Crop Category'
        verbose_name_plural = 'Crop Categories'

    def __str__(self):
        return self.name


class CropVariety(models.Model):
    category = models.ForeignKey(CropCategory, on_delete=models.CASCADE, related_name='varieties')
    name = models.CharField(max_length=100)
    local_name = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        unique_together = [('category', 'name')]

    def __str__(self):
        return f"{self.name} ({self.category.name})"


class ProduceListing(models.Model):
    UNIT_CHOICES = [
        ('kg', 'Kilogram'),
        ('quintal', 'Quintal'),
        ('tonne', 'Tonne'),
        ('bag', 'Bag'),
        ('piece', 'Piece'),
    ]
    GRADE_CHOICES = [
        ('A', 'Grade A'),
        ('B', 'Grade B'),
        ('C', 'Grade C'),
        ('ungraded', 'Ungraded'),
    ]
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('active', 'Active'),
        ('reserved', 'Reserved'),
        ('sold', 'Sold'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
    ]

    farmer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='produce_listings')
    crop_variety = models.ForeignKey(CropVariety, on_delete=models.PROTECT, related_name='listings')

    # Location — stored both as FK (normalized) and text (backward compat)
    village = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='produce_listings')
    state = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    mandal = models.CharField(max_length=100, blank=True)
    village_name = models.CharField(max_length=100, blank=True)

    available_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    reserved_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text='Quantity committed to collection orders')
    unit = models.CharField(max_length=10, choices=UNIT_CHOICES, default='kg')
    farmer_asking_price = models.DecimalField(max_digits=10, decimal_places=2, help_text='Price per unit set by farmer')
    grade = models.CharField(max_length=10, choices=GRADE_CHOICES, default='ungraded')
    harvest_date = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.farmer} - {self.crop_variety.name} ({self.available_quantity} {self.unit})"


class ProduceImage(models.Model):
    listing = models.ForeignKey(ProduceListing, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='produce_images/')
    is_primary = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_primary']


class ProducePriceHistory(models.Model):
    listing = models.ForeignKey(ProduceListing, on_delete=models.CASCADE, related_name='price_history')
    old_price = models.DecimalField(max_digits=10, decimal_places=2)
    new_price = models.DecimalField(max_digits=10, decimal_places=2)
    changed_at = models.DateTimeField(auto_now_add=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        ordering = ['-changed_at']


class ProduceStockHistory(models.Model):
    listing = models.ForeignKey(ProduceListing, on_delete=models.CASCADE, related_name='stock_history')
    old_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    new_quantity = models.DecimalField(max_digits=10, decimal_places=2)
    reason = models.CharField(max_length=200, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-changed_at']
