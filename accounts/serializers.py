from rest_framework import serializers
from .models import User, Machine, MachinePhoto, MachineBlockedDate


class MachinePhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = MachinePhoto
        fields = ['id', 'photo', 'caption', 'is_primary', 'uploaded_at']


class MachineSerializer(serializers.ModelSerializer):
    machine_type_display = serializers.CharField(source='get_machine_type_display', read_only=True)
    pricing_unit_display = serializers.CharField(source='get_pricing_unit_display', read_only=True)
    availability_status_display = serializers.CharField(source='get_availability_status_display', read_only=True)
    photos = MachinePhotoSerializer(many=True, read_only=True)
    operator_name = serializers.SerializerMethodField()
    operator_phone = serializers.SerializerMethodField()
    operator_district = serializers.SerializerMethodField()
    operator_state = serializers.SerializerMethodField()

    class Meta:
        model = Machine
        fields = [
            'id', 'machine_type', 'machine_type_display',
            'brand', 'model_name', 'registration_number',
            'description', 'specifications', 'manufacturing_year',
            'rental_price', 'pricing_unit', 'pricing_unit_display',
            'operating_state', 'operating_district',
            'availability_status', 'availability_status_display',
            'is_active', 'created_at', 'updated_at',
            'photos', 'operator_name', 'operator_phone',
            'operator_district', 'operator_state',
        ]

    def get_operator_name(self, obj):
        return obj.operator.get_full_name() or obj.operator.phone

    def get_operator_phone(self, obj):
        return obj.operator.phone

    def get_operator_district(self, obj):
        return obj.operator.district

    def get_operator_state(self, obj):
        return obj.operator.state


class UserSerializer(serializers.ModelSerializer):
    machine_count = serializers.SerializerMethodField()
    machine_types = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'phone', 'email', 'first_name', 'last_name', 'role', 'language', 'address', 'state', 'district', 'services', 'login_methods', 'is_on_duty', 'location_lat', 'location_lng', 'is_verified', 'needs_license', 'push_token', 'machine_count', 'machine_types']
        read_only_fields = ['id', 'is_verified']

    def get_machine_count(self, obj):
        if obj.role == 'operator':
            return obj.machines.filter(is_active=True).count()
        return 0

    def get_machine_types(self, obj):
        if obj.role == 'operator':
            return list(obj.machines.filter(is_active=True).values_list('machine_type', flat=True).distinct())
        return []


class SignupSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    phone = serializers.CharField(max_length=15, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(max_length=128, required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=['farmer', 'operator', 'dealer', 'manager', 'admin', 'fpo', 'buyer', 'seller'])
    state = serializers.CharField(max_length=50, required=False, allow_blank=True)
    district = serializers.CharField(max_length=50, required=False, allow_blank=True)
    services = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class SendOtpSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=15)


class VerifyOtpSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=15)
    otp = serializers.CharField(max_length=6)


class GoogleLoginSerializer(serializers.Serializer):
    access_token = serializers.CharField(required=False, allow_blank=True, default='')
    id_token = serializers.CharField(required=False, allow_blank=True, default='')
