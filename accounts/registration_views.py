"""
Phase 03 — Registration & Role Management Views
All endpoints under /api/v2/auth/
"""
from django.utils import timezone
from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import User, OTP, LoginAttempt
from .registration import (
    FarmerProfile, DealerProfile, SellerProfile, OperatorProfile,
    RegistrationDocument, RoleApplication, RegistrationStatus,
)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _is_admin_or_manager(user):
    return user.role in ('admin', 'manager') or user.is_superuser


def _send_registration_notification(user, notif_type, title, body):
    try:
        from notifications.tasks import send_push_to_user
        send_push_to_user.delay(user.id, title, body, notif_type)
    except Exception:
        pass


def _get_or_create_user_role(user, role, approved_by=None):
    from payments.models import UserRole
    obj, created = UserRole.objects.get_or_create(
        user=user, role=role,
        defaults={'status': 'approved', 'is_active': True, 'assigned_by': approved_by}
    )
    if not created and obj.status != 'approved':
        obj.status = 'approved'
        obj.is_active = True
        obj.assigned_by = approved_by
        obj.reviewed_at = timezone.now()
        obj.save()
    return obj


# ─── OTP Enhancements ─────────────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([AllowAny])
def send_otp_v2(request):
    """Enhanced OTP with resend limits and account status check."""
    import random
    from datetime import timedelta
    from django.conf import settings

    phone = request.data.get('phone', '').strip()
    if not phone:
        return Response({'error': 'phone is required'}, status=400)

    # Check resend limit: max 5 OTPs per phone per 10 minutes
    recent_count = OTP.objects.filter(
        phone=phone,
        created_at__gte=timezone.now() - timedelta(minutes=10)
    ).count()
    if recent_count >= 5:
        return Response({'error': 'Too many OTP requests. Please wait 10 minutes.'}, status=429)

    # Invalidate previous unused OTPs
    OTP.objects.filter(phone=phone, is_used=False).update(is_used=True)

    otp_code = str(random.randint(100000, 999999))
    expires_at = timezone.now() + timedelta(minutes=5)
    OTP.objects.create(phone=phone, otp=otp_code, expires_at=expires_at)

    if settings.DEBUG:
        return Response({'message': f'DEV: OTP is {otp_code}', 'debug_otp': otp_code})
    return Response({'message': 'OTP sent successfully'})


@api_view(['POST'])
@permission_classes([AllowAny])
def login_with_otp_v2(request):
    """OTP login with account status check and fresh role retrieval."""
    phone = request.data.get('phone', '').strip()
    otp_code = request.data.get('otp', '').strip()

    if not phone or not otp_code:
        return Response({'error': 'phone and otp are required'}, status=400)

    otp_obj = OTP.objects.filter(
        phone=phone, otp=otp_code, is_used=False,
        expires_at__gt=timezone.now()
    ).first()

    if not otp_obj:
        return Response({'error': 'Invalid or expired OTP'}, status=400)

    otp_obj.is_used = True
    otp_obj.save()

    user = User.objects.filter(phone=phone).first()
    if not user:
        return Response({'error': 'User not found. Please sign up first.'}, status=404)

    if not user.is_active:
        return Response({'error': 'Account is deactivated. Contact support.'}, status=403)

    user.is_verified = True
    user.save(update_fields=['is_verified'])

    from accounts.views import get_tokens_for_user
    from accounts.serializers import UserSerializer
    from payments.models import UserRole

    tokens = get_tokens_for_user(user)
    user_data = UserSerializer(user).data
    user_data['active_roles'] = list(
        UserRole.objects.filter(user=user, status='approved', is_active=True)
        .values_list('role', flat=True)
    )
    return Response({'tokens': tokens, 'user': user_data})


