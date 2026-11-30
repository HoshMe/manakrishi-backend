from django.contrib import admin
from .models import (
    InputCategory, AgriculturalProduct, ProductImage, ProductOrder, ProductOrderItem, ProductReview,
    CropCategory, CropVariety, ProduceListing, ProduceImage, ProducePriceHistory, ProduceStockHistory,
)


@admin.register(InputCategory)
class InputCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'is_active', 'order']
    prepopulated_fields = {'slug': ('name',)}


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1


@admin.register(AgriculturalProduct)
class AgriculturalProductAdmin(admin.ModelAdmin):
    list_display = ['name', 'seller', 'category', 'price_per_unit', 'stock_quantity', 'status']
    list_filter = ['status', 'category', 'state']
    search_fields = ['name', 'seller__phone', 'seller__first_name']
    inlines = [ProductImageInline]


class ProductOrderItemInline(admin.TabularInline):
    model = ProductOrderItem
    extra = 0
    readonly_fields = ['total_price']


@admin.register(ProductOrder)
class ProductOrderAdmin(admin.ModelAdmin):
    list_display = ['order_id', 'buyer', 'seller', 'total_amount', 'status', 'created_at']
    list_filter = ['status']
    inlines = [ProductOrderItemInline]


@admin.register(CropCategory)
class CropCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'is_active', 'order']
    prepopulated_fields = {'slug': ('name',)}


@admin.register(CropVariety)
class CropVarietyAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'local_name', 'is_active']
    list_filter = ['category', 'is_active']
    search_fields = ['name', 'local_name']


class ProduceImageInline(admin.TabularInline):
    model = ProduceImage
    extra = 1


@admin.register(ProduceListing)
class ProduceListingAdmin(admin.ModelAdmin):
    list_display = ['farmer', 'crop_variety', 'available_quantity', 'unit', 'farmer_asking_price', 'grade', 'status', 'district']
    list_filter = ['status', 'grade', 'crop_variety__category']
    search_fields = ['farmer__phone', 'farmer__first_name', 'district']
    inlines = [ProduceImageInline]
