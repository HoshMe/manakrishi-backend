from django.contrib import admin
from .models import State, District, Mandal, Village

@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'is_active']
    search_fields = ['name', 'code']

@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ['name', 'state', 'is_active']
    list_filter = ['state', 'is_active']
    search_fields = ['name']

@admin.register(Mandal)
class MandalAdmin(admin.ModelAdmin):
    list_display = ['name', 'district', 'is_active']
    list_filter = ['district__state', 'is_active']
    search_fields = ['name']

@admin.register(Village)
class VillageAdmin(admin.ModelAdmin):
    list_display = ['name', 'mandal', 'pincode', 'is_active']
    list_filter = ['mandal__district__state', 'is_active']
    search_fields = ['name', 'pincode']
