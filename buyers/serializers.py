from rest_framework import serializers
from .models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionOrder, VillageCollectionItem, WeighingRecord, FarmerPriceAgreement,
    BuyerProfile, BuyerDocument, BuyerRequirement,
    PriceNegotiation, NegotiationMessage,
    BulkPurchaseOrder, BulkOrderAllocation, DispatchRecord, DeliveryRecord,
)


class DealerVillageMappingSerializer(serializers.ModelSerializer):
    village_name = serializers.CharField(source='village.name', read_only=True)
    mandal_name = serializers.CharField(source='village.mandal.name', read_only=True)
    district_name = serializers.CharField(source='village.mandal.district.name', read_only=True)

    class Meta:
        model = DealerVillageMapping
        fields = ['id', 'dealer', 'village', 'village_name', 'mandal_name', 'district_name', 'is_active', 'assigned_at']
        read_only_fields = ['id', 'dealer', 'assigned_at']


class DealerFarmerMappingSerializer(serializers.ModelSerializer):
    farmer_name = serializers.SerializerMethodField()
    farmer_phone = serializers.CharField(source='farmer.phone', read_only=True)

    class Meta:
        model = DealerFarmerMapping
        fields = ['id', 'dealer', 'farmer', 'farmer_name', 'farmer_phone', 'village', 'is_active', 'mapped_at']
        read_only_fields = ['id', 'dealer', 'mapped_at']

    def get_farmer_name(self, obj):
        return obj.farmer.get_full_name() or obj.farmer.phone


class WeighingRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = WeighingRecord
        fields = ['id', 'gross_weight', 'tare_weight', 'net_weight', 'weighed_at', 'notes']
        read_only_fields = ['id', 'net_weight', 'weighed_at']


class VillageCollectionItemSerializer(serializers.ModelSerializer):
    farmer_name = serializers.SerializerMethodField()
    farmer_phone = serializers.CharField(source='farmer.phone', read_only=True)
    produce_name = serializers.CharField(source='produce_listing.crop_variety.name', read_only=True)
    weighing_records = WeighingRecordSerializer(many=True, read_only=True)

    class Meta:
        model = VillageCollectionItem
        fields = [
            'id', 'farmer', 'farmer_name', 'farmer_phone',
            'produce_listing', 'produce_name',
            'listed_quantity', 'actual_collected_quantity', 'final_accepted_quantity',
            'farmer_agreed_price', 'payment_entitlement',
            'status', 'collection_status', 'notes',
            'weighing_records', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'payment_entitlement', 'created_at', 'updated_at']

    def get_farmer_name(self, obj):
        return obj.farmer.get_full_name() or obj.farmer.phone


class VillageCollectionOrderSerializer(serializers.ModelSerializer):
    items = VillageCollectionItemSerializer(many=True, read_only=True)
    village_name = serializers.CharField(source='village.name', read_only=True)
    crop_variety_name = serializers.CharField(source='crop_variety.name', read_only=True)
    dealer_name = serializers.SerializerMethodField()

    class Meta:
        model = VillageCollectionOrder
        fields = [
            'id', 'dealer', 'dealer_name', 'village', 'village_name',
            'crop_variety', 'crop_variety_name',
            'collection_date', 'status', 'total_quantity', 'unit', 'notes',
            'items', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'dealer', 'created_at', 'updated_at']

    def get_dealer_name(self, obj):
        return obj.dealer.get_full_name() or obj.dealer.phone


class BuyerProfileSerializer(serializers.ModelSerializer):
    user_name = serializers.SerializerMethodField()
    user_phone = serializers.CharField(source='user.phone', read_only=True)

    class Meta:
        model = BuyerProfile
        fields = ['id', 'user', 'user_name', 'user_phone', 'company_name', 'gst_number', 'state', 'district', 'address', 'status', 'created_at']
        read_only_fields = ['id', 'user', 'created_at']

    def get_user_name(self, obj):
        return obj.user.get_full_name() or obj.user.phone


class BuyerDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = BuyerDocument
        fields = ['id', 'doc_type', 'doc_image', 'status', 'remarks', 'uploaded_at']
        read_only_fields = ['id', 'status', 'remarks', 'uploaded_at']


class BuyerRequirementSerializer(serializers.ModelSerializer):
    crop_variety_name = serializers.CharField(source='crop_variety.name', read_only=True)

    class Meta:
        model = BuyerRequirement
        fields = [
            'id', 'buyer', 'crop_variety', 'crop_variety_name',
            'required_quantity', 'unit', 'max_price_per_unit',
            'preferred_grade', 'delivery_state', 'delivery_district',
            'required_by_date', 'status', 'notes', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'buyer', 'created_at', 'updated_at']


class NegotiationMessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.SerializerMethodField()

    class Meta:
        model = NegotiationMessage
        fields = ['id', 'sender', 'sender_name', 'message', 'proposed_price', 'created_at']
        read_only_fields = ['id', 'sender', 'created_at']

    def get_sender_name(self, obj):
        return obj.sender.get_full_name() or obj.sender.phone


class PriceNegotiationSerializer(serializers.ModelSerializer):
    messages = NegotiationMessageSerializer(many=True, read_only=True)

    class Meta:
        model = PriceNegotiation
        fields = ['id', 'requirement', 'initiated_by', 'proposed_price', 'proposed_quantity', 'status', 'notes', 'messages', 'created_at', 'updated_at']
        read_only_fields = ['id', 'initiated_by', 'created_at', 'updated_at']


class BulkOrderAllocationSerializer(serializers.ModelSerializer):
    farmer_name = serializers.SerializerMethodField()

    class Meta:
        model = BulkOrderAllocation
        fields = ['id', 'farmer', 'farmer_name', 'collection_item', 'allocated_quantity', 'farmer_payment_amount', 'created_at']
        read_only_fields = ['id', 'created_at']

    def get_farmer_name(self, obj):
        return obj.farmer.get_full_name() or obj.farmer.phone


class BulkPurchaseOrderSerializer(serializers.ModelSerializer):
    allocations = BulkOrderAllocationSerializer(many=True, read_only=True)
    crop_variety_name = serializers.CharField(source='crop_variety.name', read_only=True)

    class Meta:
        model = BulkPurchaseOrder
        fields = [
            'id', 'order_id', 'buyer', 'fpo', 'crop_variety', 'crop_variety_name',
            'total_quantity', 'unit', 'agreed_price_per_unit', 'total_amount',
            'status', 'delivery_address', 'notes',
            'allocations', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'order_id', 'total_amount', 'created_at', 'updated_at']


class DispatchRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = DispatchRecord
        fields = ['id', 'dispatched_quantity', 'vehicle_number', 'driver_name', 'driver_phone', 'dispatched_at', 'notes']
        read_only_fields = ['id', 'dispatched_at']


class DeliveryRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryRecord
        fields = ['id', 'dispatch', 'received_quantity', 'received_at', 'notes']
        read_only_fields = ['id', 'received_at']
