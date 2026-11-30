"""
Phase 05 — Dealer Dashboard & Farmer Network Management
All endpoints under /api/v2/dealer/
"""
from django.db.models import Count, Sum, Q, F
from django.db import transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from .models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionItem, VillageCollectionOrder,
    FarmerInvitation,
)
from accounts.models import User
from marketplace.models import ProduceListing


# ─── Permission helpers ───────────────────────────────────────────────────────

def _require_dealer(request):
    """Return None if OK, else a 403 Response."""
    from payments.models import UserRole
    if request.user.role == 'dealer':
        return None
    approved = UserRole.objects.filter(
        user=request.user, role='dealer', status='approved', is_active=True
    ).exists()
    if approved:
        return None
    return Response({'error': 'Dealer role required'}, status=status.HTTP_403_FORBIDDEN)


def _dealer_village_ids(dealer):
    return list(
        DealerVillageMapping.objects.filter(dealer=dealer, is_active=True)
        .values_list('village_id', flat=True)
    )


def _dealer_farmer_ids(dealer):
    return list(
        DealerFarmerMapping.objects.filter(dealer=dealer, is_active=True)
        .values_list('farmer_id', flat=True)
    )


def _village_authorized(dealer, village_id):
    return DealerVillageMapping.objects.filter(
        dealer=dealer, village_id=village_id, is_active=True
    ).exists()


def _farmer_authorized(dealer, farmer_id):
    return DealerFarmerMapping.objects.filter(
        dealer=dealer, farmer_id=farmer_id, is_active=True
    ).exists()


# ─── 05.02 Dealer Dashboard ───────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_dashboard(request):
    err = _require_dealer(request)
    if err:
        return err

    dealer = request.user
    village_ids = _dealer_village_ids(dealer)
    farmer_ids = _dealer_farmer_ids(dealer)

    # Village & farmer counts
    total_villages = len(village_ids)
    total_farmers = len(farmer_ids)
    active_farmers = User.objects.filter(
        id__in=farmer_ids, is_active=True
    ).count()

    # Pending farmer verification
    from accounts.registration import FarmerProfile
    pending_verification = FarmerProfile.objects.filter(
        user_id__in=farmer_ids, status='submitted'
    ).count()

    # Produce listings from mapped farmers
    listings_qs = ProduceListing.objects.filter(farmer_id__in=farmer_ids)
    active_listings = listings_qs.filter(status='active').count()
    available_qty = listings_qs.filter(status='active').aggregate(
        s=Sum('available_quantity')
    )['s'] or 0

    # Collection activity (read-only summary)
    collection_items = VillageCollectionItem.objects.filter(
        collection_order__dealer=dealer
    )
    active_collections = collection_items.filter(
        status__in=['listed', 'confirmed', 'collected']
    ).count()
    completed_collections = collection_items.filter(
        status__in=['weighed', 'paid']
    ).count()

    # Dealer earnings from booking commissions
    from payments.models import Commission
    from django.db.models import Sum as DSum
    commissions = Commission.objects.filter(dealer=dealer)
    total_commission = commissions.aggregate(s=DSum('amount'))['s'] or 0
    pending_commission = commissions.filter(is_withdrawn=False).aggregate(
        s=DSum('amount')
    )['s'] or 0

    # Recent farmer registrations (last 5 mapped)
    recent_mappings = DealerFarmerMapping.objects.filter(
        dealer=dealer, is_active=True
    ).select_related('farmer', 'village').order_by('-mapped_at')[:5]
    recent_farmers = [{
        'id': m.farmer_id,
        'name': m.farmer.get_full_name() or m.farmer.phone,
        'phone': m.farmer.phone,
        'village': m.village.name if m.village else '',
        'mapped_at': m.mapped_at,
    } for m in recent_mappings]

    # Recent produce listings from mapped farmers (last 5)
    recent_listings = listings_qs.filter(status='active').select_related(
        'farmer', 'crop_variety'
    ).order_by('-created_at')[:5]
    recent_produce = [{
        'id': l.id,
        'farmer': l.farmer.get_full_name() or l.farmer.phone,
        'crop': l.crop_variety.name,
        'quantity': float(l.available_quantity),
        'unit': l.unit,
        'price': float(l.farmer_asking_price),
        'status': l.status,
        'created_at': l.created_at,
    } for l in recent_listings]

    return Response({
        'villages': {
            'total': total_villages,
        },
        'farmers': {
            'total': total_farmers,
            'active': active_farmers,
            'pending_verification': pending_verification,
        },
        'produce': {
            'active_listings': active_listings,
            'available_quantity': float(available_qty),
        },
        'collections': {
            'active': active_collections,
            'completed': completed_collections,
        },
        'earnings': {
            'total_commission': float(total_commission),
            'pending_commission': float(pending_commission),
        },
        'recent_farmers': recent_farmers,
        'recent_produce': recent_produce,
    })


