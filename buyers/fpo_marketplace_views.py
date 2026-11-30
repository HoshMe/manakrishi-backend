"""
Phase 08 — FPO-side Buyer Marketplace Views
Endpoints under /api/v2/fpo/
"""
import logging
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status as http_status

from fpo.models import FPOProfile, FPOInventoryLot, FPOStockMovement
from buyers.models import (
    BuyerProfile, BuyerRequirement,
    BuyerOffer, OfferRevision,
    BulkPurchaseOrder, PurchaseOrderLotAllocation,
)
from marketplace.models import CropVariety

logger = logging.getLogger(__name__)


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
        logger.warning('Notification failed: %s', e)


def _require_fpo(request):
    try:
        fpo = FPOProfile.objects.get(contact_person=request.user, status='active')
        return fpo, None
    except FPOProfile.DoesNotExist:
        return None, Response(
            {'error': 'Active FPO profile required'},
            status=http_status.HTTP_403_FORBIDDEN
        )


def _is_offer_expired(offer):
    if offer.expires_at and timezone.now() > offer.expires_at:
        return True
    latest = offer.revisions.order_by('-revision_number').first()
    if latest and latest.valid_until and timezone.now() > latest.valid_until:
        return True
    return False


# ─── 08.08 FPO Requirement Discovery ─────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_buyer_requirements(request):
    """FPO discovers published buyer requirements."""
    fpo, err = _require_fpo(request)
    if err:
        return err

    qs = BuyerRequirement.objects.filter(
        status='published'
    ).select_related('buyer', 'crop_variety__category')

    # Auto-expire past expires_at
    now = timezone.now()
    expired_ids = qs.filter(expires_at__lt=now).values_list('id', flat=True)
    if expired_ids:
        BuyerRequirement.objects.filter(pk__in=expired_ids).update(status='expired')
        qs = qs.exclude(pk__in=expired_ids)

    crop_id = request.GET.get('crop_variety_id')
    grade = request.GET.get('grade')
    district = request.GET.get('district')
    min_qty = request.GET.get('min_quantity')

    if crop_id:
        qs = qs.filter(crop_variety_id=crop_id)
    if grade:
        qs = qs.filter(preferred_grade=grade)
    if district:
        qs = qs.filter(delivery_district__icontains=district)
    if min_qty:
        try:
            qs = qs.filter(required_quantity__gte=Decimal(min_qty))
        except Exception:
            pass

    # Check FPO inventory match for each requirement
    fpo_lots = FPOInventoryLot.objects.filter(
        fpo=fpo, status='available', available_quantity__gt=0
    )
    fpo_variety_ids = set(fpo_lots.values_list('crop_variety_id', flat=True))

    results = []
    for req in qs.order_by('-created_at')[:50]:
        can_fulfill = req.crop_variety_id in fpo_variety_ids
        matching_qty = _d(
            fpo_lots.filter(crop_variety_id=req.crop_variety_id).aggregate(
                s=Sum('available_quantity')
            )['s']
        ) if can_fulfill else 0.0

        results.append({
            'id': req.id,
            'crop': req.crop_variety.name,
            'category': req.crop_variety.category.name,
            'crop_variety_id': req.crop_variety_id,
            'required_quantity': _d(req.required_quantity),
            'unit': req.unit,
            'max_price_per_unit': _d(req.max_price_per_unit) if req.max_price_per_unit else None,
            'preferred_grade': req.preferred_grade,
            'delivery_state': req.delivery_state,
            'delivery_district': req.delivery_district,
            'required_by_date': req.required_by_date,
            'expires_at': req.expires_at,
            'buyer_type': req.buyer.buyer_type,
            'buyer_company': req.buyer.company_name,
            # NOTE: buyer personal contact not exposed
            'can_fulfill': can_fulfill,
            'fpo_available_quantity': matching_qty,
            'published_at': req.published_at,
        })

    return Response(results)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_buyer_requirement_detail(request, req_id):
    fpo, err = _require_fpo(request)
    if err:
        return err
    try:
        req = BuyerRequirement.objects.select_related(
            'buyer', 'crop_variety__category'
        ).get(pk=req_id, status='published')
    except BuyerRequirement.DoesNotExist:
        return Response({'error': 'Not found or not published'}, status=404)

    # FPO's matching inventory
    matching_lots = FPOInventoryLot.objects.filter(
        fpo=fpo, crop_variety_id=req.crop_variety_id,
        status='available', available_quantity__gt=0
    ).select_related('warehouse', 'source_village')

    return Response({
        'id': req.id,
        'crop': req.crop_variety.name,
        'category': req.crop_variety.category.name,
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
        'buyer_type': req.buyer.buyer_type,
        'buyer_company': req.buyer.company_name,
        'matching_lots': [{
            'id': l.id,
            'grade': l.grade,
            'unit': l.unit,
            'available_quantity': _d(l.available_quantity),
            'warehouse': l.warehouse.name if l.warehouse else '',
            'source_village': l.source_village.name if l.source_village else '',
        } for l in matching_lots],
    })