# ─── Role Management ──────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_roles(request):
    """Return all roles for the authenticated user with their approval status."""
    from payments.models import UserRole
    roles = UserRole.objects.filter(user=request.user).values(
        'role', 'status', 'is_active', 'assigned_at', 'rejection_reason', 'admin_remarks'
    )
    return Response({
        'primary_role': request.user.role,
        'roles': list(roles),
        'active_roles': list(
            UserRole.objects.filter(user=request.user, status='approved', is_active=True)
            .values_list('role', flat=True)
        ),
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def apply_for_role(request):
    """User applies for an additional role. Privileged roles blocked."""
    requested_role = request.data.get('role', '').strip()
    motivation = request.data.get('motivation', '').strip()

    ALLOWED_ROLES = {'farmer', 'dealer', 'fpo', 'seller', 'buyer', 'operator'}
    if requested_role not in ALLOWED_ROLES:
        return Response({'error': f'Cannot self-apply for role: {requested_role}'}, status=400)

    if request.user.role == requested_role:
        return Response({'error': 'You already have this as your primary role'}, status=400)

    from payments.models import UserRole
    existing_role = UserRole.objects.filter(user=request.user, role=requested_role).first()
    if existing_role and existing_role.status == 'approved':
        return Response({'error': 'Role already approved'}, status=400)

    app, created = RoleApplication.objects.update_or_create(
        user=request.user, requested_role=requested_role,
        defaults={'status': RegistrationStatus.SUBMITTED, 'motivation': motivation}
    )

    _send_registration_notification(
        request.user, 'role_application_submitted',
        'Role Application Submitted',
        f'Your application for {requested_role} role has been submitted for review.'
    )
    return Response({'status': 'submitted', 'role': requested_role, 'id': app.id}, status=201)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_role_applications(request):
    apps = RoleApplication.objects.filter(user=request.user).values(
        'id', 'requested_role', 'status', 'motivation',
        'admin_remarks', 'rejection_reason', 'applied_at', 'reviewed_at'
    )
    return Response(list(apps))


# ─── Admin: Role Application Review ──────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def admin_role_applications(request):
    if not _is_admin_or_manager(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    if request.method == 'GET':
        status_filter = request.GET.get('status', '')
        role_filter = request.GET.get('role', '')
        qs = RoleApplication.objects.select_related('user').all()
        if status_filter:
            qs = qs.filter(status=status_filter)
        if role_filter:
            qs = qs.filter(requested_role=role_filter)
        data = [{
            'id': a.id,
            'user_id': a.user_id,
            'user_name': a.user.get_full_name(),
            'user_phone': a.user.phone,
            'requested_role': a.requested_role,
            'status': a.status,
            'motivation': a.motivation,
            'admin_remarks': a.admin_remarks,
            'rejection_reason': a.rejection_reason,
            'applied_at': a.applied_at,
            'reviewed_at': a.reviewed_at,
        } for a in qs]
        return Response(data)

    # POST: approve or reject
    app_id = request.data.get('id')
    action = request.data.get('action')
    remarks = request.data.get('remarks', '')
    rejection_reason = request.data.get('rejection_reason', '')

    if not app_id or action not in ('approve', 'reject'):
        return Response({'error': 'id and action (approve/reject) required'}, status=400)

    try:
        app = RoleApplication.objects.select_related('user').get(id=app_id)
    except RoleApplication.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    with transaction.atomic():
        if action == 'approve':
            app.status = RegistrationStatus.APPROVED
            app.admin_remarks = remarks
            app.reviewed_at = timezone.now()
            app.reviewed_by = request.user
            app.save()

            from payments.models import UserRole
            role_obj, _ = UserRole.objects.update_or_create(
                user=app.user, role=app.requested_role,
                defaults={
                    'status': 'approved', 'is_active': True,
                    'assigned_by': request.user, 'reviewed_at': timezone.now(),
                    'admin_remarks': remarks,
                }
            )
            _send_registration_notification(
                app.user, 'role_activated',
                'Role Approved!',
                f'Your {app.requested_role} role has been approved. You can now access {app.requested_role} features.'
            )
        else:
            app.status = RegistrationStatus.REJECTED
            app.admin_remarks = remarks
            app.rejection_reason = rejection_reason
            app.reviewed_at = timezone.now()
            app.reviewed_by = request.user
            app.save()

            from payments.models import UserRole
            UserRole.objects.filter(user=app.user, role=app.requested_role).update(
                status='rejected', is_active=False,
                rejection_reason=rejection_reason, reviewed_at=timezone.now()
            )
            _send_registration_notification(
                app.user, 'registration_rejected',
                'Role Application Rejected',
                f'Your {app.requested_role} role application was not approved. Reason: {rejection_reason}'
            )

    return Response({'status': app.status, 'role': app.requested_role})


# ─── Farmer Registration ──────────────────────────────────────────────────────

@api_view(['GET', 'POST', 'PATCH'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def farmer_registration(request):
    profile, _ = FarmerProfile.objects.get_or_create(user=request.user)

    if request.method == 'GET':
        return Response(_serialize_farmer(profile))

    data = request.data
    _update_profile_fields(profile, data, [
        'father_name', 'date_of_birth', 'gender', 'full_address', 'pincode',
        'land_area_acres', 'land_ownership', 'irrigation_type',
    ])
    if 'crops_cultivated' in data:
        profile.crops_cultivated = data.getlist('crops_cultivated') if hasattr(data, 'getlist') else data['crops_cultivated']
    if 'profile_photo' in request.FILES:
        profile.profile_photo = request.FILES['profile_photo']
    _set_location_refs(profile, data)

    if request.method == 'POST' and data.get('submit'):
        profile.status = RegistrationStatus.SUBMITTED
        profile.submitted_at = timezone.now()
        _send_registration_notification(
            request.user, 'registration_submitted',
            'Registration Submitted',
            'Your farmer registration has been submitted for review.'
        )

    profile.save()
    return Response(_serialize_farmer(profile))


def _serialize_farmer(p):
    return {
        'id': p.id, 'status': p.status, 'father_name': p.father_name,
        'date_of_birth': p.date_of_birth, 'gender': p.gender,
        'full_address': p.full_address, 'pincode': p.pincode,
        'land_area_acres': str(p.land_area_acres) if p.land_area_acres else None,
        'land_ownership': p.land_ownership, 'crops_cultivated': p.crops_cultivated,
        'irrigation_type': p.irrigation_type,
        'state_id': p.state_ref_id, 'district_id': p.district_ref_id,
        'mandal_id': p.mandal_ref_id, 'village_id': p.village_ref_id,
        'profile_photo': p.profile_photo.url if p.profile_photo else None,
        'admin_remarks': p.admin_remarks, 'rejection_reason': p.rejection_reason,
        'submitted_at': p.submitted_at, 'reviewed_at': p.reviewed_at,
    }


# ─── Dealer Registration ──────────────────────────────────────────────────────

@api_view(['GET', 'POST', 'PATCH'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def dealer_registration(request):
    profile, _ = DealerProfile.objects.get_or_create(user=request.user)

    if request.method == 'GET':
        return Response(_serialize_dealer(profile))

    data = request.data
    _update_profile_fields(profile, data, [
        'business_name', 'business_type', 'gst_number', 'pan_number',
        'business_address', 'pincode',
    ])
    if 'profile_photo' in request.FILES:
        profile.profile_photo = request.FILES['profile_photo']
    _set_location_refs(profile, data)

    if 'requested_village_ids' in data:
        from locations.models import Village
        ids = data.getlist('requested_village_ids') if hasattr(data, 'getlist') else data['requested_village_ids']
        profile.requested_villages.set(Village.objects.filter(id__in=ids))

    if request.method == 'POST' and data.get('submit'):
        profile.status = RegistrationStatus.SUBMITTED
        profile.submitted_at = timezone.now()
        _send_registration_notification(
            request.user, 'registration_submitted',
            'Registration Submitted',
            'Your dealer registration has been submitted for review.'
        )

    profile.save()
    return Response(_serialize_dealer(profile))


def _serialize_dealer(p):
    return {
        'id': p.id, 'status': p.status, 'business_name': p.business_name,
        'business_type': p.business_type, 'gst_number': p.gst_number,
        'pan_number': p.pan_number, 'business_address': p.business_address,
        'pincode': p.pincode,
        'state_id': p.state_ref_id, 'district_id': p.district_ref_id,
        'mandal_id': p.mandal_ref_id, 'village_id': p.village_ref_id,
        'requested_village_ids': list(p.requested_villages.values_list('id', flat=True)),
        'profile_photo': p.profile_photo.url if p.profile_photo else None,
        'admin_remarks': p.admin_remarks, 'rejection_reason': p.rejection_reason,
        'submitted_at': p.submitted_at, 'reviewed_at': p.reviewed_at,
    }


# ─── FPO Registration ─────────────────────────────────────────────────────────

@api_view(['GET', 'POST', 'PATCH'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def fpo_registration(request):
    from fpo.models import FPOProfile
    profile, _ = FPOProfile.objects.get_or_create(
        contact_person=request.user,
        defaults={'name': request.user.get_full_name() or 'FPO'}
    )

    if request.method == 'GET':
        return Response(_serialize_fpo(profile))

    data = request.data
    _update_profile_fields(profile, data, [
        'name', 'registration_number', 'org_type', 'state', 'district',
        'address', 'pincode', 'representative_name',
        'representative_phone', 'representative_designation',
    ])
    _set_location_refs(profile, data)

    if 'proposed_village_ids' in data:
        from locations.models import Village
        ids = data.getlist('proposed_village_ids') if hasattr(data, 'getlist') else data['proposed_village_ids']
        profile.proposed_villages.set(Village.objects.filter(id__in=ids))

    if request.method == 'POST' and data.get('submit'):
        profile.status = 'submitted'
        profile.submitted_at = timezone.now()
        _send_registration_notification(
            request.user, 'registration_submitted',
            'FPO Registration Submitted',
            'Your FPO registration has been submitted for review.'
        )

    profile.save()
    return Response(_serialize_fpo(profile))


def _serialize_fpo(p):
    return {
        'id': p.id, 'status': p.status, 'name': p.name,
        'registration_number': p.registration_number, 'org_type': p.org_type,
        'state': p.state, 'district': p.district, 'address': p.address, 'pincode': p.pincode,
        'state_id': p.state_ref_id, 'district_id': p.district_ref_id,
        'mandal_id': p.mandal_ref_id, 'village_id': p.village_ref_id,
        'representative_name': p.representative_name,
        'representative_phone': p.representative_phone,
        'representative_designation': p.representative_designation,
        'proposed_village_ids': list(p.proposed_villages.values_list('id', flat=True)),
        'admin_remarks': p.admin_remarks, 'rejection_reason': p.rejection_reason,
        'submitted_at': p.submitted_at, 'reviewed_at': p.reviewed_at,
    }


# ─── Seller Registration ──────────────────────────────────────────────────────

@api_view(['GET', 'POST', 'PATCH'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def seller_registration(request):
    profile, _ = SellerProfile.objects.get_or_create(user=request.user)

    if request.method == 'GET':
        return Response(_serialize_seller(profile))

    data = request.data
    _update_profile_fields(profile, data, [
        'seller_type', 'business_name', 'contact_person', 'alternate_phone',
        'email', 'business_address', 'pincode', 'gst_number', 'pan_number',
        'bank_account_number', 'bank_ifsc', 'bank_name', 'upi_id',
    ])
    if 'product_categories' in data:
        profile.product_categories = data.getlist('product_categories') if hasattr(data, 'getlist') else data['product_categories']
    if 'profile_photo' in request.FILES:
        profile.profile_photo = request.FILES['profile_photo']
    _set_location_refs(profile, data)

    if request.method == 'POST' and data.get('submit'):
        profile.status = RegistrationStatus.SUBMITTED
        profile.submitted_at = timezone.now()
        _send_registration_notification(
            request.user, 'registration_submitted',
            'Seller Registration Submitted',
            'Your seller registration has been submitted for review.'
        )

    profile.save()
    return Response(_serialize_seller(profile))


def _serialize_seller(p):
    return {
        'id': p.id, 'status': p.status, 'seller_type': p.seller_type,
        'business_name': p.business_name, 'contact_person': p.contact_person,
        'alternate_phone': p.alternate_phone, 'email': p.email,
        'business_address': p.business_address, 'pincode': p.pincode,
        'gst_number': p.gst_number, 'pan_number': p.pan_number,
        'product_categories': p.product_categories,
        'bank_name': p.bank_name, 'upi_id': p.upi_id,
        'state_id': p.state_ref_id, 'district_id': p.district_ref_id,
        'mandal_id': p.mandal_ref_id, 'village_id': p.village_ref_id,
        'profile_photo': p.profile_photo.url if p.profile_photo else None,
        'admin_remarks': p.admin_remarks, 'rejection_reason': p.rejection_reason,
        'submitted_at': p.submitted_at, 'reviewed_at': p.reviewed_at,
    }


# ─── Buyer Registration ───────────────────────────────────────────────────────

@api_view(['GET', 'POST', 'PATCH'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def buyer_registration(request):
    from buyers.models import BuyerProfile
    profile, _ = BuyerProfile.objects.get_or_create(user=request.user)

    if request.method == 'GET':
        return Response(_serialize_buyer(profile))

    data = request.data
    _update_profile_fields(profile, data, [
        'buyer_type', 'company_name', 'contact_person', 'alternate_phone',
        'email', 'gst_number', 'pan_number', 'state', 'district', 'address', 'pincode',
    ])
    if 'procurement_categories' in data:
        profile.procurement_categories = data.getlist('procurement_categories') if hasattr(data, 'getlist') else data['procurement_categories']
    if 'preferred_location_ids' in data:
        from locations.models import District
        ids = data.getlist('preferred_location_ids') if hasattr(data, 'getlist') else data['preferred_location_ids']
        profile.preferred_locations.set(District.objects.filter(id__in=ids))
    _set_location_refs(profile, data)

    if request.method == 'POST' and data.get('submit'):
        profile.status = 'submitted'
        profile.submitted_at = timezone.now()
        _send_registration_notification(
            request.user, 'registration_submitted',
            'Buyer Registration Submitted',
            'Your buyer registration has been submitted for review.'
        )

    profile.save()
    return Response(_serialize_buyer(profile))


def _serialize_buyer(p):
    return {
        'id': p.id, 'status': p.status, 'buyer_type': p.buyer_type,
        'company_name': p.company_name, 'contact_person': p.contact_person,
        'alternate_phone': p.alternate_phone, 'email': p.email,
        'gst_number': p.gst_number, 'pan_number': p.pan_number,
        'state': p.state, 'district': p.district, 'address': p.address, 'pincode': p.pincode,
        'procurement_categories': p.procurement_categories,
        'preferred_location_ids': list(p.preferred_locations.values_list('id', flat=True)),
        'state_id': p.state_ref_id, 'district_id': p.district_ref_id,
        'admin_remarks': p.admin_remarks, 'rejection_reason': p.rejection_reason,
        'submitted_at': p.submitted_at, 'reviewed_at': p.reviewed_at,
    }


# ─── Operator Registration ────────────────────────────────────────────────────

@api_view(['GET', 'POST', 'PATCH'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def operator_registration(request):
    profile, _ = OperatorProfile.objects.get_or_create(user=request.user)

    if request.method == 'GET':
        return Response(_serialize_operator(profile))

    data = request.data
    _update_profile_fields(profile, data, [
        'service_radius_km', 'experience_years', 'has_license', 'license_number',
    ])
    if 'profile_photo' in request.FILES:
        profile.profile_photo = request.FILES['profile_photo']
    _set_location_refs(profile, data)

    if 'service_village_ids' in data:
        from locations.models import Village
        ids = data.getlist('service_village_ids') if hasattr(data, 'getlist') else data['service_village_ids']
        profile.service_villages.set(Village.objects.filter(id__in=ids))

    if request.method == 'POST' and data.get('submit'):
        profile.status = RegistrationStatus.SUBMITTED
        profile.submitted_at = timezone.now()
        _send_registration_notification(
            request.user, 'registration_submitted',
            'Operator Registration Submitted',
            'Your operator registration has been submitted for review.'
        )

    profile.save()
    return Response(_serialize_operator(profile))


def _serialize_operator(p):
    return {
        'id': p.id, 'status': p.status,
        'service_radius_km': p.service_radius_km,
        'experience_years': p.experience_years,
        'has_license': p.has_license, 'license_number': p.license_number,
        'state_id': p.state_ref_id, 'district_id': p.district_ref_id,
        'mandal_id': p.mandal_ref_id, 'village_id': p.village_ref_id,
        'service_village_ids': list(p.service_villages.values_list('id', flat=True)),
        'profile_photo': p.profile_photo.url if p.profile_photo else None,
        'admin_remarks': p.admin_remarks, 'rejection_reason': p.rejection_reason,
        'submitted_at': p.submitted_at, 'reviewed_at': p.reviewed_at,
    }


# ─── Shared Helpers ───────────────────────────────────────────────────────────

def _update_profile_fields(profile, data, fields):
    for f in fields:
        if f in data:
            setattr(profile, f, data[f])


def _set_location_refs(profile, data):
    from locations.models import State, District, Mandal, Village
    if 'state_id' in data:
        profile.state_ref_id = data['state_id'] or None
    if 'district_id' in data:
        profile.district_ref_id = data['district_id'] or None
    if 'mandal_id' in data:
        profile.mandal_ref_id = data['mandal_id'] or None
    if 'village_id' in data:
        profile.village_ref_id = data['village_id'] or None


# ─── Document Upload & Verification ──────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def registration_documents(request):
    """Upload or list registration documents for a specific role."""
    role = request.GET.get('role') or request.data.get('role', '')
    VALID_ROLES = {'farmer', 'dealer', 'fpo', 'seller', 'buyer', 'operator'}
    if role and role not in VALID_ROLES:
        return Response({'error': f'Invalid role: {role}'}, status=400)

    if request.method == 'GET':
        qs = RegistrationDocument.objects.filter(user=request.user)
        if role:
            qs = qs.filter(role=role)
        data = [{
            'id': d.id, 'role': d.role, 'doc_type': d.doc_type,
            'doc_number': d.doc_number, 'status': d.status,
            'doc_file': request.build_absolute_uri(d.doc_file.url) if d.doc_file else None,
            'admin_remarks': d.admin_remarks, 'rejection_reason': d.rejection_reason,
            'uploaded_at': d.uploaded_at, 'reviewed_at': d.reviewed_at,
        } for d in qs]
        return Response(data)

    # POST — upload
    doc_type = request.data.get('doc_type', '')
    doc_number = request.data.get('doc_number', '')
    doc_file = request.FILES.get('doc_file')

    if not role or not doc_type or not doc_file:
        return Response({'error': 'role, doc_type, and doc_file are required'}, status=400)

    # Validate file type
    allowed_types = {'image/jpeg', 'image/png', 'image/jpg', 'application/pdf'}
    if hasattr(doc_file, 'content_type') and doc_file.content_type not in allowed_types:
        return Response({'error': 'Only JPEG, PNG, or PDF files are allowed'}, status=400)

    # Max 5MB
    if doc_file.size > 5 * 1024 * 1024:
        return Response({'error': 'File size must be under 5MB'}, status=400)

    doc, created = RegistrationDocument.objects.update_or_create(
        user=request.user, role=role, doc_type=doc_type,
        defaults={
            'doc_number': doc_number, 'doc_file': doc_file,
            'status': 'pending', 'admin_remarks': '', 'rejection_reason': '',
        }
    )
    _send_registration_notification(
        request.user, 'documents_received',
        'Document Received',
        f'Your {doc_type} document has been received and is pending review.'
    )
    return Response({'status': 'uploaded', 'id': doc.id, 'doc_type': doc_type}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def review_document(request):
    """Admin: approve, reject, or request resubmission of a document."""
    if not _is_admin_or_manager(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    doc_id = request.data.get('doc_id')
    action = request.data.get('action')
    remarks = request.data.get('remarks', '')
    rejection_reason = request.data.get('rejection_reason', '')

    VALID_ACTIONS = ('approve', 'reject', 'request_resubmission', 'under_review')
    if not doc_id or action not in VALID_ACTIONS:
        return Response({'error': f'doc_id and action ({", ".join(VALID_ACTIONS)}) required'}, status=400)

    try:
        doc = RegistrationDocument.objects.select_related('user').get(id=doc_id)
    except RegistrationDocument.DoesNotExist:
        return Response({'error': 'Document not found'}, status=404)

    status_map = {
        'approve': 'approved',
        'reject': 'rejected',
        'request_resubmission': 'resubmission_required',
        'under_review': 'under_review',
    }
    doc.status = status_map[action]
    doc.admin_remarks = remarks
    doc.rejection_reason = rejection_reason
    doc.reviewed_at = timezone.now()
    doc.reviewed_by = request.user
    doc.save()

    notif_map = {
        'approve': ('documents_received', 'Document Approved', f'Your {doc.doc_type} document has been approved.'),
        'reject': ('registration_rejected', 'Document Rejected', f'Your {doc.doc_type} document was rejected. Reason: {rejection_reason}'),
        'request_resubmission': ('documents_requested', 'Resubmission Required', f'Please resubmit your {doc.doc_type} document. {remarks}'),
        'under_review': ('verification_pending', 'Document Under Review', f'Your {doc.doc_type} document is being reviewed.'),
    }
    notif_type, title, body = notif_map[action]
    _send_registration_notification(doc.user, notif_type, title, body)

    return Response({'status': doc.status, 'doc_id': doc_id})


# ─── Admin: Registration Approval ────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_registrations(request):
    """List all pending registrations across all role types."""
    if not _is_admin_or_manager(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    role_filter = request.GET.get('role', '')
    status_filter = request.GET.get('status', 'submitted')

    result = []

    if not role_filter or role_filter == 'farmer':
        qs = FarmerProfile.objects.select_related('user')
        if status_filter:
            qs = qs.filter(status=status_filter)
        for p in qs:
            result.append({
                'role': 'farmer', 'profile_id': p.id,
                'user_id': p.user_id, 'user_name': p.user.get_full_name(),
                'user_phone': p.user.phone, 'status': p.status,
                'submitted_at': p.submitted_at,
            })

    if not role_filter or role_filter == 'dealer':
        qs = DealerProfile.objects.select_related('user')
        if status_filter:
            qs = qs.filter(status=status_filter)
        for p in qs:
            result.append({
                'role': 'dealer', 'profile_id': p.id,
                'user_id': p.user_id, 'user_name': p.user.get_full_name(),
                'user_phone': p.user.phone, 'status': p.status,
                'submitted_at': p.submitted_at,
            })

    if not role_filter or role_filter == 'seller':
        qs = SellerProfile.objects.select_related('user')
        if status_filter:
            qs = qs.filter(status=status_filter)
        for p in qs:
            result.append({
                'role': 'seller', 'profile_id': p.id,
                'user_id': p.user_id, 'user_name': p.user.get_full_name(),
                'user_phone': p.user.phone, 'status': p.status,
                'submitted_at': p.submitted_at,
            })

    if not role_filter or role_filter == 'operator':
        qs = OperatorProfile.objects.select_related('user')
        if status_filter:
            qs = qs.filter(status=status_filter)
        for p in qs:
            result.append({
                'role': 'operator', 'profile_id': p.id,
                'user_id': p.user_id, 'user_name': p.user.get_full_name(),
                'user_phone': p.user.phone, 'status': p.status,
                'submitted_at': p.submitted_at,
            })

    if not role_filter or role_filter == 'fpo':
        from fpo.models import FPOProfile
        qs = FPOProfile.objects.select_related('contact_person')
        if status_filter:
            qs = qs.filter(status=status_filter)
        for p in qs:
            result.append({
                'role': 'fpo', 'profile_id': p.id,
                'user_id': p.contact_person_id,
                'user_name': p.contact_person.get_full_name(),
                'user_phone': p.contact_person.phone, 'status': p.status,
                'submitted_at': p.submitted_at,
            })

    if not role_filter or role_filter == 'buyer':
        from buyers.models import BuyerProfile
        qs = BuyerProfile.objects.select_related('user')
        if status_filter:
            qs = qs.filter(status=status_filter)
        for p in qs:
            result.append({
                'role': 'buyer', 'profile_id': p.id,
                'user_id': p.user_id, 'user_name': p.user.get_full_name(),
                'user_phone': p.user.phone, 'status': p.status,
                'submitted_at': p.submitted_at,
            })

    result.sort(key=lambda x: x['submitted_at'] or '', reverse=True)
    return Response(result)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_approve_registration(request):
    """Approve or reject a role registration. Creates/updates UserRole on approval."""
    if not _is_admin_or_manager(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    role = request.data.get('role', '')
    profile_id = request.data.get('profile_id')
    action = request.data.get('action')
    remarks = request.data.get('remarks', '')
    rejection_reason = request.data.get('rejection_reason', '')

    if not role or not profile_id or action not in ('approve', 'reject', 'request_correction'):
        return Response({'error': 'role, profile_id, and action required'}, status=400)

    profile = _get_profile(role, profile_id)
    if not profile:
        return Response({'error': 'Profile not found'}, status=404)

    user = _get_profile_user(role, profile)
    now = timezone.now()

    with transaction.atomic():
        if action == 'approve':
            profile.status = RegistrationStatus.APPROVED
            profile.admin_remarks = remarks
            profile.reviewed_at = now
            profile.reviewed_by = request.user
            profile.save()

            _get_or_create_user_role(user, role, approved_by=request.user)

            _send_registration_notification(
                user, 'registration_approved',
                'Registration Approved!',
                f'Your {role} registration has been approved. Welcome to ManaKrishi!'
            )

        elif action == 'reject':
            profile.status = RegistrationStatus.REJECTED
            profile.admin_remarks = remarks
            profile.rejection_reason = rejection_reason
            profile.reviewed_at = now
            profile.reviewed_by = request.user
            profile.save()

            from payments.models import UserRole
            UserRole.objects.filter(user=user, role=role).update(
                status='rejected', is_active=False,
                rejection_reason=rejection_reason, reviewed_at=now
            )
            _send_registration_notification(
                user, 'registration_rejected',
                'Registration Not Approved',
                f'Your {role} registration was not approved. Reason: {rejection_reason}'
            )

        else:  # request_correction
            profile.status = RegistrationStatus.CORRECTION_REQUIRED
            profile.admin_remarks = remarks
            profile.reviewed_at = now
            profile.reviewed_by = request.user
            profile.save()
            _send_registration_notification(
                user, 'documents_requested',
                'Corrections Required',
                f'Your {role} registration needs corrections. {remarks}'
            )

    return Response({'status': profile.status, 'role': role, 'profile_id': profile_id})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_suspend_role(request):
    """Admin: suspend or reactivate a user's role."""
    if not _is_admin_or_manager(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    from payments.models import UserRole
    user_id = request.data.get('user_id')
    role = request.data.get('role')
    action = request.data.get('action')  # 'suspend' or 'activate'
    remarks = request.data.get('remarks', '')

    if not user_id or not role or action not in ('suspend', 'activate'):
        return Response({'error': 'user_id, role, and action (suspend/activate) required'}, status=400)

    role_obj = UserRole.objects.filter(user_id=user_id, role=role).first()
    if not role_obj:
        return Response({'error': 'UserRole not found'}, status=404)

    if action == 'suspend':
        role_obj.status = 'suspended'
        role_obj.is_active = False
        role_obj.admin_remarks = remarks
        role_obj.reviewed_at = timezone.now()
        role_obj.save()
        user = User.objects.get(id=user_id)
        _send_registration_notification(user, 'role_suspended', 'Role Suspended', f'Your {role} role has been suspended. {remarks}')
    else:
        role_obj.status = 'approved'
        role_obj.is_active = True
        role_obj.admin_remarks = remarks
        role_obj.reviewed_at = timezone.now()
        role_obj.save()
        user = User.objects.get(id=user_id)
        _send_registration_notification(user, 'role_activated', 'Role Reactivated', f'Your {role} role has been reactivated.')

    return Response({'status': role_obj.status, 'is_active': role_obj.is_active})


def _get_profile(role, profile_id):
    try:
        if role == 'farmer':
            return FarmerProfile.objects.get(id=profile_id)
        elif role == 'dealer':
            return DealerProfile.objects.get(id=profile_id)
        elif role == 'seller':
            return SellerProfile.objects.get(id=profile_id)
        elif role == 'operator':
            return OperatorProfile.objects.get(id=profile_id)
        elif role == 'fpo':
            from fpo.models import FPOProfile
            return FPOProfile.objects.get(id=profile_id)
        elif role == 'buyer':
            from buyers.models import BuyerProfile
            return BuyerProfile.objects.get(id=profile_id)
    except Exception:
        return None


def _get_profile_user(role, profile):
    if role == 'fpo':
        return profile.contact_person
    return profile.user


# ─── Profile Management ───────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_profiles(request):
    """Return all role profiles for the authenticated user."""
    from payments.models import UserRole
    result = {'user_id': request.user.id, 'primary_role': request.user.role, 'profiles': {}}

    try:
        p = FarmerProfile.objects.get(user=request.user)
        result['profiles']['farmer'] = {'status': p.status, 'profile_id': p.id}
    except FarmerProfile.DoesNotExist:
        pass

    try:
        p = DealerProfile.objects.get(user=request.user)
        result['profiles']['dealer'] = {'status': p.status, 'profile_id': p.id}
    except DealerProfile.DoesNotExist:
        pass

    try:
        p = SellerProfile.objects.get(user=request.user)
        result['profiles']['seller'] = {'status': p.status, 'profile_id': p.id}
    except SellerProfile.DoesNotExist:
        pass

    try:
        p = OperatorProfile.objects.get(user=request.user)
        result['profiles']['operator'] = {'status': p.status, 'profile_id': p.id}
    except OperatorProfile.DoesNotExist:
        pass

    try:
        from fpo.models import FPOProfile
        p = FPOProfile.objects.get(contact_person=request.user)
        result['profiles']['fpo'] = {'status': p.status, 'profile_id': p.id}
    except Exception:
        pass

    try:
        from buyers.models import BuyerProfile
        p = BuyerProfile.objects.get(user=request.user)
        result['profiles']['buyer'] = {'status': p.status, 'profile_id': p.id}
    except Exception:
        pass

    result['active_roles'] = list(
        UserRole.objects.filter(user=request.user, status='approved', is_active=True)
        .values_list('role', flat=True)
    )
    return Response(result)


# ─── Admin: Registration Detail ───────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_registration_detail(request):
    """Full profile detail for a single registration — admin only."""
    if not _is_admin_or_manager(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    role = request.GET.get('role', '')
    profile_id = request.GET.get('profile_id')
    if not role or not profile_id:
        return Response({'error': 'role and profile_id required'}, status=400)

    profile = _get_profile(role, profile_id)
    if not profile:
        return Response({'error': 'Profile not found'}, status=404)

    user = _get_profile_user(role, profile)

    # Base user info
    result = {
        'user_id': user.id,
        'user_name': user.get_full_name(),
        'user_phone': user.phone,
        'user_email': user.email,
        'user_role': user.role,
        'user_is_verified': user.is_verified,
        'user_created_at': user.created_at,
    }

    # Role-specific profile fields
    if role == 'farmer':
        result['profile'] = _serialize_farmer(profile)
    elif role == 'dealer':
        result['profile'] = _serialize_dealer(profile)
    elif role == 'fpo':
        result['profile'] = _serialize_fpo(profile)
    elif role == 'seller':
        result['profile'] = _serialize_seller(profile)
    elif role == 'buyer':
        result['profile'] = _serialize_buyer(profile)
    elif role == 'operator':
        result['profile'] = _serialize_operator(profile)

    # Documents uploaded for this role
    docs = RegistrationDocument.objects.filter(user=user, role=role)
    result['documents'] = [{
        'id': d.id,
        'doc_type': d.doc_type,
        'doc_number': d.doc_number,
        'status': d.status,
        'doc_file': request.build_absolute_uri(d.doc_file.url) if d.doc_file else None,
        'admin_remarks': d.admin_remarks,
        'rejection_reason': d.rejection_reason,
        'uploaded_at': d.uploaded_at,
        'reviewed_at': d.reviewed_at,
    } for d in docs]

    # UserRole entry if exists
    from payments.models import UserRole
    role_obj = UserRole.objects.filter(user=user, role=role).first()
    result['user_role_entry'] = {
        'status': role_obj.status if role_obj else None,
        'is_active': role_obj.is_active if role_obj else False,
        'assigned_at': role_obj.assigned_at if role_obj else None,
    }

    return Response(result)