# ─── 05.03 Assigned Villages ──────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_villages(request):
    err = _require_dealer(request)
    if err:
        return err

    search = request.GET.get('q', '').strip()
    mappings = DealerVillageMapping.objects.filter(
        dealer=request.user, is_active=True
    ).select_related('village__mandal__district__state')

    if search:
        mappings = mappings.filter(village__name__icontains=search)

    data = []
    for m in mappings:
        v = m.village
        farmer_ids_in_village = DealerFarmerMapping.objects.filter(
            dealer=request.user, village=v, is_active=True
        ).values_list('farmer_id', flat=True)
        farmer_count = len(farmer_ids_in_village)
        active_farmer_count = User.objects.filter(
            id__in=farmer_ids_in_village, is_active=True
        ).count()
        listing_count = ProduceListing.objects.filter(
            farmer_id__in=farmer_ids_in_village, status='active'
        ).count()
        available_qty = ProduceListing.objects.filter(
            farmer_id__in=farmer_ids_in_village, status='active'
        ).aggregate(s=Sum('available_quantity'))['s'] or 0

        data.append({
            'id': v.id,
            'name': v.name,
            'mandal': v.mandal.name,
            'district': v.mandal.district.name,
            'state': v.mandal.district.state.name,
            'farmer_count': farmer_count,
            'active_farmer_count': active_farmer_count,
            'active_listing_count': listing_count,
            'available_quantity': float(available_qty),
            'assigned_at': m.assigned_at,
        })

    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_village_detail(request, village_id):
    err = _require_dealer(request)
    if err:
        return err

    if not _village_authorized(request.user, village_id):
        return Response({'error': 'Village not in your assignments'}, status=status.HTTP_403_FORBIDDEN)

    from locations.models import Village
    try:
        v = Village.objects.select_related('mandal__district__state').get(id=village_id)
    except Village.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    farmer_ids = DealerFarmerMapping.objects.filter(
        dealer=request.user, village=v, is_active=True
    ).values_list('farmer_id', flat=True)

    farmers = User.objects.filter(id__in=farmer_ids).select_related()
    from accounts.registration import FarmerProfile
    farmer_data = []
    for f in farmers:
        fp = FarmerProfile.objects.filter(user=f).first()
        listing_count = ProduceListing.objects.filter(farmer=f, status='active').count()
        farmer_data.append({
            'id': f.id,
            'name': f.get_full_name() or f.phone,
            'phone': f.phone,
            'is_active': f.is_active,
            'is_verified': f.is_verified,
            'verification_status': fp.status if fp else 'not_registered',
            'land_area_acres': str(fp.land_area_acres) if fp and fp.land_area_acres else None,
            'active_listings': listing_count,
        })

    return Response({
        'id': v.id,
        'name': v.name,
        'mandal': v.mandal.name,
        'district': v.mandal.district.name,
        'state': v.mandal.district.state.name,
        'farmers': farmer_data,
    })