# ─── 08.09 FPO Offer Submission ───────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_offers(request):
    fpo, err = _require_fpo(request)
    if err:
        return err
    qs = BuyerOffer.objects.filter(fpo=fpo).select_related('crop_variety', 'buyer')
    status_f = request.GET.get('status')
    if status_f:
        qs = qs.filter(status=status_f)
    return Response([{
        'id': o.id,
        'offer_type': o.offer_type,
        'buyer': o.buyer.company_name or str(o.buyer.user),
        'crop': o.crop_variety.name,
        'grade': o.grade,
        'current_quantity': _d(o.current_quantity),
        'current_price_per_unit': _d(o.current_price_per_unit),
        'current_total_value': _d(o.current_total_value),
        'status': o.status,
        'expires_at': o.expires_at,
        'created_at': o.created_at,
    } for o in qs.order_by('-created_at')])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_submit_offer(request):
    """FPO responds to a buyer requirement with an offer."""
    fpo, err = _require_fpo(request)
    if err:
        return err

    req_id = request.data.get('requirement_id')
    lot_ids = request.data.get('inventory_lot_ids', [])
    quantity_raw = request.data.get('quantity')
    price_raw = request.data.get('price_per_unit')
    commercial_terms = request.data.get('commercial_terms', '')
    valid_until = request.data.get('valid_until') or None
    notes = request.data.get('notes', '')

    if not req_id or not lot_ids or quantity_raw is None or price_raw is None:
        return Response({'error': 'requirement_id, inventory_lot_ids, quantity, price_per_unit required'}, status=400)

    try:
        req = BuyerRequirement.objects.get(pk=req_id, status='published')
    except BuyerRequirement.DoesNotExist:
        return Response({'error': 'Requirement not found or not published'}, status=404)

    try:
        qty = Decimal(str(quantity_raw))
        price = Decimal(str(price_raw))
    except InvalidOperation:
        return Response({'error': 'quantity and price_per_unit must be numbers'}, status=400)

    if qty <= 0 or price <= 0:
        return Response({'error': 'quantity and price must be positive'}, status=400)

    # Validate lots belong to this FPO
    lots = FPOInventoryLot.objects.filter(
        pk__in=lot_ids, fpo=fpo, status='available', available_quantity__gt=0
    )
    if lots.count() != len(lot_ids):
        return Response({'error': 'One or more lots not found or unavailable'}, status=400)

    total_available = lots.aggregate(s=Sum('available_quantity'))['s'] or Decimal('0')
    if qty > total_available:
        return Response({
            'error': f'Offered quantity {qty} exceeds available {total_available}'
        }, status=400)

    # Lots must match requirement crop variety
    variety_ids = set(lots.values_list('crop_variety_id', flat=True))
    if len(variety_ids) != 1 or variety_ids.pop() != req.crop_variety_id:
        return Response({'error': 'Lots must match the requirement crop variety'}, status=400)

    grades = set(lots.values_list('grade', flat=True))
    grade = grades.pop() if len(grades) == 1 else ''

    with transaction.atomic():
        offer = BuyerOffer.objects.create(
            offer_type='requirement_response',
            buyer=req.buyer,
            fpo=fpo,
            requirement=req,
            crop_variety=req.crop_variety,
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
            submitted_by_role='fpo',
            submitted_by=request.user,
            action='initial_offer',
            quantity=qty,
            unit=offer.unit,
            price_per_unit=price,
            commercial_terms=commercial_terms,
            valid_until=valid_until,
            notes=notes,
        )
        # Update requirement status
        if req.status == 'published':
            req.status = 'offers_received'
            req.save(update_fields=['status', 'updated_at'])

    _notify(req.buyer.user, 'new_fpo_offer',
            'New Offer Received',
            f'{fpo.name} submitted an offer for {req.crop_variety.name}',
            {'offer_id': offer.id, 'requirement_id': req.id})
    return Response({'id': offer.id, 'status': offer.status}, status=201)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_offer_detail(request, offer_id):
    fpo, err = _require_fpo(request)
    if err:
        return err
    try:
        offer = BuyerOffer.objects.select_related(
            'crop_variety', 'fpo', 'buyer', 'requirement'
        ).get(pk=offer_id, fpo=fpo)
    except BuyerOffer.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    revisions = offer.revisions.select_related('submitted_by').order_by('revision_number')
    return Response({
        'id': offer.id,
        'offer_type': offer.offer_type,
        'buyer': offer.buyer.company_name or str(offer.buyer.user),
        'buyer_type': offer.buyer.buyer_type,
        'fpo': offer.fpo.name,
        'requirement_id': offer.requirement_id,
        'crop': offer.crop_variety.name,
        'grade': offer.grade,
        'unit': offer.unit,
        'inventory_lot_ids': offer.inventory_lot_ids,
        'current_quantity': _d(offer.current_quantity),
        'current_price_per_unit': _d(offer.current_price_per_unit),
        'current_total_value': _d(offer.current_total_value),
        'status': offer.status,
        'expires_at': offer.expires_at,
        'created_at': offer.created_at,
        'revisions': [{
            'id': r.id,
            'revision_number': r.revision_number,
            'submitted_by_role': r.submitted_by_role,
            'action': r.action,
            'quantity': _d(r.quantity),
            'price_per_unit': _d(r.price_per_unit),
            'total_value': _d(r.total_value),
            'commercial_terms': r.commercial_terms,
            'valid_until': r.valid_until,
            'notes': r.notes,
            'created_at': r.created_at,
        } for r in revisions],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_offer_counter(request, offer_id):
    """FPO submits a counter offer."""
    fpo, err = _require_fpo(request)
    if err:
        return err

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
        try:
            offer = BuyerOffer.objects.select_for_update().get(pk=offer_id, fpo=fpo)
        except BuyerOffer.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        if offer.status not in ('pending', 'countered'):
            return Response({'error': f'Cannot counter in status={offer.status}'}, status=400)
        if _is_offer_expired(offer):
            offer.status = 'expired'
            offer.save(update_fields=['status', 'updated_at'])
            return Response({'error': 'Offer has expired'}, status=400)

        # Validate quantity against available lots
        lots = FPOInventoryLot.objects.filter(
            pk__in=offer.inventory_lot_ids, fpo=fpo, status='available'
        )
        total_available = lots.aggregate(s=Sum('available_quantity'))['s'] or Decimal('0')
        if qty > total_available:
            return Response({'error': f'Counter quantity {qty} exceeds available {total_available}'}, status=400)

        last_rev = offer.revisions.order_by('-revision_number').first()
        rev = OfferRevision.objects.create(
            offer=offer,
            revision_number=(last_rev.revision_number + 1) if last_rev else 1,
            submitted_by_role='fpo',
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

    _notify(offer.buyer.user, 'fpo_counter_offer',
            'FPO Counter Offer',
            f'{fpo.name} sent a counter offer for {offer.crop_variety.name}',
            {'offer_id': offer.id})
    return Response({'id': offer.id, 'revision': rev.revision_number, 'status': offer.status})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_offer_accept(request, offer_id):
    """
    FPO accepts buyer's offer. Creates purchase order and reserves inventory.
    Idempotent.
    """
    fpo, err = _require_fpo(request)
    if err:
        return err

    with transaction.atomic():
        try:
            offer = BuyerOffer.objects.select_for_update().get(pk=offer_id, fpo=fpo)
        except BuyerOffer.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)

        if offer.order_created:
            try:
                existing = BulkPurchaseOrder.objects.get(offer=offer)
                return Response({'order_id': existing.order_id, 'status': 'already_created'})
            except BulkPurchaseOrder.DoesNotExist:
                pass

        if offer.status not in ('pending', 'countered'):
            return Response({'error': f'Cannot accept in status={offer.status}'}, status=400)
        if _is_offer_expired(offer):
            offer.status = 'expired'
            offer.save(update_fields=['status', 'updated_at'])
            return Response({'error': 'Offer has expired'}, status=400)

        last_rev = offer.revisions.order_by('-revision_number').first()
        if not last_rev:
            return Response({'error': 'No revision found'}, status=400)

        lots = list(FPOInventoryLot.objects.select_for_update().filter(
            pk__in=offer.inventory_lot_ids, fpo=fpo, status='available'
        ))
        total_available = sum(l.available_quantity for l in lots)
        if offer.current_quantity > total_available:
            return Response({'error': f'Insufficient inventory. Available: {total_available}'}, status=400)

        accept_rev = OfferRevision.objects.create(
            offer=offer,
            revision_number=last_rev.revision_number + 1,
            submitted_by_role='fpo',
            submitted_by=request.user,
            action='accepted',
            quantity=offer.current_quantity,
            unit=offer.unit,
            price_per_unit=offer.current_price_per_unit,
            commercial_terms=request.data.get('commercial_terms', last_rev.commercial_terms),
            notes=request.data.get('notes', ''),
            previous_revision=last_rev,
        )

        order = BulkPurchaseOrder.objects.create(
            buyer=offer.buyer,
            fpo=fpo,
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

    _notify(offer.buyer.user, 'purchase_order_created',
            'Purchase Order Created',
            f'Order {order.order_id} confirmed for {offer.crop_variety.name}',
            {'order_id': order.id, 'order_ref': order.order_id})
    return Response({'order_id': order.order_id, 'order_pk': order.id,
                     'status': order.status}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_offer_reject(request, offer_id):
    fpo, err = _require_fpo(request)
    if err:
        return err
    with transaction.atomic():
        try:
            offer = BuyerOffer.objects.select_for_update().get(pk=offer_id, fpo=fpo)
        except BuyerOffer.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        if offer.status not in ('pending', 'countered'):
            return Response({'error': f'Cannot reject in status={offer.status}'}, status=400)
        last_rev = offer.revisions.order_by('-revision_number').first()
        OfferRevision.objects.create(
            offer=offer,
            revision_number=(last_rev.revision_number + 1) if last_rev else 1,
            submitted_by_role='fpo',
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
    _notify(offer.buyer.user, 'offer_rejected',
            'Offer Rejected', f'{fpo.name} rejected the offer for {offer.crop_variety.name}',
            {'offer_id': offer.id})
    return Response({'status': 'rejected'})


# ─── 08.15 FPO Order Management ───────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_buyer_orders(request):
    fpo, err = _require_fpo(request)
    if err:
        return err
    qs = BulkPurchaseOrder.objects.filter(fpo=fpo).select_related('crop_variety', 'buyer')
    status_f = request.GET.get('status')
    if status_f:
        qs = qs.filter(status=status_f)
    return Response([{
        'id': o.id,
        'order_id': o.order_id,
        'buyer': o.buyer.company_name or str(o.buyer.user),
        'buyer_type': o.buyer.buyer_type,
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
def fpo_buyer_order_detail(request, order_id):
    fpo, err = _require_fpo(request)
    if err:
        return err
    try:
        order = BulkPurchaseOrder.objects.select_related(
            'crop_variety', 'buyer', 'offer', 'confirmed_revision'
        ).prefetch_related('lot_allocations__lot').get(pk=order_id, fpo=fpo)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    allocations = [{
        'lot_id': a.lot_id,
        'grade': a.lot.grade,
        'unit': a.lot.unit,
        'reserved_quantity': _d(a.reserved_quantity),
        'released_quantity': _d(a.released_quantity),
        'dispatched_quantity': _d(a.dispatched_quantity),
        'warehouse': a.lot.warehouse.name if a.lot.warehouse else '',
    } for a in order.lot_allocations.all()]

    return Response({
        'id': order.id,
        'order_id': order.order_id,
        'buyer': order.buyer.company_name or str(order.buyer.user),
        'buyer_type': order.buyer.buyer_type,
        'buyer_state': order.buyer.state,
        'buyer_district': order.buyer.district,
        'crop': order.crop_variety.name,
        'grade': order.grade,
        'total_quantity': _d(order.total_quantity),
        'unit': order.unit,
        'agreed_price_per_unit': _d(order.agreed_price_per_unit),
        'total_amount': _d(order.total_amount),
        'status': order.status,
        'delivery_address': order.delivery_address,
        'commercial_terms': order.commercial_terms,
        'offer_id': order.offer_id,
        'reservation_released': order.reservation_released,
        'created_at': order.created_at,
        'lot_allocations': allocations,
    })
