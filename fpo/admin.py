from django.contrib import admin
from .models import FPOProfile, FPODocument, FPOVillageMapping, FPODealerMapping, FPOCollection, FPOCollectionItem


class FPODocumentInline(admin.TabularInline):
    model = FPODocument
    extra = 0


@admin.register(FPOProfile)
class FPOProfileAdmin(admin.ModelAdmin):
    list_display = ['name', 'contact_person', 'district', 'state', 'status']
    list_filter = ['status', 'state']
    search_fields = ['name', 'registration_number', 'contact_person__phone']
    inlines = [FPODocumentInline]


@admin.register(FPOVillageMapping)
class FPOVillageMappingAdmin(admin.ModelAdmin):
    list_display = ['fpo', 'village', 'is_active', 'assigned_at']
    list_filter = ['is_active']


@admin.register(FPODealerMapping)
class FPODealerMappingAdmin(admin.ModelAdmin):
    list_display = ['fpo', 'dealer', 'is_active', 'assigned_at']
    list_filter = ['is_active']


class FPOCollectionItemInline(admin.TabularInline):
    model = FPOCollectionItem
    extra = 0
    readonly_fields = ['farmer_agreed_price', 'created_at']


@admin.register(FPOCollection)
class FPOCollectionAdmin(admin.ModelAdmin):
    list_display = ['fpo', 'crop_variety', 'collection_date', 'total_quantity', 'status']
    list_filter = ['status']
    inlines = [FPOCollectionItemInline]