# ─── 05.04 Farmer Network ─────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_farmers(request):
    err = _require_dealer(request)
    if err:
        return err

    farmer_ids = _dealer_farmer_ids(request.user)
    qs = User.objects.filter(id__in=farmer_ids)

    # Filters
    search = request.GET.get('q', '').strip()
    village_id = request.GET.get('village_id')
    is_active = request.GET.get('is_active')
    verification = request.GET.get('verification')

    if search:
        qs = qs.filter(
            Q(first_name__icontains=search) |
            Q(last_name__icontains=search) |
            Q(phone__icontains=search)
        )
    if is_active in ('true', '1'):
        qs = qs.filter(is_active=True)
    elif is_active in ('false', '0'):
        qs = qs.filter(is_active=False)

    # Village filter — restrict to mapping
    if village_id:
        try:
            village_id = int(village_id)
        except (ValueError, TypeError):
            return Response({'error': 'village_id must be a number'}, status=status.HTTP_400_BAD_REQUEST)
        if not _village_authorized(request.user, village_id):
            return Response({'error': 'Village not authorized'}, status=status.HTTP_403_FORBIDDEN)
        village_farmer_ids = DealerFarmerMapping.objects.filter(
            dealer=request.user, village_id=village_id, is_active=True
        ).values_list('farmer_id', flat=True)
        qs = qs.filter(id__in=village_farmer_ids)

    # Pagination
    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs[(page - 1) * page_size: page * page_size]

    from accounts.registration import FarmerProfile
    data = []
    for f in qs:
        mapping = DealerFarmerMapping.objects.filter(
            dealer=request.user, farmer=f
        ).select_related('village').first()
        fp = FarmerProfile.objects.filter(user=f).first()

        if verification and fp and fp.status != verification:
            continue
        if verification and not fp:
            continue

        listing_count = ProduceListing.objects.filter(farmer=f, status='active').count()
        latest_listing = ProduceListing.objects.filter(farmer=f).order_by('-created_at').first()

        data.append({
            'id': f.id,
            'name': f.get_full_name() or f.phone,
            'phone': f.phone,
            'village': mapping.village.name if mapping and mapping.village else '',
            'village_id': mapping.village_id if mapping else None,
            'is_active': f.is_active,
            'is_verified': f.is_verified,
            'verification_status': fp.status if fp else 'not_registered',
            'land_area_acres': str(fp.land_area_acres) if fp and fp.land_area_acres else None,
            'crops_cultivated': fp.crops_cultivated if fp else [],
            'active_listings': listing_count,
            'latest_activity': latest_listing.created_at if latest_listing else mapping.mapped_at if mapping else None,
            'mapped_at': mapping.mapped_at if mapping else None,
        })

    return Response({
        'count': total,
        'page': page,
        'page_size': page_size,
        'results': data,
    })


# ─── 05.05 Farmer Detail ──────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_farmer_detail(request, farmer_id):
    err = _require_dealer(request)
    if err:
        return err

    if not _farmer_authorized(request.user, farmer_id):
        return Response({'error': 'Farmer not in your network'}, status=status.HTTP_403_FORBIDDEN)

    try:
        farmer = User.objects.get(id=farmer_id)
    except User.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    from accounts.registration import FarmerProfile
    fp = FarmerProfile.objects.filter(user=farmer).select_related(
        'state_ref', 'district_ref', 'mandal_ref', 'village_ref'
    ).first()

    mapping = DealerFarmerMapping.objects.filter(
        dealer=request.user, farmer=farmer
    ).select_related('village__mandal__district__state').first()

    # Produce listings — no private financial data
    listings = ProduceListing.objects.filter(farmer=farmer).select_related(
        'crop_variety__category'
    ).prefetch_related('images').order_by('-created_at')[:20]
    listing_data = [{
        'id': l.id,
        'crop': l.crop_variety.name,
        'category': l.crop_variety.category.name,
        'available_quantity': float(l.available_quantity),
        'reserved_quantity': float(l.reserved_quantity),
        'unit': l.unit,
        'farmer_asking_price': float(l.farmer_asking_price),
        'grade': l.grade,
        'harvest_date': l.harvest_date,
        'status': l.status,
        'images': [
            request.build_absolute_uri(img.image.url)
            for img in l.images.all() if img.image
        ],
        'created_at': l.created_at,
    } for l in listings]

    # Collection history (read-only, no private payment amounts)
    collection_items = VillageCollectionItem.objects.filter(
        farmer=farmer,
        collection_order__dealer=request.user
    ).select_related('collection_order__village', 'produce_listing__crop_variety').order_by('-created_at')[:10]
    collection_data = [{
        'id': ci.id,
        'crop': ci.produce_listing.crop_variety.name if ci.produce_listing else '',
        'village': ci.collection_order.village.name if ci.collection_order else '',
        'listed_quantity': float(ci.listed_quantity),
        'status': ci.status,
        'collection_date': ci.collection_order.collection_date if ci.collection_order else None,
    } for ci in collection_items]

    return Response({
        'id': farmer.id,
        'name': farmer.get_full_name() or farmer.phone,
        'phone': farmer.phone,
        'is_active': farmer.is_active,
        'is_verified': farmer.is_verified,
        'village': mapping.village.name if mapping and mapping.village else '',
        'village_id': mapping.village_id if mapping else None,
        'mandal': mapping.village.mandal.name if mapping and mapping.village else '',
        'district': mapping.village.mandal.district.name if mapping and mapping.village else '',
        'state': mapping.village.mandal.district.state.name if mapping and mapping.village else '',
        'mapped_at': mapping.mapped_at if mapping else None,
        'farm': {
            'land_area_acres': str(fp.land_area_acres) if fp and fp.land_area_acres else None,
            'land_ownership': fp.land_ownership if fp else '',
            'crops_cultivated': fp.crops_cultivated if fp else [],
            'irrigation_type': fp.irrigation_type if fp else '',
            'verification_status': fp.status if fp else 'not_registered',
            'full_address': fp.full_address if fp else '',
        },
        'produce_listings': listing_data,
        'collection_history': collection_data,
    })


