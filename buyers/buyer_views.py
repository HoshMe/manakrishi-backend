"""
Phase 08 — Bulk Buyer Marketplace
All buyer endpoints under /api/v2/buyer/
All FPO marketplace endpoints under /api/v2/fpo/
"""
import logging
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Sum, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status as http_status

from .models import (
    BuyerProfile, BuyerDocument, BuyerRequirement,
    BuyerOffer, OfferRevision,
    BulkPurchaseOrder, PurchaseOrderLotAllocation,
    BuyerVerificationHistory,
)
from fpo.models import FPOProfile, FPOInventoryLot, FPOStockMovement
from marketplace.models import CropCategory, CropVariety

logger = logging.getLogger(__name__)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _d(v):
    try:
        f = float(v or 0)
        return 0.0 if f != f else f
    except (TypeError, ValueError):
        return 0.0


def _notify(user, notif_type, title, body, data=None):
    try:
        from notifications.models import Notification
        Notification.objects.create(
            user=user, type=notif_type, title=title, body=body, data=data or {}
        )
    except Exception as e:
        logger.warning('Notification failed user=%s type=%s: %s', user.id, notif_type, e)


def _require_buyer(request):
    """Return (profile, None) or (None, 403 Response)."""
    try:
        profile = BuyerProfile.objects.get(user=request.user)
        return profile, None
    except BuyerProfile.DoesNotExist:
        return None, Response(
            {'error': 'Buyer profile not found'},
            status=http_status.HTTP_404_NOT_FOUND
        )


def _require_active_buyer(request):
    """Return (profile, None) only if status='active'."""
    profile, err = _require_buyer(request)
    if err:
        return None, err
    if profile.status != 'active':
        return None, Response(
            {'error': 'Buyer account not yet verified. Status: ' + profile.status},
            status=http_status.HTTP_403_FORBIDDEN
        )
    return profile, None


def _require_fpo(request):
    try:
        fpo = FPOProfile.objects.get(contact_person=request.user, status='active')
        return fpo, None
    except FPOProfile.DoesNotExist:
        return None, Response(
            {'error': 'Active FPO profile required'},
            status=http_status.HTTP_403_FORBIDDEN
        )


def _lot_data(lot):
    return {
        'id': lot.id,
        'crop': lot.crop_variety.name,
        'crop_variety_id': lot.crop_variety_id,
        'grade': lot.grade,
        'unit': lot.unit,
        'available_quantity': _d(lot.available_quantity),
        'fpo_name': lot.fpo.name,
        'fpo_id': lot.fpo_id,
        'warehouse': lot.warehouse.name if lot.warehouse else '',
        'source_village': lot.source_village.name if lot.source_village else '',
        'farmer_agreed_price': _d(lot.farmer_agreed_price),
        'receipt_date': lot.receipt_date,
        'status': lot.status,
    }


