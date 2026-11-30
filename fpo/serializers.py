from rest_framework import serializers
from .models import FPOProfile, FPODocument, FPOVillageMapping, FPODealerMapping, FPOCollection, FPOCollectionItem


class FPOProfileSerializer(serializers.ModelSerializer):
    contact_name = serializers.SerializerMethodField()

    class Meta:
        model = FPOProfile
        fields = ['id', 'contact_person', 'contact_name', 'name', 'registration_number', 'state', 'district', 'address', 'status', 'created_at']
        read_only_fields = ['id', 'contact_person', 'created_at']

    def get_contact_name(self, obj):
        return obj.contact_person.get_full_name() or obj.contact_person.phone


class FPODocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = FPODocument
        fields = ['id', 'doc_type', 'doc_image', 'status', 'remarks', 'uploaded_at']
        read_only_fields = ['id', 'status', 'remarks', 'uploaded_at']


class FPOVillageMappingSerializer(serializers.ModelSerializer):
    village_name = serializers.CharField(source='village.name', read_only=True)
    mandal_name = serializers.CharField(source='village.mandal.name', read_only=True)
    district_name = serializers.CharField(source='village.mandal.district.name', read_only=True)

    class Meta:
        model = FPOVillageMapping
        fields = ['id', 'fpo', 'village', 'village_name', 'mandal_name', 'district_name', 'is_active', 'assigned_at']
        read_only_fields = ['id', 'assigned_at']


class FPODealerMappingSerializer(serializers.ModelSerializer):
    dealer_name = serializers.SerializerMethodField()
    dealer_phone = serializers.CharField(source='dealer.phone', read_only=True)

    class Meta:
        model = FPODealerMapping
        fields = ['id', 'fpo', 'dealer', 'dealer_name', 'dealer_phone', 'is_active', 'assigned_at']
        read_only_fields = ['id', 'assigned_at']

    def get_dealer_name(self, obj):
        return obj.dealer.get_full_name() or obj.dealer.phone


class FPOCollectionItemSerializer(serializers.ModelSerializer):
    farmer_name = serializers.SerializerMethodField()
    produce_name = serializers.CharField(source='produce_listing.crop_variety.name', read_only=True)

    class Meta:
        model = FPOCollectionItem
        fields = [
            'id', 'farmer', 'farmer_name', 'produce_listing', 'produce_name',
            'listed_quantity', 'collected_quantity', 'verified_quantity',
            'farmer_agreed_price', 'status', 'notes', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_farmer_name(self, obj):
        return obj.farmer.get_full_name() or obj.farmer.phone


class FPOCollectionSerializer(serializers.ModelSerializer):
    items = FPOCollectionItemSerializer(many=True, read_only=True)
    crop_variety_name = serializers.CharField(source='crop_variety.name', read_only=True)
    fpo_name = serializers.CharField(source='fpo.name', read_only=True)

    class Meta:
        model = FPOCollection
        fields = [
            'id', 'fpo', 'fpo_name', 'crop_variety', 'crop_variety_name',
            'collection_date', 'status', 'total_quantity', 'unit', 'notes',
            'items', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']