# ─── 05.05b Farmer Produce (dedicated endpoint) ───────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_farmer_produce(request, farmer_id):
    err = _require_dealer(request)
    if err:
        return err

    if not _farmer_authorized(request.user, farmer_id):
        return Response({'error': 'Farmer not in your network'}, status=status.HTTP_403_FORBIDDEN)

    listings = ProduceListing.objects.filter(
        farmer_id=farmer_id
    ).select_related('farmer', 'crop_variety__category').prefetch_related('images')

    status_filter = request.GET.get('status')
    if status_filter:
        listings = listings.filter(status=status_filter)

    data = [{
        'id': l.id,
        'crop': l.crop_variety.name,
        'category': l.crop_variety.category.name,
        'available_quantity': float(l.available_quantity),
        'reserved_quantity': float(l.reserved_quantity),
        'unit': l.unit,
        'farmer_asking_price': float(l.farmer_asking_price),
        'grade': l.grade,
        'harvest_date': l.harvest_date,
        'status': l.status,
        'images': [
            request.build_absolute_uri(img.image.url)
            for img in l.images.all() if img.image
        ],
        'created_at': l.created_at,
    } for l in listings]

    return Response(data)


# ─── 05.06 Farmer Invitation / Onboarding ────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def dealer_invite_farmer(request):
    """
    Dealer records an invitation for a farmer to join.
    Does NOT create a User account or bypass OTP.
    Farmer must register independently via the normal OTP flow.
    """
    err = _require_dealer(request)
    if err:
        return err

    village_id = request.data.get('village_id')
    farmer_name = request.data.get('farmer_name', '').strip()
    farmer_phone = request.data.get('farmer_phone', '').strip()
    land_area = request.data.get('land_area_acres')
    crops = request.data.get('crops_cultivated', [])
    notes = request.data.get('notes', '')

    if not village_id or not farmer_name or not farmer_phone:
        return Response(
            {'error': 'village_id, farmer_name, and farmer_phone are required'},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Dealer must be authorized for this village
    if not _village_authorized(request.user, village_id):
        return Response(
            {'error': 'Village not in your authorized assignments'},
            status=status.HTTP_403_FORBIDDEN
        )

    # Check if farmer already exists and is already mapped
    existing_user = User.objects.filter(phone=farmer_phone).first()
    if existing_user and _farmer_authorized(request.user, existing_user.id):
        return Response(
            {'error': 'Farmer with this phone is already in your network'},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        invitation, created = FarmerInvitation.objects.update_or_create(
            dealer=request.user,
            farmer_phone=farmer_phone,
            defaults={
                'village_id': village_id,
                'farmer_name': farmer_name,
                'land_area_acres': land_area or None,
                'crops_cultivated': crops if isinstance(crops, list) else [],
                'notes': notes,
                'status': 'pending',
                'farmer_user': existing_user,
            }
        )
    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    # If farmer already registered, auto-map them
    if existing_user and existing_user.role == 'farmer':
        from locations.models import Village
        village = Village.objects.filter(id=village_id).first()
        DealerFarmerMapping.objects.get_or_create(
            dealer=request.user,
            farmer=existing_user,
            defaults={'village_id': village_id, 'is_active': True}
        )
        invitation.status = 'mapped'
        invitation.farmer_user = existing_user
        invitation.save(update_fields=['status', 'farmer_user'])

    return Response({
        'id': invitation.id,
        'status': invitation.status,
        'farmer_name': invitation.farmer_name,
        'farmer_phone': invitation.farmer_phone,
        'village_id': invitation.village_id,
        'created': created,
    }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_invitations(request):
    err = _require_dealer(request)
    if err:
        return err

    invitations = FarmerInvitation.objects.filter(
        dealer=request.user
    ).select_related('village__mandal__district', 'farmer_user').order_by('-invited_at')

    status_filter = request.GET.get('status')
    if status_filter:
        invitations = invitations.filter(status=status_filter)

    data = [{
        'id': inv.id,
        'farmer_name': inv.farmer_name,
        'farmer_phone': inv.farmer_phone,
        'village': inv.village.name,
        'district': inv.village.mandal.district.name,
        'status': inv.status,
        'land_area_acres': str(inv.land_area_acres) if inv.land_area_acres else None,
        'crops_cultivated': inv.crops_cultivated,
        'farmer_registered': inv.farmer_user_id is not None,
        'invited_at': inv.invited_at,
    } for inv in invitations]

    return Response(data)


# ─── 05.07 Farmer Verification Status ────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_farmer_verification(request, farmer_id):
    err = _require_dealer(request)
    if err:
        return err

    if not _farmer_authorized(request.user, farmer_id):
        return Response({'error': 'Farmer not in your network'}, status=status.HTTP_403_FORBIDDEN)

    try:
        farmer = User.objects.get(id=farmer_id)
    except User.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    from accounts.registration import FarmerProfile
    from accounts.models import KYCDocument
    fp = FarmerProfile.objects.filter(user=farmer).first()

    # Dealer sees registration status only — not KYC document files
    return Response({
        'farmer_id': farmer.id,
        'farmer_name': farmer.get_full_name() or farmer.phone,
        'is_verified': farmer.is_verified,
        'registration_status': fp.status if fp else 'not_registered',
        'submitted_at': fp.submitted_at if fp else None,
        'reviewed_at': fp.reviewed_at if fp else None,
        'admin_remarks': fp.admin_remarks if fp else '',
        # Dealer cannot see rejection_reason or KYC document files
    })


# ─── 05.08 Village Produce Overview ──────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_produce(request):
    err = _require_dealer(request)
    if err:
        return err

    farmer_ids = _dealer_farmer_ids(request.user)
    village_ids = _dealer_village_ids(request.user)

    qs = ProduceListing.objects.filter(
        farmer_id__in=farmer_ids
    ).select_related('farmer', 'crop_variety__category', 'village').prefetch_related('images')

    # Filters
    village_id = request.GET.get('village_id')
    category_id = request.GET.get('category_id')
    variety_id = request.GET.get('variety_id')
    listing_status = request.GET.get('status', 'active')
    grade = request.GET.get('grade')
    search = request.GET.get('q', '').strip()

    if village_id:
        try:
            village_id = int(village_id)
        except (ValueError, TypeError):
            return Response({'error': 'village_id must be a number'}, status=status.HTTP_400_BAD_REQUEST)
        if village_id not in village_ids:
            return Response({'error': 'Village not authorized'}, status=status.HTTP_403_FORBIDDEN)
        qs = qs.filter(village_id=village_id)
    if category_id:
        qs = qs.filter(crop_variety__category_id=category_id)
    if variety_id:
        qs = qs.filter(crop_variety_id=variety_id)
    if listing_status:
        qs = qs.filter(status=listing_status)
    if grade:
        qs = qs.filter(grade=grade)
    if search:
        qs = qs.filter(
            Q(crop_variety__name__icontains=search) |
            Q(farmer__first_name__icontains=search) |
            Q(farmer__last_name__icontains=search)
        )

    # Pagination
    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    data = [{
        'id': l.id,
        'farmer_id': l.farmer_id,
        'farmer_name': l.farmer.get_full_name() or l.farmer.phone,
        'village': l.village.name if l.village else l.village_name,
        'crop': l.crop_variety.name,
        'category': l.crop_variety.category.name,
        'available_quantity': float(l.available_quantity),
        'reserved_quantity': float(l.reserved_quantity),
        'unit': l.unit,
        'farmer_asking_price': float(l.farmer_asking_price),
        'grade': l.grade,
        'harvest_date': l.harvest_date,
        'status': l.status,
        'images': [
            request.build_absolute_uri(img.image.url)
            for img in l.images.all() if img.image
        ],
        'created_at': l.created_at,
    } for l in qs]

    return Response({'count': total, 'page': page, 'page_size': page_size, 'results': data})


# ─── 05.09 Dealer Activity (read-only collection summary) ────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_activity(request):
    err = _require_dealer(request)
    if err:
        return err

    # Collection orders created by this dealer
    orders = VillageCollectionOrder.objects.filter(
        dealer=request.user
    ).select_related('village', 'crop_variety').order_by('-created_at')[:20]

    order_data = []
    for o in orders:
        items = VillageCollectionItem.objects.filter(
            collection_order=o
        ).select_related('farmer', 'produce_listing__crop_variety')
        item_data = [{
            'id': ci.id,
            'farmer': ci.farmer.get_full_name() or ci.farmer.phone,
            'crop': ci.produce_listing.crop_variety.name if ci.produce_listing else '',
            'listed_quantity': float(ci.listed_quantity),
            'final_accepted_quantity': float(ci.final_accepted_quantity),
            'farmer_agreed_price': float(ci.farmer_agreed_price),
            'payment_entitlement': float(ci.payment_entitlement),
            'status': ci.status,
        } for ci in items]

        order_data.append({
            'id': o.id,
            'village': o.village.name,
            'crop': o.crop_variety.name,
            'collection_date': o.collection_date,
            'status': o.status,
            'total_quantity': float(o.total_quantity),
            'unit': o.unit,
            'items': item_data,
            'created_at': o.created_at,
        })

    return Response(order_data)


# ─── 05.10 Dealer Earnings ────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_earnings(request):
    err = _require_dealer(request)
    if err:
        return err

    from payments.models import Commission
    commissions = Commission.objects.filter(
        dealer=request.user
    ).select_related('booking').order_by('-created_at')

    total = commissions.aggregate(s=Sum('amount'))['s'] or 0
    pending = commissions.filter(is_withdrawn=False).aggregate(s=Sum('amount'))['s'] or 0
    withdrawn = commissions.filter(is_withdrawn=True).aggregate(s=Sum('amount'))['s'] or 0

    transactions = [{
        'id': c.id,
        'booking_id': c.booking.booking_id if c.booking else '',
        'service': c.booking.service if c.booking else '',
        'amount': float(c.amount),
        'is_withdrawn': c.is_withdrawn,
        'created_at': c.created_at,
    } for c in commissions[:30]]

    return Response({
        'summary': {
            'total': float(total),
            'pending': float(pending),
            'withdrawn': float(withdrawn),
        },
        'note': 'Earnings shown are booking commissions only. Produce collection earnings are pending business rule confirmation.',
        'transactions': transactions,
    })


# ─── 05.11 Dealer Profile ─────────────────────────────────────────────────────

@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def dealer_profile(request):
    err = _require_dealer(request)
    if err:
        return err

    from accounts.registration import DealerProfile
    profile, _ = DealerProfile.objects.get_or_create(user=request.user)

    if request.method == 'GET':
        village_ids = _dealer_village_ids(request.user)
        from locations.models import Village
        assigned_villages = Village.objects.filter(
            id__in=village_ids
        ).select_related('mandal__district')
        villages_data = [{
            'id': v.id,
            'name': v.name,
            'mandal': v.mandal.name,
            'district': v.mandal.district.name,
        } for v in assigned_villages]

        return Response({
            'id': request.user.id,
            'name': request.user.get_full_name(),
            'phone': request.user.phone,
            'business_name': profile.business_name,
            'business_type': profile.business_type,
            'business_address': profile.business_address,
            'pincode': profile.pincode,
            'gst_number': profile.gst_number,
            'pan_number': profile.pan_number,
            'state_id': profile.state_ref_id,
            'district_id': profile.district_ref_id,
            'mandal_id': profile.mandal_ref_id,
            'village_id': profile.village_ref_id,
            'profile_photo': request.build_absolute_uri(profile.profile_photo.url) if profile.profile_photo else None,
            'registration_status': profile.status,
            'assigned_villages': villages_data,
        })

    # PATCH — only permitted fields; dealer cannot change role or village assignments
    ALLOWED = ['business_name', 'business_type', 'business_address', 'pincode']
    for field in ALLOWED:
        if field in request.data:
            setattr(profile, field, request.data[field])
    profile.save(update_fields=ALLOWED + ['updated_at'])

    return Response({'status': 'updated'})