# ─── 08.02 Buyer Profile ──────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def buyer_profile(request):
    if request.method == 'GET':
        profile, err = _require_buyer(request)
        if err:
            return err
        docs = profile.documents.all()
        return Response({
            'id': profile.id,
            'buyer_type': profile.buyer_type,
            'company_name': profile.company_name,
            'contact_person': profile.contact_person,
            'alternate_phone': profile.alternate_phone,
            'email': profile.email,
            'gst_number': profile.gst_number,
            'pan_number': profile.pan_number,
            'state': profile.state,
            'district': profile.district,
            'address': profile.address,
            'pincode': profile.pincode,
            'procurement_categories': profile.procurement_categories,
            'status': profile.status,
            'admin_remarks': profile.admin_remarks,
            'rejection_reason': profile.rejection_reason,
            'submitted_at': profile.submitted_at,
            'reviewed_at': profile.reviewed_at,
            'created_at': profile.created_at,
            'documents': [{'id': d.id, 'doc_type': d.doc_type, 'status': d.status,
                           'uploaded_at': d.uploaded_at} for d in docs],
        })

    # POST — register
    if BuyerProfile.objects.filter(user=request.user).exists():
        return Response({'error': 'Buyer profile already exists'}, status=400)
    data = request.data
    profile = BuyerProfile.objects.create(
        user=request.user,
        buyer_type=data.get('buyer_type', ''),
        company_name=data.get('company_name', ''),
        contact_person=data.get('contact_person', ''),
        alternate_phone=data.get('alternate_phone', ''),
        email=data.get('email', ''),
        gst_number=data.get('gst_number', ''),
        pan_number=data.get('pan_number', ''),
        state=data.get('state', ''),
        district=data.get('district', ''),
        address=data.get('address', ''),
        pincode=data.get('pincode', ''),
        procurement_categories=data.get('procurement_categories', []),
        status='draft',
    )
    _notify(request.user, 'buyer_registration_submitted',
            'Registration Submitted',
            'Your buyer registration has been submitted for review.',
            {'buyer_id': profile.id})
    return Response({'id': profile.id, 'status': profile.status}, status=201)


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def buyer_profile_update(request):
    profile, err = _require_buyer(request)
    if err:
        return err
    if profile.status == 'active':
        allowed = ['alternate_phone', 'email', 'address', 'pincode',
                   'procurement_categories', 'contact_person']
    else:
        allowed = ['buyer_type', 'company_name', 'contact_person', 'alternate_phone',
                   'email', 'gst_number', 'pan_number', 'state', 'district',
                   'address', 'pincode', 'procurement_categories']
    for f in allowed:
        if f in request.data:
            setattr(profile, f, request.data[f])
    profile.save()
    return Response({'status': 'updated'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_submit_verification(request):
    """Submit profile for admin review."""
    profile, err = _require_buyer(request)
    if err:
        return err
    if profile.status not in ('draft', 'correction_required'):
        return Response({'error': f'Cannot submit from status={profile.status}'}, status=400)
    old_status = profile.status
    profile.status = 'submitted'
    profile.submitted_at = timezone.now()
    profile.save(update_fields=['status', 'submitted_at', 'updated_at'])
    BuyerVerificationHistory.objects.create(
        buyer=profile, action='submitted',
        previous_status=old_status, new_status='submitted',
        actor=request.user,
    )
    _notify(request.user, 'buyer_registration_submitted',
            'Verification Submitted',
            'Your buyer verification has been submitted.',
            {'buyer_id': profile.id})
    return Response({'status': 'submitted'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_verification_status(request):
    profile, err = _require_buyer(request)
    if err:
        return err
    history = profile.verification_history.all()[:10]
    return Response({
        'status': profile.status,
        'admin_remarks': profile.admin_remarks,
        'rejection_reason': profile.rejection_reason,
        'submitted_at': profile.submitted_at,
        'reviewed_at': profile.reviewed_at,
        'history': [{'action': h.action, 'new_status': h.new_status,
                     'remarks': h.remarks, 'created_at': h.created_at}
                    for h in history],
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def buyer_documents(request):
    profile, err = _require_buyer(request)
    if err:
        return err
    if request.method == 'GET':
        docs = profile.documents.all()
        return Response([{'id': d.id, 'doc_type': d.doc_type, 'status': d.status,
                          'remarks': d.remarks, 'uploaded_at': d.uploaded_at} for d in docs])
    doc_type = request.data.get('doc_type', 'other')
    doc_image = request.FILES.get('doc_image')
    if not doc_image:
        return Response({'error': 'doc_image is required'}, status=400)
    from payments.file_validators import validate_document_upload
    err_response = validate_document_upload(doc_image)
    if err_response:
        return err_response
    doc = BuyerDocument.objects.create(buyer=profile, doc_type=doc_type, doc_image=doc_image)
    return Response({'id': doc.id, 'doc_type': doc.doc_type, 'status': doc.status}, status=201)


# ─── 08.04 Buyer Dashboard ────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_dashboard(request):
    profile, err = _require_buyer(request)
    if err:
        return err

    reqs = BuyerRequirement.objects.filter(buyer=profile)
    offers = BuyerOffer.objects.filter(buyer=profile)
    orders = BulkPurchaseOrder.objects.filter(buyer=profile)

    # Recent available lots for discovery
    recent_lots = FPOInventoryLot.objects.filter(
        status='available', available_quantity__gt=0
    ).select_related('crop_variety', 'fpo', 'warehouse').order_by('-created_at')[:6]

    # If no FPO lots, fall back to active farmer produce listings
    if not recent_lots.exists():
        from marketplace.models import ProduceListing
        produce = ProduceListing.objects.filter(
            status='active', available_quantity__gt=0
        ).select_related('crop_variety__category', 'farmer', 'village').order_by('-created_at')[:6]
        recent_lots_data = [{
            'id': p.id,
            'crop': p.crop_variety.name if p.crop_variety else '',
            'crop_variety_id': p.crop_variety_id,
            'grade': p.grade,
            'unit': p.unit,
            'available_quantity': _d(p.available_quantity),
            'fpo_name': p.farmer.get_full_name() or p.farmer.phone,
            'fpo_id': None,
            'warehouse': '',
            'source_village': p.village.name if p.village else p.district,
            'farmer_agreed_price': _d(p.farmer_asking_price),
            'price_per_unit': _d(p.farmer_asking_price),
            'receipt_date': p.harvest_date.isoformat() if p.harvest_date else None,
            'status': p.status,
            'source': 'listing',
        } for p in produce]
    else:
        recent_lots_data = [_lot_data(l) for l in recent_lots]

    return Response({
        'verification_status': profile.status,
        'stats': {
            'active_requirements': reqs.filter(status='published').count(),
            'pending_offers': offers.filter(status='pending').count(),
            'active_negotiations': offers.filter(status='countered').count(),
            'confirmed_orders': orders.filter(status__in=['confirmed', 'reserved']).count(),
        },
        'recent_lots': recent_lots_data,
        'recent_requirements': [{
            'id': r.id,
            'crop': r.crop_variety.name,
            'required_quantity': _d(r.required_quantity),
            'unit': r.unit,
            'status': r.status,
            'created_at': r.created_at,
        } for r in reqs.order_by('-created_at')[:5]],
        'recent_offers': [{
            'id': o.id,
            'crop': o.crop_variety.name,
            'fpo': o.fpo.name,
            'current_quantity': _d(o.current_quantity),
            'current_price_per_unit': _d(o.current_price_per_unit),
            'status': o.status,
            'created_at': o.created_at,
        } for o in offers.select_related('crop_variety', 'fpo').order_by('-created_at')[:5]],
    })


# ─── 08.05 Marketplace Discovery ─────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_marketplace(request):
    """
    Discover eligible FPO inventory.
    Excludes: rejected, damaged, reserved, dispatched, unavailable.
    Does NOT expose farmer personal info.
    """
    qs = FPOInventoryLot.objects.filter(
        status='available',
        available_quantity__gt=0,
        fpo__status='active',
    ).select_related('crop_variety__category', 'fpo', 'warehouse', 'source_village')

    # Filters
    crop_id = request.GET.get('crop_variety_id')
    category_id = request.GET.get('category_id')
    grade = request.GET.get('grade')
    fpo_id = request.GET.get('fpo_id')
    state = request.GET.get('state')
    district = request.GET.get('district')
    min_qty = request.GET.get('min_quantity')
    max_qty = request.GET.get('max_quantity')
    min_price = request.GET.get('min_price')
    max_price = request.GET.get('max_price')

    if crop_id:
        qs = qs.filter(crop_variety_id=crop_id)
    if category_id:
        qs = qs.filter(crop_variety__category_id=category_id)
    if grade:
        qs = qs.filter(grade=grade)
    if fpo_id:
        qs = qs.filter(fpo_id=fpo_id)
    if state:
        qs = qs.filter(fpo__state__icontains=state)
    if district:
        qs = qs.filter(fpo__district__icontains=district)
    if min_qty:
        try:
            qs = qs.filter(available_quantity__gte=Decimal(min_qty))
        except Exception:
            pass
    if max_qty:
        try:
            qs = qs.filter(available_quantity__lte=Decimal(max_qty))
        except Exception:
            pass
    if min_price:
        try:
            qs = qs.filter(farmer_agreed_price__gte=Decimal(min_price))
        except Exception:
            pass
    if max_price:
        try:
            qs = qs.filter(farmer_agreed_price__lte=Decimal(max_price))
        except Exception:
            pass

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    results = []
    for lot in qs:
        results.append({
            'id': lot.id,
            'crop': lot.crop_variety.name,
            'category': lot.crop_variety.category.name,
            'crop_variety_id': lot.crop_variety_id,
            'grade': lot.grade,
            'unit': lot.unit,
            'available_quantity': _d(lot.available_quantity),
            'farmer_agreed_price': _d(lot.farmer_agreed_price),
            'fpo_id': lot.fpo_id,
            'fpo_name': lot.fpo.name,
            'fpo_state': lot.fpo.state,
            'fpo_district': lot.fpo.district,
            'warehouse': lot.warehouse.name if lot.warehouse else '',
            'source_village': lot.source_village.name if lot.source_village else '',
            'receipt_date': lot.receipt_date,
            'created_at': lot.created_at,
            # NOTE: source_farmer is intentionally excluded from marketplace view
        })

    return Response({'count': total, 'page': page, 'page_size': page_size, 'results': results})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_marketplace_detail(request, lot_id):
    """Produce detail — handles both FPOInventoryLot and ProduceListing."""
    source = request.GET.get('source', 'lot')

    # ProduceListing path (fallback when no FPO inventory)
    if source == 'listing':
        from marketplace.models import ProduceListing
        try:
            listing = ProduceListing.objects.select_related(
                'crop_variety__category', 'farmer', 'village'
            ).get(pk=lot_id, status='active', available_quantity__gt=0)
        except ProduceListing.DoesNotExist:
            return Response({'error': 'Not found or not available'}, status=404)
        return Response({
            'id': listing.id,
            'crop': listing.crop_variety.name,
            'category': listing.crop_variety.category.name if listing.crop_variety.category else '',
            'crop_variety_id': listing.crop_variety_id,
            'grade': listing.grade,
            'unit': listing.unit,
            'available_quantity': _d(listing.available_quantity),
            'farmer_agreed_price': _d(listing.farmer_asking_price),
            'price_per_unit': _d(listing.farmer_asking_price),
            'fpo_id': None,
            'fpo_name': listing.farmer.get_full_name() or listing.farmer.phone,
            'fpo_state': listing.state,
            'fpo_district': listing.district,
            'fpo_address': '',
            'warehouse': '',
            'warehouse_location': '',
            'source_village': listing.village.name if listing.village else listing.district,
            'receipt_date': listing.harvest_date.isoformat() if listing.harvest_date else None,
            'created_at': listing.created_at,
            'source': 'listing',
            'description': listing.description,
        })

    # FPO Inventory Lot path (default)
    try:
        lot = FPOInventoryLot.objects.select_related(
            'crop_variety__category', 'fpo', 'warehouse', 'source_village',
            'fpo_collection_item__fpo_collection',
        ).get(pk=lot_id, status='available', available_quantity__gt=0, fpo__status='active')
    except FPOInventoryLot.DoesNotExist:
        return Response({'error': 'Not found or not available'}, status=404)

    village_name = lot.source_village.name if lot.source_village else ''

    return Response({
        'id': lot.id,
        'crop': lot.crop_variety.name,
        'category': lot.crop_variety.category.name,
        'crop_variety_id': lot.crop_variety_id,
        'grade': lot.grade,
        'unit': lot.unit,
        'available_quantity': _d(lot.available_quantity),
        'farmer_agreed_price': _d(lot.farmer_agreed_price),
        'fpo_id': lot.fpo_id,
        'fpo_name': lot.fpo.name,
        'fpo_state': lot.fpo.state,
        'fpo_district': lot.fpo.district,
        'fpo_address': lot.fpo.address,
        'warehouse': lot.warehouse.name if lot.warehouse else '',
        'warehouse_location': lot.warehouse.location if lot.warehouse else '',
        'source_village': village_name,
        'receipt_date': lot.receipt_date,
        'created_at': lot.created_at,
        'source': 'lot',
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_marketplace_categories(request):
    cats = CropCategory.objects.filter(is_active=True).prefetch_related('varieties')
    return Response([{
        'id': c.id, 'name': c.name, 'slug': c.slug,
        'varieties': [{'id': v.id, 'name': v.name} for v in c.varieties.filter(is_active=True)],
    } for c in cats])


# ─── 08.07 Buyer Requirements ─────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def buyer_requirements(request):
    profile, err = _require_buyer(request)
    if err:
        return err

    if request.method == 'GET':
        qs = BuyerRequirement.objects.filter(buyer=profile).select_related('crop_variety')
        status_f = request.GET.get('status')
        if status_f:
            qs = qs.filter(status=status_f)
        return Response([{
            'id': r.id,
            'crop': r.crop_variety.name,
            'crop_variety_id': r.crop_variety_id,
            'required_quantity': _d(r.required_quantity),
            'unit': r.unit,
            'max_price_per_unit': _d(r.max_price_per_unit) if r.max_price_per_unit else None,
            'preferred_grade': r.preferred_grade,
            'delivery_state': r.delivery_state,
            'delivery_district': r.delivery_district,
            'required_by_date': r.required_by_date,
            'expires_at': r.expires_at,
            'status': r.status,
            'published_at': r.published_at,
            'created_at': r.created_at,
        } for r in qs])

    # POST — create requirement
    crop_variety_id = request.data.get('crop_variety_id')
    required_quantity = request.data.get('required_quantity')
    if not crop_variety_id or not required_quantity:
        return Response({'error': 'crop_variety_id and required_quantity are required'}, status=400)
    try:
        variety = CropVariety.objects.get(pk=crop_variety_id, is_active=True)
    except CropVariety.DoesNotExist:
        return Response({'error': 'Crop variety not found'}, status=400)
    try:
        qty = Decimal(str(required_quantity))
    except InvalidOperation:
        return Response({'error': 'required_quantity must be a number'}, status=400)
    if qty <= 0:
        return Response({'error': 'required_quantity must be positive'}, status=400)

    max_price = request.data.get('max_price_per_unit')
    if max_price is not None:
        try:
            max_price = Decimal(str(max_price))
        except InvalidOperation:
            return Response({'error': 'max_price_per_unit must be a number'}, status=400)

    req = BuyerRequirement.objects.create(
        buyer=profile,
        crop_variety=variety,
        required_quantity=qty,
        unit=request.data.get('unit', 'kg'),
        max_price_per_unit=max_price,
        preferred_grade=request.data.get('preferred_grade', ''),
        delivery_state=request.data.get('delivery_state', ''),
        delivery_district=request.data.get('delivery_district', ''),
        delivery_mandal=request.data.get('delivery_mandal', ''),
        delivery_address=request.data.get('delivery_address', ''),
        required_by_date=request.data.get('required_by_date') or None,
        preferred_date_from=request.data.get('preferred_date_from') or None,
        preferred_date_to=request.data.get('preferred_date_to') or None,
        expires_at=request.data.get('expires_at') or None,
        packaging_requirements=request.data.get('packaging_requirements', ''),
        additional_specifications=request.data.get('additional_specifications', ''),
        notes=request.data.get('notes', ''),
        status='draft',
    )
    return Response({'id': req.id, 'status': req.status}, status=201)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def buyer_requirement_detail(request, req_id):
    profile, err = _require_buyer(request)
    if err:
        return err
    try:
        req = BuyerRequirement.objects.get(pk=req_id, buyer=profile)
    except BuyerRequirement.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if request.method == 'GET':
        offers = req.offers.select_related('fpo').all()
        return Response({
            'id': req.id,
            'crop': req.crop_variety.name,
            'crop_variety_id': req.crop_variety_id,
            'required_quantity': _d(req.required_quantity),
            'unit': req.unit,
            'max_price_per_unit': _d(req.max_price_per_unit) if req.max_price_per_unit else None,
            'preferred_grade': req.preferred_grade,
            'delivery_state': req.delivery_state,
            'delivery_district': req.delivery_district,
            'delivery_mandal': req.delivery_mandal,
            'delivery_address': req.delivery_address,
            'required_by_date': req.required_by_date,
            'preferred_date_from': req.preferred_date_from,
            'preferred_date_to': req.preferred_date_to,
            'expires_at': req.expires_at,
            'packaging_requirements': req.packaging_requirements,
            'additional_specifications': req.additional_specifications,
            'notes': req.notes,
            'status': req.status,
            'published_at': req.published_at,
            'created_at': req.created_at,
            'offers': [{'id': o.id, 'fpo': o.fpo.name, 'status': o.status,
                        'current_quantity': _d(o.current_quantity),
                        'current_price_per_unit': _d(o.current_price_per_unit),
                        'created_at': o.created_at} for o in offers],
        })

    # PATCH — only allowed on draft/correction_required
    if req.status not in ('draft', 'correction_required'):
        return Response({'error': f'Cannot edit requirement in status={req.status}'}, status=400)
    editable = ['required_quantity', 'unit', 'max_price_per_unit', 'preferred_grade',
                'delivery_state', 'delivery_district', 'delivery_mandal', 'delivery_address',
                'required_by_date', 'preferred_date_from', 'preferred_date_to', 'expires_at',
                'packaging_requirements', 'additional_specifications', 'notes']
    for f in editable:
        if f in request.data:
            setattr(req, f, request.data[f] or None if f.endswith('_date') or f == 'expires_at' else request.data[f])
    req.save()
    return Response({'status': 'updated'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_requirement_publish(request, req_id):
    profile, err = _require_active_buyer(request)
    if err:
        return err
    try:
        req = BuyerRequirement.objects.get(pk=req_id, buyer=profile)
    except BuyerRequirement.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    if req.status not in ('draft', 'correction_required'):
        return Response({'error': f'Cannot publish from status={req.status}'}, status=400)
    req.status = 'published'
    req.published_at = timezone.now()
    req.save(update_fields=['status', 'published_at', 'updated_at'])
    return Response({'status': 'published'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_requirement_cancel(request, req_id):
    profile, err = _require_buyer(request)
    if err:
        return err
    try:
        req = BuyerRequirement.objects.get(pk=req_id, buyer=profile)
    except BuyerRequirement.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    if req.status in ('fulfilled', 'cancelled'):
        return Response({'error': f'Already {req.status}'}, status=400)
    req.status = 'cancelled'
    req.save(update_fields=['status', 'updated_at'])
    return Response({'status': 'cancelled'})


# ─── 08.09 / 08.10 / 08.11 Offers & Negotiation ──────────────────────────────

def _offer_detail(offer):
    revisions = offer.revisions.select_related('submitted_by').order_by('revision_number')
    return {
        'id': offer.id,
        'offer_type': offer.offer_type,
        'buyer_id': offer.buyer_id,
        'buyer': offer.buyer.company_name or str(offer.buyer.user),
        'fpo_id': offer.fpo_id,
        'fpo': offer.fpo.name,
        'requirement_id': offer.requirement_id,
        'crop': offer.crop_variety.name,
        'crop_variety_id': offer.crop_variety_id,
        'grade': offer.grade,
        'unit': offer.unit,
        'inventory_lot_ids': offer.inventory_lot_ids,
        'current_quantity': _d(offer.current_quantity),
        'current_price_per_unit': _d(offer.current_price_per_unit),
        'current_total_value': _d(offer.current_total_value),
        'status': offer.status,
        'expires_at': offer.expires_at,
        'created_at': offer.created_at,
        'updated_at': offer.updated_at,
        'revisions': [{
            'id': r.id,
            'revision_number': r.revision_number,
            'submitted_by_role': r.submitted_by_role,
            'submitted_by': r.submitted_by.get_full_name() if r.submitted_by else '',
            'action': r.action,
            'quantity': _d(r.quantity),
            'unit': r.unit,
            'price_per_unit': _d(r.price_per_unit),
            'total_value': _d(r.total_value),
            'commercial_terms': r.commercial_terms,
            'valid_until': r.valid_until,
            'notes': r.notes,
            'created_at': r.created_at,
        } for r in revisions],
    }


def _is_offer_expired(offer):
    if offer.expires_at and timezone.now() > offer.expires_at:
        return True
    latest = offer.revisions.order_by('-revision_number').first()
    if latest and latest.valid_until and timezone.now() > latest.valid_until:
        return True
    return False


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_offers(request):
    profile, err = _require_buyer(request)
    if err:
        return err
    qs = BuyerOffer.objects.filter(buyer=profile).select_related('crop_variety', 'fpo')
    status_f = request.GET.get('status')
    if status_f:
        qs = qs.filter(status=status_f)
    return Response([{
        'id': o.id,
        'offer_type': o.offer_type,
        'fpo': o.fpo.name,
        'crop': o.crop_variety.name,
        'grade': o.grade,
        'current_quantity': _d(o.current_quantity),
        'current_price_per_unit': _d(o.current_price_per_unit),
        'current_total_value': _d(o.current_total_value),
        'status': o.status,
        'expires_at': o.expires_at,
        'created_at': o.created_at,
    } for o in qs.order_by('-created_at')])


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_offer_detail(request, offer_id):
    profile, err = _require_buyer(request)
    if err:
        return err
    try:
        offer = BuyerOffer.objects.select_related(
            'crop_variety', 'fpo', 'buyer', 'requirement'
        ).get(pk=offer_id, buyer=profile)
    except BuyerOffer.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    return Response(_offer_detail(offer))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_create_direct_offer(request):
    """
    Buyer initiates a direct offer against specific FPO inventory lots.
    Does NOT reserve stock — only creates the negotiation thread.
    """
    profile, err = _require_active_buyer(request)
    if err:
        return err

    fpo_id = request.data.get('fpo_id')
    lot_ids = request.data.get('inventory_lot_ids', [])
    quantity_raw = request.data.get('quantity')
    price_raw = request.data.get('price_per_unit')
    commercial_terms = request.data.get('commercial_terms', '')
    valid_until = request.data.get('valid_until') or None
    notes = request.data.get('notes', '')

    if not fpo_id or not lot_ids or quantity_raw is None or price_raw is None:
        return Response({'error': 'fpo_id, inventory_lot_ids, quantity, price_per_unit required'}, status=400)

    try:
        fpo = FPOProfile.objects.get(pk=fpo_id, status='active')
    except FPOProfile.DoesNotExist:
        return Response({'error': 'FPO not found'}, status=404)

    try:
        qty = Decimal(str(quantity_raw))
        price = Decimal(str(price_raw))
    except InvalidOperation:
        return Response({'error': 'quantity and price_per_unit must be numbers'}, status=400)

    if qty <= 0 or price <= 0:
        return Response({'error': 'quantity and price must be positive'}, status=400)

    # Validate lots belong to this FPO and have enough available stock
    lots = FPOInventoryLot.objects.filter(
        pk__in=lot_ids, fpo=fpo, status='available', available_quantity__gt=0
    )
    if lots.count() != len(lot_ids):
        return Response({'error': 'One or more inventory lots not found or unavailable'}, status=400)

    total_available = lots.aggregate(s=Sum('available_quantity'))['s'] or Decimal('0')
    if qty > total_available:
        return Response({
            'error': f'Requested quantity {qty} exceeds total available {total_available}'
        }, status=400)

    # All lots must be same crop variety
    variety_ids = set(lots.values_list('crop_variety_id', flat=True))
    if len(variety_ids) != 1:
        return Response({'error': 'All lots must be the same crop variety'}, status=400)
    variety = CropVariety.objects.get(pk=variety_ids.pop())

    grades = set(lots.values_list('grade', flat=True))
    grade = grades.pop() if len(grades) == 1 else ''

    with transaction.atomic():
        offer = BuyerOffer.objects.create(
            offer_type='direct_offer',
            buyer=profile,
            fpo=fpo,
            crop_variety=variety,
            grade=grade,
            unit=lots.first().unit,
            inventory_lot_ids=list(lot_ids),
            current_quantity=qty,
            current_price_per_unit=price,
            last_action_by=request.user,
            status='pending',
            expires_at=valid_until,
        )
        OfferRevision.objects.create(
            offer=offer,
            revision_number=1,
            submitted_by_role='buyer',
            submitted_by=request.user,
            action='initial_offer',
            quantity=qty,
            unit=offer.unit,
            price_per_unit=price,
            commercial_terms=commercial_terms,
            valid_until=valid_until,
            notes=notes,
        )

    _notify(fpo.contact_person, 'new_fpo_offer',
            'New Direct Offer',
            f'{profile.company_name or request.user.phone} submitted a direct offer for {variety.name}',
            {'offer_id': offer.id})
    return Response({'id': offer.id, 'status': offer.status}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_offer_counter(request, offer_id):
    """Buyer submits a counter offer."""
    profile, err = _require_active_buyer(request)
    if err:
        return err
    try:
        offer = BuyerOffer.objects.select_for_update().get(pk=offer_id, buyer=profile)
    except BuyerOffer.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if offer.status not in ('pending', 'countered'):
        return Response({'error': f'Cannot counter offer in status={offer.status}'}, status=400)
    if _is_offer_expired(offer):
        offer.status = 'expired'
        offer.save(update_fields=['status', 'updated_at'])
        return Response({'error': 'Offer has expired'}, status=400)

    # Buyer can only counter if last action was by FPO
    last_rev = offer.revisions.order_by('-revision_number').first()
    if last_rev and last_rev.submitted_by_role == 'buyer' and last_rev.action not in ('initial_offer',):
        return Response({'error': 'Waiting for FPO response'}, status=400)

    quantity_raw = request.data.get('quantity')
    price_raw = request.data.get('price_per_unit')
    if quantity_raw is None or price_raw is None:
        return Response({'error': 'quantity and price_per_unit required'}, status=400)
    try:
        qty = Decimal(str(quantity_raw))
        price = Decimal(str(price_raw))
    except InvalidOperation:
        return Response({'error': 'quantity and price_per_unit must be numbers'}, status=400)

    with transaction.atomic():
        offer = BuyerOffer.objects.select_for_update().get(pk=offer_id)
        next_rev = (last_rev.revision_number + 1) if last_rev else 1
        rev = OfferRevision.objects.create(
            offer=offer,
            revision_number=next_rev,
            submitted_by_role='buyer',
            submitted_by=request.user,
            action='counter_offer',
            quantity=qty,
            unit=offer.unit,
            price_per_unit=price,
            commercial_terms=request.data.get('commercial_terms', ''),
            valid_until=request.data.get('valid_until') or None,
            notes=request.data.get('notes', ''),
            previous_revision=last_rev,
        )
        offer.current_quantity = qty
        offer.current_price_per_unit = price
        offer.status = 'countered'
        offer.last_action_by = request.user
        offer.save(update_fields=['current_quantity', 'current_price_per_unit',
                                  'current_total_value', 'status', 'last_action_by', 'updated_at'])

    _notify(offer.fpo.contact_person, 'buyer_counter_offer',
            'Buyer Counter Offer',
            f'Counter offer received for {offer.crop_variety.name}',
            {'offer_id': offer.id})
    return Response({'id': offer.id, 'revision': rev.revision_number, 'status': offer.status})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_offer_accept(request, offer_id):
    """
    Buyer accepts the latest FPO offer revision.
    Creates a purchase order and reserves inventory atomically.
    Idempotent: retried calls return the existing order.
    """
    profile, err = _require_active_buyer(request)
    if err:
        return err

    with transaction.atomic():
        try:
            offer = BuyerOffer.objects.select_for_update().get(pk=offer_id, buyer=profile)
        except BuyerOffer.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        # Idempotency guard
        if offer.order_created:
            try:
                existing_order = BulkPurchaseOrder.objects.get(offer=offer)
                return Response({'order_id': existing_order.order_id,
                                 'status': 'already_created'})
            except BulkPurchaseOrder.DoesNotExist:
                pass

        if offer.status == 'accepted' and offer.order_created:
            return Response({'error': 'Order already created'}, status=400)
        if offer.status not in ('pending', 'countered'):
            return Response({'error': f'Cannot accept offer in status={offer.status}'}, status=400)
        if _is_offer_expired(offer):
            offer.status = 'expired'
            offer.save(update_fields=['status', 'updated_at'])
            return Response({'error': 'Offer has expired'}, status=400)

        last_rev = offer.revisions.order_by('-revision_number').first()
        if not last_rev:
            return Response({'error': 'No offer revision found'}, status=400)

        # Validate inventory still available
        lot_ids = offer.inventory_lot_ids
        lots = list(FPOInventoryLot.objects.select_for_update().filter(
            pk__in=lot_ids, fpo=offer.fpo, status='available'
        ))
        total_available = sum(l.available_quantity for l in lots)
        if offer.current_quantity > total_available:
            return Response({
                'error': f'Insufficient inventory. Available: {total_available}, Required: {offer.current_quantity}'
            }, status=400)

        # Create acceptance revision
        accept_rev = OfferRevision.objects.create(
            offer=offer,
            revision_number=last_rev.revision_number + 1,
            submitted_by_role='buyer',
            submitted_by=request.user,
            action='accepted',
            quantity=offer.current_quantity,
            unit=offer.unit,
            price_per_unit=offer.current_price_per_unit,
            commercial_terms=request.data.get('commercial_terms', last_rev.commercial_terms),
            notes=request.data.get('notes', ''),
            previous_revision=last_rev,
        )

        # Create purchase order
        order = BulkPurchaseOrder.objects.create(
            buyer=profile,
            fpo=offer.fpo,
            crop_variety=offer.crop_variety,
            grade=offer.grade,
            total_quantity=offer.current_quantity,
            unit=offer.unit,
            agreed_price_per_unit=offer.current_price_per_unit,
            status='confirmed',
            delivery_address=request.data.get('delivery_address', ''),
            commercial_terms=last_rev.commercial_terms,
            offer=offer,
            confirmed_revision=accept_rev,
        )

        # Reserve inventory across lots (greedy allocation)
        remaining = offer.current_quantity
        for lot in lots:
            if remaining <= 0:
                break
            reserve_qty = min(lot.available_quantity, remaining)
            qty_before = lot.available_quantity
            lot.available_quantity -= reserve_qty
            lot.reserved_quantity += reserve_qty
            if lot.available_quantity <= 0:
                lot.status = 'reserved'
            lot.save(update_fields=['available_quantity', 'reserved_quantity', 'status', 'updated_at'])
            FPOStockMovement.objects.create(
                lot=lot, movement_type='reservation',
                quantity=reserve_qty, unit=lot.unit,
                quantity_before=qty_before,
                quantity_after=lot.available_quantity,
                actor=request.user,
                reason=f'Reserved for order {order.order_id}',
                reference_id=order.order_id,
            )
            PurchaseOrderLotAllocation.objects.create(
                order=order, lot=lot, reserved_quantity=reserve_qty
            )
            remaining -= reserve_qty

        order.status = 'reserved'
        order.save(update_fields=['status', 'updated_at'])

        offer.status = 'accepted'
        offer.order_created = True
        offer.last_action_by = request.user
        offer.save(update_fields=['status', 'order_created', 'last_action_by', 'updated_at'])

    _notify(offer.fpo.contact_person, 'purchase_order_created',
            'Purchase Order Created',
            f'Order {order.order_id} created for {offer.crop_variety.name}',
            {'order_id': order.id, 'order_ref': order.order_id})
    _notify(request.user, 'inventory_reservation_completed',
            'Inventory Reserved',
            f'Inventory reserved for order {order.order_id}',
            {'order_id': order.id})
    return Response({'order_id': order.order_id, 'order_pk': order.id,
                     'status': order.status}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_offer_reject(request, offer_id):
    profile, err = _require_buyer(request)
    if err:
        return err
    with transaction.atomic():
        try:
            offer = BuyerOffer.objects.select_for_update().get(pk=offer_id, buyer=profile)
        except BuyerOffer.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        if offer.status not in ('pending', 'countered'):
            return Response({'error': f'Cannot reject offer in status={offer.status}'}, status=400)
        last_rev = offer.revisions.order_by('-revision_number').first()
        OfferRevision.objects.create(
            offer=offer,
            revision_number=(last_rev.revision_number + 1) if last_rev else 1,
            submitted_by_role='buyer',
            submitted_by=request.user,
            action='rejected',
            quantity=offer.current_quantity,
            unit=offer.unit,
            price_per_unit=offer.current_price_per_unit,
            notes=request.data.get('notes', ''),
            previous_revision=last_rev,
        )
        offer.status = 'rejected'
        offer.last_action_by = request.user
        offer.save(update_fields=['status', 'last_action_by', 'updated_at'])
    _notify(offer.fpo.contact_person, 'offer_rejected',
            'Offer Rejected', f'Buyer rejected offer for {offer.crop_variety.name}',
            {'offer_id': offer.id})
    return Response({'status': 'rejected'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_offer_withdraw(request, offer_id):
    profile, err = _require_buyer(request)
    if err:
        return err
    with transaction.atomic():
        try:
            offer = BuyerOffer.objects.select_for_update().get(pk=offer_id, buyer=profile)
        except BuyerOffer.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        if offer.status not in ('pending', 'countered'):
            return Response({'error': f'Cannot withdraw offer in status={offer.status}'}, status=400)
        last_rev = offer.revisions.order_by('-revision_number').first()
        OfferRevision.objects.create(
            offer=offer,
            revision_number=(last_rev.revision_number + 1) if last_rev else 1,
            submitted_by_role='buyer',
            submitted_by=request.user,
            action='withdrawn',
            quantity=offer.current_quantity,
            unit=offer.unit,
            price_per_unit=offer.current_price_per_unit,
            notes=request.data.get('notes', ''),
            previous_revision=last_rev,
        )
        offer.status = 'withdrawn'
        offer.last_action_by = request.user
        offer.save(update_fields=['status', 'last_action_by', 'updated_at'])
    return Response({'status': 'withdrawn'})


# ─── 08.12 / 08.14 Buyer Purchase Orders ─────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_orders(request):
    profile, err = _require_buyer(request)
    if err:
        return err
    qs = BulkPurchaseOrder.objects.filter(buyer=profile).select_related('crop_variety', 'fpo')
    status_f = request.GET.get('status')
    fpo_f = request.GET.get('fpo_id')
    crop_f = request.GET.get('crop_variety_id')
    if status_f:
        qs = qs.filter(status=status_f)
    if fpo_f:
        qs = qs.filter(fpo_id=fpo_f)
    if crop_f:
        qs = qs.filter(crop_variety_id=crop_f)
    return Response([{
        'id': o.id,
        'order_id': o.order_id,
        'fpo': o.fpo.name if o.fpo else '',
        'crop': o.crop_variety.name,
        'grade': o.grade,
        'total_quantity': _d(o.total_quantity),
        'unit': o.unit,
        'agreed_price_per_unit': _d(o.agreed_price_per_unit),
        'total_amount': _d(o.total_amount),
        'status': o.status,
        'created_at': o.created_at,
    } for o in qs.order_by('-created_at')])


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_order_detail(request, order_id):
    profile, err = _require_buyer(request)
    if err:
        return err
    try:
        order = BulkPurchaseOrder.objects.select_related(
            'crop_variety', 'fpo', 'offer', 'confirmed_revision'
        ).prefetch_related('lot_allocations__lot__crop_variety').get(pk=order_id, buyer=profile)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    allocations = [{
        'lot_id': a.lot_id,
        'crop': a.lot.crop_variety.name,
        'grade': a.lot.grade,
        'reserved_quantity': _d(a.reserved_quantity),
        'released_quantity': _d(a.released_quantity),
        'dispatched_quantity': _d(a.dispatched_quantity),
    } for a in order.lot_allocations.all()]

    return Response({
        'id': order.id,
        'order_id': order.order_id,
        'fpo': order.fpo.name if order.fpo else '',
        'crop': order.crop_variety.name,
        'grade': order.grade,
        'total_quantity': _d(order.total_quantity),
        'unit': order.unit,
        'agreed_price_per_unit': _d(order.agreed_price_per_unit),
        'total_amount': _d(order.total_amount),
        'status': order.status,
        'delivery_address': order.delivery_address,
        'commercial_terms': order.commercial_terms,
        'notes': order.notes,
        'offer_id': order.offer_id,
        'reservation_released': order.reservation_released,
        'cancelled_at': order.cancelled_at,
        'cancel_reason': order.cancel_reason,
        'created_at': order.created_at,
        'lot_allocations': allocations,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_order_cancel(request, order_id):
    """Cancel order and release inventory reservations exactly once."""
    profile, err = _require_buyer(request)
    if err:
        return err

    with transaction.atomic():
        try:
            order = BulkPurchaseOrder.objects.select_for_update().get(pk=order_id, buyer=profile)
        except BulkPurchaseOrder.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        if order.status in ('dispatched', 'delivered'):
            return Response({'error': 'Cannot cancel dispatched/delivered order'}, status=400)
        if order.status == 'cancelled':
            return Response({'error': 'Already cancelled'}, status=400)

        reason = request.data.get('reason', '').strip()
        if not reason:
            return Response({'error': 'reason is required'}, status=400)

        order.status = 'cancelled'
        order.cancelled_by = request.user
        order.cancel_reason = reason
        order.cancelled_at = timezone.now()
        order.save(update_fields=['status', 'cancelled_by', 'cancel_reason',
                                  'cancelled_at', 'updated_at'])

        # Release reservations exactly once
        if not order.reservation_released:
            allocations = list(PurchaseOrderLotAllocation.objects.select_for_update().filter(
                order=order
            ).select_related('lot'))
            for alloc in allocations:
                lot = alloc.lot
                release_qty = alloc.reserved_quantity - alloc.released_quantity
                if release_qty <= 0:
                    continue
                qty_before = lot.available_quantity
                lot.available_quantity += release_qty
                lot.reserved_quantity = max(Decimal('0'), lot.reserved_quantity - release_qty)
                if lot.reserved_quantity == 0 and lot.status == 'reserved':
                    lot.status = 'available'
                lot.save(update_fields=['available_quantity', 'reserved_quantity', 'status', 'updated_at'])
                FPOStockMovement.objects.create(
                    lot=lot, movement_type='reservation_release',
                    quantity=release_qty, unit=lot.unit,
                    quantity_before=qty_before,
                    quantity_after=lot.available_quantity,
                    actor=request.user,
                    reason=f'Order {order.order_id} cancelled: {reason}',
                    reference_id=order.order_id,
                )
                alloc.released_quantity += release_qty
                alloc.save(update_fields=['released_quantity', 'updated_at'])

            order.reservation_released = True
            order.save(update_fields=['reservation_released', 'updated_at'])

    _notify(order.fpo.contact_person if order.fpo else request.user,
            'purchase_order_cancelled',
            'Purchase Order Cancelled',
            f'Order {order.order_id} has been cancelled',
            {'order_id': order.id})
    return Response({'status': 'cancelled', 'order_id': order.order_id})


# ─── Admin Buyer Verification ─────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_buyer_list(request):
    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=403)
    status_f = request.GET.get('status', '')
    qs = BuyerProfile.objects.select_related('user').all()
    if status_f:
        qs = qs.filter(status=status_f)
    return Response([{
        'id': p.id,
        'user_id': p.user_id,
        'phone': p.user.phone,
        'buyer_type': p.buyer_type,
        'company_name': p.company_name,
        'contact_person': p.contact_person,
        'state': p.state,
        'district': p.district,
        'status': p.status,
        'submitted_at': p.submitted_at,
        'reviewed_at': p.reviewed_at,
        'created_at': p.created_at,
    } for p in qs.order_by('-created_at')])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_buyer_review(request):
    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=403)
    buyer_id = request.data.get('buyer_id')
    action = request.data.get('action')
    remarks = request.data.get('remarks', '')
    rejection_reason = request.data.get('rejection_reason', '')

    if not buyer_id or action not in ('approve', 'reject', 'suspend', 'correction_required', 'under_review'):
        return Response({'error': 'buyer_id and valid action required'}, status=400)

    try:
        profile = BuyerProfile.objects.get(pk=buyer_id)
    except BuyerProfile.DoesNotExist:
        return Response({'error': 'Buyer not found'}, status=404)

    old_status = profile.status
    status_map = {
        'approve': 'active',
        'reject': 'rejected',
        'suspend': 'suspended',
        'correction_required': 'correction_required',
        'under_review': 'under_review',
    }
    new_status = status_map[action]

    profile.status = new_status
    profile.admin_remarks = remarks
    if action == 'reject':
        profile.rejection_reason = rejection_reason
    profile.reviewed_at = timezone.now()
    profile.reviewed_by = request.user
    profile.save(update_fields=['status', 'admin_remarks', 'rejection_reason',
                                'reviewed_at', 'reviewed_by', 'updated_at'])

    BuyerVerificationHistory.objects.create(
        buyer=profile, action=action if action != 'approve' else 'approved',
        previous_status=old_status, new_status=new_status,
        actor=request.user, remarks=remarks, rejection_reason=rejection_reason,
    )

    notif_type = 'buyer_verification_approved' if action == 'approve' else 'buyer_verification_rejected'
    _notify(profile.user, notif_type,
            'Verification ' + ('Approved' if action == 'approve' else action.replace('_', ' ').title()),
            remarks or f'Your buyer account has been {action}d.',
            {'buyer_id': profile.id})
    return Response({'status': new_status})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_buyers(request):
    from rest_framework.permissions import IsAuthenticated
    if request.user.role not in ('admin', 'manager') and not request.user.is_superuser:
        return Response({'error': 'Not authorized'}, status=403)
    status_f = request.GET.get('status', '')
    qs = BuyerProfile.objects.select_related('user').order_by('-created_at')
    if status_f:
        qs = qs.filter(status=status_f)
    data = [{
        'id': b.id,
        'user_id': b.user_id,
        'phone': b.user.phone if b.user else '',
        'buyer_type': b.buyer_type,
        'company_name': b.company_name,
        'contact_person': b.contact_person,
        'state': b.state, 'district': b.district,
        'status': b.status,
        'submitted_at': b.submitted_at.isoformat() if b.submitted_at else None,
        'reviewed_at': b.reviewed_at.isoformat() if b.reviewed_at else None,
        'created_at': b.created_at.isoformat(),
    } for b in qs]
    return Response(data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_review_buyer(request):
    if request.user.role not in ('admin', 'manager') and not request.user.is_superuser:
        return Response({'error': 'Not authorized'}, status=403)
    from django.utils import timezone
    buyer_id = request.data.get('buyer_id')
    action = request.data.get('action')
    remarks = request.data.get('remarks', '')
    rejection_reason = request.data.get('rejection_reason', '')
    try:
        buyer = BuyerProfile.objects.get(id=buyer_id)
    except BuyerProfile.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    status_map = {
        'approve': 'active', 'reject': 'rejected',
        'under_review': 'under_review', 'correction_required': 'correction_required',
    }
    if action not in status_map:
        return Response({'error': 'Invalid action'}, status=400)
    buyer.status = status_map[action]
    buyer.admin_remarks = remarks
    buyer.rejection_reason = rejection_reason
    buyer.reviewed_at = timezone.now()
    buyer.reviewed_by = request.user
    buyer.save()
    from buyers.models import BuyerVerificationHistory
    BuyerVerificationHistory.objects.create(
        buyer=buyer, action=action,
        previous_status=buyer.status, new_status=status_map[action],
        actor=request.user, remarks=remarks, rejection_reason=rejection_reason,
    )
    return Response({'status': buyer.status})
