from rest_framework import serializers
from .models import (
    InputCategory, AgriculturalProduct, ProductImage, ProductOrder, ProductOrderItem, ProductReview,
    CropCategory, CropVariety, ProduceListing, ProduceImage, ProducePriceHistory, ProduceStockHistory,
)


class InputCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = InputCategory
        fields = ['id', 'name', 'slug', 'icon', 'description', 'is_active', 'order']


class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ['id', 'image', 'is_primary', 'order']


class AgriculturalProductSerializer(serializers.ModelSerializer):
    images = ProductImageSerializer(many=True, read_only=True)
    category_name = serializers.CharField(source='category.name', read_only=True)
    seller_name = serializers.SerializerMethodField()
    is_available = serializers.BooleanField(read_only=True)

    class Meta:
        model = AgriculturalProduct
        fields = [
            'id', 'seller', 'seller_name', 'category', 'category_name',
            'name', 'brand', 'description', 'unit', 'price_per_unit', 'mrp',
            'min_order_qty', 'max_order_qty', 'stock_quantity',
            'state', 'district', 'status', 'is_available', 'images',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'seller', 'created_at', 'updated_at']

    def get_seller_name(self, obj):
        return obj.seller.get_full_name() or obj.seller.phone


class ProductOrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)

    class Meta:
        model = ProductOrderItem
        fields = ['id', 'product', 'product_name', 'quantity', 'unit_price', 'total_price']
        read_only_fields = ['total_price']


class ProductOrderSerializer(serializers.ModelSerializer):
    items = ProductOrderItemSerializer(many=True, read_only=True)
    buyer_name = serializers.SerializerMethodField()

    class Meta:
        model = ProductOrder
        fields = [
            'id', 'order_id', 'buyer', 'buyer_name', 'seller',
            'status', 'total_amount', 'delivery_address', 'notes',
            'items', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'order_id', 'buyer', 'created_at', 'updated_at']

    def get_buyer_name(self, obj):
        return obj.buyer.get_full_name() or obj.buyer.phone


class ProductReviewSerializer(serializers.ModelSerializer):
    reviewer_name = serializers.SerializerMethodField()

    class Meta:
        model = ProductReview
        fields = ['id', 'product', 'reviewer', 'reviewer_name', 'rating', 'review', 'created_at']
        read_only_fields = ['id', 'reviewer', 'created_at']

    def get_reviewer_name(self, obj):
        return obj.reviewer.get_full_name() or obj.reviewer.phone


# ─── Farmer Produce ───────────────────────────────────────────────────────────

class CropCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = CropCategory
        fields = ['id', 'name', 'slug', 'icon', 'is_active', 'order']


class CropVarietySerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)

    class Meta:
        model = CropVariety
        fields = ['id', 'category', 'category_name', 'name', 'local_name', 'description', 'is_active']


class ProduceImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProduceImage
        fields = ['id', 'image', 'is_primary']


class ProduceListingSerializer(serializers.ModelSerializer):
    images = ProduceImageSerializer(many=True, read_only=True)
    crop_variety_name = serializers.CharField(source='crop_variety.name', read_only=True)
    crop_category_name = serializers.CharField(source='crop_variety.category.name', read_only=True)
    farmer_name = serializers.SerializerMethodField()
    remaining_quantity = serializers.SerializerMethodField()

    class Meta:
        model = ProduceListing
        fields = [
            'id', 'farmer', 'farmer_name', 'crop_variety', 'crop_variety_name', 'crop_category_name',
            'village', 'state', 'district', 'mandal', 'village_name',
            'available_quantity', 'reserved_quantity', 'remaining_quantity',
            'unit', 'farmer_asking_price', 'grade',
            'harvest_date', 'description', 'status', 'images',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'farmer', 'reserved_quantity', 'created_at', 'updated_at']

    def get_farmer_name(self, obj):
        return obj.farmer.get_full_name() or obj.farmer.phone

    def get_remaining_quantity(self, obj):
        return float(obj.available_quantity) - float(obj.reserved_quantity)


class ProducePriceHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ProducePriceHistory
        fields = ['id', 'old_price', 'new_price', 'changed_at']
