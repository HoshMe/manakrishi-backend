from django.contrib import admin
from .models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionOrder, VillageCollectionItem, WeighingRecord, FarmerPriceAgreement,
    BuyerProfile, BuyerDocument, BuyerRequirement,
    PriceNegotiation, NegotiationMessage,
    BulkPurchaseOrder, BulkOrderAllocation, DispatchRecord, DeliveryRecord,
)


@admin.register(DealerVillageMapping)
class DealerVillageMappingAdmin(admin.ModelAdmin):
    list_display = ['dealer', 'village', 'is_active', 'assigned_at']
    list_filter = ['is_active']
    search_fields = ['dealer__phone', 'village__name']


@admin.register(DealerFarmerMapping)
class DealerFarmerMappingAdmin(admin.ModelAdmin):
    list_display = ['dealer', 'farmer', 'village', 'is_active']
    list_filter = ['is_active']


class VillageCollectionItemInline(admin.TabularInline):
    model = VillageCollectionItem
    extra = 0
    readonly_fields = ['payment_entitlement']


@admin.register(VillageCollectionOrder)
class VillageCollectionOrderAdmin(admin.ModelAdmin):
    list_display = ['dealer', 'village', 'crop_variety', 'collection_date', 'total_quantity', 'status']
    list_filter = ['status']
    inlines = [VillageCollectionItemInline]


@admin.register(VillageCollectionItem)
class VillageCollectionItemAdmin(admin.ModelAdmin):
    list_display = ['farmer', 'collection_order', 'listed_quantity', 'final_accepted_quantity', 'farmer_agreed_price', 'payment_entitlement', 'status']
    list_filter = ['status']
    readonly_fields = ['payment_entitlement']


class BuyerDocumentInline(admin.TabularInline):
    model = BuyerDocument
    extra = 0


@admin.register(BuyerProfile)
class BuyerProfileAdmin(admin.ModelAdmin):
    list_display = ['company_name', 'user', 'district', 'state', 'status']
    list_filter = ['status']
    inlines = [BuyerDocumentInline]


@admin.register(BuyerRequirement)
class BuyerRequirementAdmin(admin.ModelAdmin):
    list_display = ['buyer', 'crop_variety', 'required_quantity', 'max_price_per_unit', 'status']
    list_filter = ['status']


class BulkOrderAllocationInline(admin.TabularInline):
    model = BulkOrderAllocation
    extra = 0
    readonly_fields = ['farmer_payment_amount']


@admin.register(BulkPurchaseOrder)
class BulkPurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ['order_id', 'buyer', 'crop_variety', 'total_quantity', 'agreed_price_per_unit', 'total_amount', 'status']
    list_filter = ['status']
    readonly_fields = ['order_id', 'total_amount']
    inlines = [BulkOrderAllocationInline]
