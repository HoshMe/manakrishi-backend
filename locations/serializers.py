from rest_framework import serializers
from .models import State, District, Mandal, Village


class StateSerializer(serializers.ModelSerializer):
    class Meta:
        model = State
        fields = ['id', 'name', 'code', 'is_active']


class DistrictSerializer(serializers.ModelSerializer):
    state_name = serializers.CharField(source='state.name', read_only=True)

    class Meta:
        model = District
        fields = ['id', 'name', 'state', 'state_name', 'is_active']


class MandalSerializer(serializers.ModelSerializer):
    district_name = serializers.CharField(source='district.name', read_only=True)

    class Meta:
        model = Mandal
        fields = ['id', 'name', 'district', 'district_name', 'is_active']


class VillageSerializer(serializers.ModelSerializer):
    mandal_name = serializers.CharField(source='mandal.name', read_only=True)
    district_name = serializers.CharField(source='mandal.district.name', read_only=True)
    state_name = serializers.CharField(source='mandal.district.state.name', read_only=True)

    class Meta:
        model = Village
        fields = ['id', 'name', 'mandal', 'mandal_name', 'district_name', 'state_name', 'pincode', 'is_active']
