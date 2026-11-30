"""
Phase 07 — FPO Dashboard, Produce Consolidation & Warehouse Management
All endpoints under /api/v2/fpo/
"""
import logging
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Sum, Count, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status as http_status

from .models import (
    FPOProfile, FPOVillageMapping, FPODealerMapping,
    FPOCollection, FPOCollectionItem,
    FPOWarehouse, FPOInventoryLot, FPOStockMovement,
)

logger = logging.getLogger(__name__)


# ─── Permission helper ────────────────────────────────────────────────────────

def _require_fpo(request):
    """Return (fpo, None) if OK, else (None, 403 Response)."""
    try:
        fpo = FPOProfile.objects.get(contact_person=request.user, status='active')
        return fpo, None
    except FPOProfile.DoesNotExist:
        return None, Response(
            {'error': 'Active FPO profile required'},
            status=http_status.HTTP_403_FORBIDDEN
        )


def _d(value):
    try:
        v = float(value or 0)
        return 0.0 if v != v else v
    except (TypeError, ValueError):
        return 0.0


def _send_fpo_notification(user, notif_type, title, body, data=None):
    try:
        from notifications.models import Notification
        Notification.objects.create(
            user=user, type=notif_type, title=title, body=body, data=data or {}
        )
    except Exception as e:
        logger.warning('FPO notification failed user=%s type=%s: %s', user.id, notif_type, e)


def _stock_move(lot, movement_type, quantity, actor, reason='', reference_id=''):
    """Record an immutable stock movement and update lot quantities atomically."""
    qty_before = lot.available_quantity
    if movement_type == 'receipt':
        lot.available_quantity += quantity
    elif movement_type in ('reservation',):
        lot.reserved_quantity += quantity
        lot.available_quantity -= quantity
    elif movement_type == 'reservation_release':
        lot.reserved_quantity = max(Decimal('0'), lot.reserved_quantity - quantity)
        lot.available_quantity += quantity
    elif movement_type in ('dispatch',):
        lot.dispatched_quantity += quantity
        lot.available_quantity -= quantity
    elif movement_type in ('damage', 'loss'):
        lot.damaged_quantity += quantity
        lot.available_quantity -= quantity
    elif movement_type == 'adjustment':
        lot.available_quantity += quantity  # quantity can be negative for downward adjustment
    elif movement_type == 'transfer_out':
        lot.available_quantity -= quantity
    elif movement_type == 'transfer_in':
        lot.available_quantity += quantity

    lot.available_quantity = max(Decimal('0'), lot.available_quantity)
    lot.save(update_fields=['available_quantity', 'reserved_quantity', 'dispatched_quantity',
                            'damaged_quantity', 'updated_at'])
    FPOStockMovement.objects.create(
        lot=lot, movement_type=movement_type,
        quantity=abs(quantity), unit=lot.unit,
        quantity_before=qty_before, quantity_after=lot.available_quantity,
        actor=actor, reason=reason, reference_id=str(reference_id),
    )


# ─── 07.02 FPO Dashboard ─────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_dashboard(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    village_ids = list(FPOVillageMapping.objects.filter(fpo=fpo, is_active=True).values_list('village_id', flat=True))
    dealer_ids = list(FPODealerMapping.objects.filter(fpo=fpo, is_active=True).values_list('dealer_id', flat=True))

    collections = FPOCollection.objects.filter(fpo=fpo)
    pending_handovers = collections.filter(status='open').count()
    received = collections.filter(status__in=['received', 'inspecting', 'partially_accepted']).count()
    pending_inspection = collections.filter(status__in=['received', 'inspecting']).count()

    items = FPOCollectionItem.objects.filter(fpo_collection__fpo=fpo)
    accepted_qty = items.aggregate(s=Sum('fpo_accepted_quantity'))['s'] or 0
    rejected_qty = items.aggregate(s=Sum('fpo_rejected_quantity'))['s'] or 0

    lots = FPOInventoryLot.objects.filter(fpo=fpo)
    warehouse_available = lots.aggregate(s=Sum('available_quantity'))['s'] or 0
    warehouse_reserved = lots.aggregate(s=Sum('reserved_quantity'))['s'] or 0

    # Unique farmers from source collection items
    farmer_count = items.values('farmer').distinct().count()

    recent_collections = collections.select_related('crop_variety').order_by('-created_at')[:5]
    recent_movements = FPOStockMovement.objects.filter(
        lot__fpo=fpo
    ).select_related('lot__crop_variety').order_by('-created_at')[:5]

    return Response({
        'network': {
            'villages': len(village_ids),
            'dealers': len(dealer_ids),
            'farmers_represented': farmer_count,
        },
        'handovers': {
            'pending': pending_handovers,
            'received': received,
            'pending_inspection': pending_inspection,
        },
        'produce': {
            'accepted_quantity': _d(accepted_qty),
            'rejected_quantity': _d(rejected_qty),
        },
        'warehouse': {
            'available': _d(warehouse_available),
            'reserved': _d(warehouse_reserved),
        },
        'recent_receipts': [{
            'id': c.id,
            'crop': c.crop_variety.name,
            'status': c.status,
            'total_quantity': _d(c.total_quantity),
            'unit': c.unit,
            'created_at': c.created_at,
        } for c in recent_collections],
        'recent_movements': [{
            'id': m.id,
            'crop': m.lot.crop_variety.name,
            'movement_type': m.movement_type,
            'quantity': _d(m.quantity),
            'unit': m.unit,
            'created_at': m.created_at,
        } for m in recent_movements],
    })


# ─── 07.03 FPO Network ────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_network_villages(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    mappings = FPOVillageMapping.objects.filter(
        fpo=fpo, is_active=True
    ).select_related('village__mandal__district__state')

    data = []
    for m in mappings:
        v = m.village
        item_count = FPOCollectionItem.objects.filter(
            fpo_collection__fpo=fpo,
            village_collection_item__collection_order__village=v
        ).count()
        data.append({
            'id': v.id,
            'name': v.name,
            'mandal': v.mandal.name,
            'district': v.mandal.district.name,
            'state': v.mandal.district.state.name,
            'collection_items': item_count,
            'assigned_at': m.assigned_at,
        })
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_network_dealers(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    mappings = FPODealerMapping.objects.filter(
        fpo=fpo, is_active=True
    ).select_related('dealer')

    data = []
    for m in mappings:
        d = m.dealer
        handover_count = FPOCollection.objects.filter(
            fpo=fpo,
            items__village_collection_item__collection_order__dealer=d
        ).distinct().count()
        data.append({
            'id': d.id,
            'name': d.get_full_name() or d.phone,
            'phone': d.phone,
            'handovers': handover_count,
            'assigned_at': m.assigned_at,
        })
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_network_farmers(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    items = FPOCollectionItem.objects.filter(
        fpo_collection__fpo=fpo
    ).select_related('farmer', 'village_collection_item__collection_order__village').distinct()

    seen = {}
    for item in items:
        fid = item.farmer_id
        if fid not in seen:
            village = ''
            if item.village_collection_item and item.village_collection_item.collection_order:
                village = item.village_collection_item.collection_order.village.name
            seen[fid] = {
                'id': fid,
                'name': item.farmer.get_full_name() or item.farmer.phone,
                'phone': item.farmer.phone,
                'village': village,
                'item_count': 0,
            }
        seen[fid]['item_count'] += 1

    return Response(list(seen.values()))


# ─── 07.04 Incoming Handovers ─────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_handovers(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    qs = FPOCollection.objects.filter(fpo=fpo).select_related('crop_variety').prefetch_related('items')

    status_filter = request.GET.get('status')
    if status_filter:
        qs = qs.filter(status=status_filter)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    results = []
    for fc in qs:
        items = fc.items.all()
        # Derive dealer from first item's source
        dealer_name = ''
        village_name = ''
        first = items.select_related(
            'village_collection_item__collection_order__dealer',
            'village_collection_item__collection_order__village'
        ).first()
        if first and first.village_collection_item and first.village_collection_item.collection_order:
            co = first.village_collection_item.collection_order
            dealer_name = co.dealer.get_full_name() or co.dealer.phone
            village_name = co.village.name if co.village else ''

        results.append({
            'id': fc.id,
            'crop': fc.crop_variety.name,
            'collection_date': fc.collection_date,
            'status': fc.status,
            'total_quantity': _d(fc.total_quantity),
            'unit': fc.unit,
            'farmer_count': items.count(),
            'dealer_name': dealer_name,
            'village_name': village_name,
            'receipt_finalized': fc.receipt_finalized,
            'created_at': fc.created_at,
        })

    return Response({'count': total, 'page': page, 'page_size': page_size, 'results': results})


# ─── 07.05 Handover Detail ────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_handover_detail(request, handover_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        fc = FPOCollection.objects.select_related('crop_variety').get(pk=handover_id, fpo=fpo)
    except FPOCollection.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    items = fc.items.select_related(
        'farmer', 'produce_listing__crop_variety',
        'village_collection_item__collection_order__dealer',
        'village_collection_item__collection_order__village',
    ).all()

    item_data = []
    for fi in items:
        vci = fi.village_collection_item
        dealer_name = ''
        village_name = ''
        collection_ref = ''
        if vci and vci.collection_order:
            co = vci.collection_order
            dealer_name = co.dealer.get_full_name() or co.dealer.phone
            village_name = co.village.name if co.village else ''
            collection_ref = co.collection_reference or ''

        item_data.append({
            'id': fi.id,
            'farmer_id': fi.farmer_id,
            'farmer_name': fi.farmer.get_full_name() or fi.farmer.phone,
            'farmer_phone': fi.farmer.phone,
            'village': village_name,
            'dealer': dealer_name,
            'collection_reference': collection_ref,
            'village_collection_item_id': fi.village_collection_item_id,
            'crop': fi.produce_listing.crop_variety.name if fi.produce_listing else '',
            'unit': fi.unit,
            # Dealer-reported
            'listed_quantity': _d(fi.listed_quantity),
            'dealer_accepted_quantity': _d(fi.collected_quantity),
            # FPO-recorded
            'fpo_received_quantity': _d(fi.fpo_received_quantity),
            'fpo_accepted_quantity': _d(fi.fpo_accepted_quantity),
            'fpo_rejected_quantity': _d(fi.fpo_rejected_quantity),
            # Price — read-only
            'farmer_agreed_price': _d(fi.farmer_agreed_price),
            'grade_observed': fi.grade_observed,
            'inspection_notes': fi.inspection_notes,
            'rejection_reason': fi.rejection_reason,
            'weighing_slip_ref': fi.weighing_slip_ref,
            'stock_generated': fi.stock_generated,
            'status': fi.status,
            'created_at': fi.created_at,
        })

    return Response({
        'id': fc.id,
        'crop': fc.crop_variety.name,
        'collection_date': fc.collection_date,
        'status': fc.status,
        'total_quantity': _d(fc.total_quantity),
        'unit': fc.unit,
        'notes': fc.notes,
        'receipt_finalized': fc.receipt_finalized,
        'received_at': fc.received_at,
        'finalized_at': fc.finalized_at,
        'items': item_data,
    })


# ─── 07.06 Receive Handover ───────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def fpo_handover_receive(request, handover_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        fc = FPOCollection.objects.get(pk=handover_id, fpo=fpo)
    except FPOCollection.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if fc.status not in ('open', 'receiving'):
        return Response({'error': f'Cannot receive handover in status={fc.status}'}, status=400)

    items_data = request.data.get('items', [])
    if not items_data:
        return Response({'error': 'items list is required'}, status=400)

    errors = []
    validated = []
    for idx, entry in enumerate(items_data):
        item_id = entry.get('item_id')
        qty_raw = entry.get('fpo_received_quantity')
        if not item_id or qty_raw is None:
            errors.append(f'Item {idx}: item_id and fpo_received_quantity required')
            continue
        try:
            qty = Decimal(str(qty_raw))
        except InvalidOperation:
            errors.append(f'Item {idx}: quantity must be a number')
            continue
        if qty < 0:
            errors.append(f'Item {idx}: quantity cannot be negative')
            continue
        try:
            fi = FPOCollectionItem.objects.get(pk=item_id, fpo_collection=fc)
        except FPOCollectionItem.DoesNotExist:
            errors.append(f'Item {idx}: item {item_id} not found in this handover')
            continue
        validated.append({'item': fi, 'qty': qty,
                          'slip': entry.get('weighing_slip_ref', ''),
                          'notes': entry.get('notes', '')})

    if errors:
        return Response({'errors': errors}, status=400)

    with transaction.atomic():
        for v in validated:
            fi = v['item']
            fi.fpo_received_quantity = v['qty']
            fi.weighing_slip_ref = v['slip']
            fi.weighed_by = request.user
            fi.weighed_at = timezone.now()
            fi.notes = v['notes'] or fi.notes
            fi.status = 'received'
            fi.save(update_fields=[
                'fpo_received_quantity', 'weighing_slip_ref', 'weighed_by',
                'weighed_at', 'notes', 'status', 'updated_at'
            ])

        fc.status = 'received'
        fc.received_by = request.user
        fc.received_at = timezone.now()
        fc.save(update_fields=['status', 'received_by', 'received_at', 'updated_at'])

        _send_fpo_notification(
            fpo.contact_person, 'fpo_handover_received',
            'Handover Received',
            f'Handover for {fc.crop_variety.name} has been received',
            {'handover_id': fc.id}
        )

    return Response({'status': 'received', 'id': fc.id, 'received_at': fc.received_at})


# ─── 07.07 Quality Inspection ─────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def fpo_handover_inspect(request, handover_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        fc = FPOCollection.objects.get(pk=handover_id, fpo=fpo)
    except FPOCollection.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if fc.status not in ('received', 'inspecting'):
        return Response({'error': f'Cannot inspect handover in status={fc.status}'}, status=400)

    items_data = request.data.get('items', [])
    if not items_data:
        return Response({'error': 'items list is required'}, status=400)

    errors = []
    validated = []
    for idx, entry in enumerate(items_data):
        item_id = entry.get('item_id')
        accepted_raw = entry.get('fpo_accepted_quantity')
        rejected_raw = entry.get('fpo_rejected_quantity')
        if not item_id or accepted_raw is None or rejected_raw is None:
            errors.append(f'Item {idx}: item_id, fpo_accepted_quantity, fpo_rejected_quantity required')
            continue
        try:
            accepted = Decimal(str(accepted_raw))
            rejected = Decimal(str(rejected_raw))
        except InvalidOperation:
            errors.append(f'Item {idx}: quantities must be numbers')
            continue
        if accepted < 0 or rejected < 0:
            errors.append(f'Item {idx}: quantities cannot be negative')
            continue
        try:
            fi = FPOCollectionItem.objects.get(pk=item_id, fpo_collection=fc)
        except FPOCollectionItem.DoesNotExist:
            errors.append(f'Item {idx}: item {item_id} not found')
            continue
        if accepted + rejected > fi.fpo_received_quantity:
            errors.append(
                f'Item {idx}: accepted+rejected ({accepted+rejected}) '
                f'exceeds received ({fi.fpo_received_quantity})'
            )
            continue
        if rejected > 0 and not entry.get('rejection_reason', '').strip():
            errors.append(f'Item {idx}: rejection_reason required when rejecting quantity')
            continue
        validated.append({
            'item': fi, 'accepted': accepted, 'rejected': rejected,
            'grade': entry.get('grade_observed', ''),
            'inspection_notes': entry.get('inspection_notes', ''),
            'rejection_reason': entry.get('rejection_reason', ''),
        })

    if errors:
        return Response({'errors': errors}, status=400)

    with transaction.atomic():
        for v in validated:
            fi = v['item']
            fi.fpo_accepted_quantity = v['accepted']
            fi.fpo_rejected_quantity = v['rejected']
            fi.grade_observed = v['grade']
            fi.inspection_notes = v['inspection_notes']
            fi.rejection_reason = v['rejection_reason']
            if v['accepted'] > 0 and v['rejected'] == 0:
                fi.status = 'accepted'
            elif v['accepted'] > 0 and v['rejected'] > 0:
                fi.status = 'partially_accepted'
            elif v['rejected'] > 0 and v['accepted'] == 0:
                fi.status = 'rejected'
            else:
                fi.status = 'inspecting'
            fi.save(update_fields=[
                'fpo_accepted_quantity', 'fpo_rejected_quantity', 'grade_observed',
                'inspection_notes', 'rejection_reason', 'status', 'updated_at'
            ])

        all_items = list(fc.items.all())
        statuses = {i.status for i in all_items}
        if all(s in ('accepted', 'rejected', 'partially_accepted') for s in statuses):
            if 'accepted' in statuses or 'partially_accepted' in statuses:
                fc.status = 'partially_accepted' if 'rejected' in statuses or 'partially_accepted' in statuses else 'accepted'
            else:
                fc.status = 'rejected'
        else:
            fc.status = 'inspecting'
        fc.save(update_fields=['status', 'updated_at'])

        _send_fpo_notification(
            fpo.contact_person, 'fpo_inspection_completed',
            'Inspection Completed',
            f'Inspection for {fc.crop_variety.name} completed',
            {'handover_id': fc.id}
        )

    return Response({'status': fc.status, 'id': fc.id})


# ─── 07.08 Finalize Handover (generate inventory lots, idempotent) ────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_handover_finalize(request, handover_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        fc = FPOCollection.objects.get(pk=handover_id, fpo=fpo)
    except FPOCollection.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if fc.receipt_finalized:
        return Response({'error': 'Handover already finalized'}, status=400)

    if fc.status not in ('accepted', 'partially_accepted', 'inspecting', 'received'):
        return Response({'error': f'Cannot finalize handover in status={fc.status}'}, status=400)

    warehouse_id = request.data.get('warehouse_id')
    warehouse = None
    if warehouse_id:
        try:
            warehouse = FPOWarehouse.objects.get(pk=warehouse_id, fpo=fpo, is_active=True)
        except FPOWarehouse.DoesNotExist:
            return Response({'error': 'Warehouse not found or not yours'}, status=400)

    lots_created = []
    lots_skipped = []

    with transaction.atomic():
        fc_locked = FPOCollection.objects.select_for_update().get(pk=handover_id)
        if fc_locked.receipt_finalized:
            return Response({'status': 'already_finalized', 'id': fc.id})

        # Lock item rows by ID only (no nullable FK joins with select_for_update)
        item_ids = list(fc_locked.items.filter(
            status__in=['accepted', 'partially_accepted']
        ).values_list('id', flat=True))
        FPOCollectionItem.objects.select_for_update().filter(id__in=item_ids)
        items = list(FPOCollectionItem.objects.filter(id__in=item_ids).select_related(
            'farmer', 'produce_listing__crop_variety',
            'village_collection_item__collection_order__dealer',
            'village_collection_item__collection_order__village'
        ))

        for fi in items:
            if fi.stock_generated:
                lots_skipped.append(fi.id)
                continue
            if fi.fpo_accepted_quantity <= 0:
                continue

            vci = fi.village_collection_item
            source_village = None
            source_dealer = None
            if vci and vci.collection_order:
                source_village = vci.collection_order.village
                source_dealer = vci.collection_order.dealer

            lot = FPOInventoryLot.objects.create(
                fpo=fpo,
                warehouse=warehouse,
                fpo_collection_item=fi,
                crop_variety=fi.produce_listing.crop_variety,
                grade=fi.grade_observed or (fi.produce_listing.grade if fi.produce_listing else ''),
                unit=fi.unit,
                source_village=source_village,
                source_farmer=fi.farmer,
                source_dealer=source_dealer,
                farmer_agreed_price=fi.farmer_agreed_price,
                received_quantity=fi.fpo_accepted_quantity,
                available_quantity=fi.fpo_accepted_quantity,
                receipt_date=fc_locked.collection_date,
            )
            FPOStockMovement.objects.create(
                lot=lot, movement_type='receipt',
                quantity=fi.fpo_accepted_quantity, unit=fi.unit,
                quantity_before=Decimal('0'),
                quantity_after=fi.fpo_accepted_quantity,
                actor=request.user,
                reason=f'Finalized from handover {fc_locked.id}',
                reference_id=str(fc_locked.id),
            )
            fi.stock_generated = True
            fi.save(update_fields=['stock_generated', 'updated_at'])
            lots_created.append(lot.id)

            _send_fpo_notification(
                fpo.contact_person, 'fpo_stock_updated',
                'Warehouse Stock Updated',
                f'{fi.fpo_accepted_quantity} {fi.unit} of {fi.produce_listing.crop_variety.name} added to warehouse',
                {'lot_id': lot.id}
            )

        fc_locked.receipt_finalized = True
        fc_locked.finalized_by = request.user
        fc_locked.finalized_at = timezone.now()
        fc_locked.status = 'finalized'
        fc_locked.save(update_fields=['receipt_finalized', 'finalized_by', 'finalized_at', 'status', 'updated_at'])

    return Response({
        'status': 'finalized',
        'id': fc.id,
        'lots_created': len(lots_created),
        'lots_skipped': len(lots_skipped),
    })


# ─── 07.09 Warehouse Management ──────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def fpo_warehouses(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    if request.method == 'GET':
        qs = FPOWarehouse.objects.filter(fpo=fpo).select_related('village')
        return Response([{
            'id': w.id, 'name': w.name, 'code': w.code,
            'location': w.location,
            'village': w.village.name if w.village else '',
            'capacity_tonnes': _d(w.capacity_tonnes),
            'is_active': w.is_active,
            'notes': w.notes,
            'created_at': w.created_at,
        } for w in qs])

    name = request.data.get('name', '').strip()
    if not name:
        return Response({'error': 'name is required'}, status=400)
    code = request.data.get('code', '').strip()
    if code and FPOWarehouse.objects.filter(fpo=fpo, code=code).exists():
        return Response({'error': 'Warehouse code already exists'}, status=400)
    w = FPOWarehouse.objects.create(
        fpo=fpo, name=name, code=code,
        location=request.data.get('location', ''),
        village_id=request.data.get('village_id') or None,
        capacity_tonnes=request.data.get('capacity_tonnes') or None,
        notes=request.data.get('notes', ''),
    )
    return Response({'id': w.id, 'name': w.name, 'code': w.code}, status=201)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def fpo_warehouse_detail(request, warehouse_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        w = FPOWarehouse.objects.get(pk=warehouse_id, fpo=fpo)
    except FPOWarehouse.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if request.method == 'GET':
        lots = FPOInventoryLot.objects.filter(warehouse=w)
        return Response({
            'id': w.id, 'name': w.name, 'code': w.code,
            'location': w.location, 'is_active': w.is_active,
            'capacity_tonnes': _d(w.capacity_tonnes),
            'available_stock': _d(lots.aggregate(s=Sum('available_quantity'))['s']),
            'reserved_stock': _d(lots.aggregate(s=Sum('reserved_quantity'))['s']),
            'lot_count': lots.count(),
        })

    allowed = ['name', 'location', 'capacity_tonnes', 'is_active', 'notes']
    for f in allowed:
        if f in request.data:
            setattr(w, f, request.data[f])
    w.save(update_fields=allowed + ['updated_at'])
    return Response({'status': 'updated'})


# ─── 07.10 Inventory ──────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_inventory(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    qs = FPOInventoryLot.objects.filter(fpo=fpo).select_related(
        'crop_variety', 'warehouse', 'source_village', 'source_farmer'
    )

    crop_id = request.GET.get('crop_variety_id')
    grade = request.GET.get('grade')
    warehouse_id = request.GET.get('warehouse_id')
    status_filter = request.GET.get('status', 'available')

    if crop_id:
        qs = qs.filter(crop_variety_id=crop_id)
    if grade:
        qs = qs.filter(grade=grade)
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    if status_filter:
        qs = qs.filter(status=status_filter)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    return Response({
        'count': total, 'page': page, 'page_size': page_size,
        'results': [{
            'id': lot.id,
            'crop': lot.crop_variety.name,
            'grade': lot.grade,
            'unit': lot.unit,
            'warehouse': lot.warehouse.name if lot.warehouse else '',
            'source_village': lot.source_village.name if lot.source_village else '',
            'source_farmer': lot.source_farmer.get_full_name() or lot.source_farmer.phone,
            'farmer_agreed_price': _d(lot.farmer_agreed_price),
            'received_quantity': _d(lot.received_quantity),
            'available_quantity': _d(lot.available_quantity),
            'reserved_quantity': _d(lot.reserved_quantity),
            'dispatched_quantity': _d(lot.dispatched_quantity),
            'damaged_quantity': _d(lot.damaged_quantity),
            'status': lot.status,
            'receipt_date': lot.receipt_date,
            'created_at': lot.created_at,
        } for lot in qs],
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_inventory_detail(request, lot_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        lot = FPOInventoryLot.objects.select_related(
            'crop_variety', 'warehouse', 'source_village', 'source_farmer',
            'source_dealer', 'fpo_collection_item__fpo_collection',
            'fpo_collection_item__village_collection_item__collection_order'
        ).get(pk=lot_id, fpo=fpo)
    except FPOInventoryLot.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    movements = lot.movements.select_related('actor').order_by('-created_at')[:20]

    return Response({
        'id': lot.id,
        'crop': lot.crop_variety.name,
        'grade': lot.grade,
        'unit': lot.unit,
        'warehouse': lot.warehouse.name if lot.warehouse else '',
        'source_village': lot.source_village.name if lot.source_village else '',
        'source_farmer': lot.source_farmer.get_full_name() or lot.source_farmer.phone,
        'source_dealer': lot.source_dealer.get_full_name() if lot.source_dealer else '',
        'farmer_agreed_price': _d(lot.farmer_agreed_price),
        'received_quantity': _d(lot.received_quantity),
        'available_quantity': _d(lot.available_quantity),
        'reserved_quantity': _d(lot.reserved_quantity),
        'dispatched_quantity': _d(lot.dispatched_quantity),
        'damaged_quantity': _d(lot.damaged_quantity),
        'status': lot.status,
        'receipt_date': lot.receipt_date,
        'movements': [{
            'id': m.id,
            'movement_type': m.movement_type,
            'quantity': _d(m.quantity),
            'quantity_before': _d(m.quantity_before),
            'quantity_after': _d(m.quantity_after),
            'actor': m.actor.get_full_name() if m.actor else '',
            'reason': m.reason,
            'created_at': m.created_at,
        } for m in movements],
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_inventory_movements(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    qs = FPOStockMovement.objects.filter(lot__fpo=fpo).select_related(
        'lot__crop_variety', 'lot__warehouse', 'actor'
    )

    movement_type = request.GET.get('movement_type')
    if movement_type:
        qs = qs.filter(movement_type=movement_type)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    return Response({
        'count': total, 'page': page, 'page_size': page_size,
        'results': [{
            'id': m.id,
            'lot_id': m.lot_id,
            'crop': m.lot.crop_variety.name,
            'warehouse': m.lot.warehouse.name if m.lot.warehouse else '',
            'movement_type': m.movement_type,
            'quantity': _d(m.quantity),
            'unit': m.unit,
            'quantity_before': _d(m.quantity_before),
            'quantity_after': _d(m.quantity_after),
            'actor': m.actor.get_full_name() if m.actor else '',
            'reason': m.reason,
            'reference_id': m.reference_id,
            'created_at': m.created_at,
        } for m in qs],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_inventory_adjust(request, lot_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        lot = FPOInventoryLot.objects.select_for_update().get(pk=lot_id, fpo=fpo)
    except FPOInventoryLot.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    qty_raw = request.data.get('quantity')
    reason = request.data.get('reason', '').strip()
    movement_type = request.data.get('movement_type', 'adjustment')

    if not reason:
        return Response({'error': 'reason is required for adjustments'}, status=400)
    if qty_raw is None:
        return Response({'error': 'quantity is required'}, status=400)
    if movement_type not in ('adjustment', 'damage', 'loss'):
        return Response({'error': 'movement_type must be adjustment, damage, or loss'}, status=400)

    try:
        qty = Decimal(str(qty_raw))
    except InvalidOperation:
        return Response({'error': 'quantity must be a number'}, status=400)

    if movement_type in ('damage', 'loss') and qty < 0:
        return Response({'error': 'damage/loss quantity must be positive'}, status=400)

    with transaction.atomic():
        lot = FPOInventoryLot.objects.select_for_update().get(pk=lot_id)
        if movement_type in ('damage', 'loss'):
            if qty > lot.available_quantity:
                return Response({'error': 'Cannot record more damage/loss than available'}, status=400)
        _stock_move(lot, movement_type, qty, request.user, reason=reason)

    _send_fpo_notification(
        fpo.contact_person, 'fpo_inventory_adjusted',
        'Inventory Adjusted',
        f'Lot {lot_id} adjusted: {qty} {lot.unit} ({movement_type})',
        {'lot_id': lot_id}
    )
    return Response({'status': 'adjusted', 'available_quantity': _d(lot.available_quantity)})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_inventory_transfer(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    lot_id = request.data.get('lot_id')
    to_warehouse_id = request.data.get('to_warehouse_id')
    qty_raw = request.data.get('quantity')
    reason = request.data.get('reason', '').strip()

    if not lot_id or not to_warehouse_id or qty_raw is None:
        return Response({'error': 'lot_id, to_warehouse_id, and quantity are required'}, status=400)

    try:
        qty = Decimal(str(qty_raw))
    except InvalidOperation:
        return Response({'error': 'quantity must be a number'}, status=400)

    if qty <= 0:
        return Response({'error': 'quantity must be positive'}, status=400)

    try:
        source_lot = FPOInventoryLot.objects.get(pk=lot_id, fpo=fpo)
    except FPOInventoryLot.DoesNotExist:
        return Response({'error': 'Source lot not found'}, status=404)

    try:
        to_warehouse = FPOWarehouse.objects.get(pk=to_warehouse_id, fpo=fpo, is_active=True)
    except FPOWarehouse.DoesNotExist:
        return Response({'error': 'Destination warehouse not found'}, status=404)

    if qty > source_lot.available_quantity:
        return Response({'error': 'Transfer quantity exceeds available stock'}, status=400)

    with transaction.atomic():
        source_lot = FPOInventoryLot.objects.select_for_update().get(pk=lot_id)
        _stock_move(source_lot, 'transfer_out', qty, request.user,
                    reason=reason or f'Transfer to {to_warehouse.name}',
                    reference_id=to_warehouse_id)

        dest_lot = FPOInventoryLot.objects.create(
            fpo=fpo, warehouse=to_warehouse,
            fpo_collection_item=None,  # transfer lot — not a direct receipt
            crop_variety=source_lot.crop_variety,
            grade=source_lot.grade, unit=source_lot.unit,
            source_village=source_lot.source_village,
            source_farmer=source_lot.source_farmer,
            source_dealer=source_lot.source_dealer,
            farmer_agreed_price=source_lot.farmer_agreed_price,
            received_quantity=qty, available_quantity=qty,
            receipt_date=source_lot.receipt_date,
            notes=f'Transferred from lot {source_lot.id}',
        )
        FPOStockMovement.objects.create(
            lot=dest_lot, movement_type='transfer_in',
            quantity=qty, unit=dest_lot.unit,
            quantity_before=Decimal('0'), quantity_after=qty,
            actor=request.user,
            reason=reason or f'Transfer from lot {source_lot.id}',
            reference_id=str(source_lot.id),
        )

    _send_fpo_notification(
        fpo.contact_person, 'fpo_stock_transfer',
        'Stock Transferred',
        f'{qty} {source_lot.unit} transferred to {to_warehouse.name}',
        {'source_lot_id': source_lot.id, 'dest_lot_id': dest_lot.id}
    )
    return Response({'status': 'transferred', 'dest_lot_id': dest_lot.id}, status=201)


# ─── 07.11 Consolidation ──────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_inventory_consolidated(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    lots = FPOInventoryLot.objects.filter(fpo=fpo).select_related(
        'crop_variety', 'source_village', 'source_farmer',
        'fpo_collection_item__fpo_collection'
    )

    # Group by crop+variety+grade+unit — never merge different units/grades
    groups = {}
    for lot in lots:
        key = f"{lot.crop_variety_id}_{lot.grade}_{lot.unit}"
        if key not in groups:
            groups[key] = {
                'crop': lot.crop_variety.name,
                'crop_variety_id': lot.crop_variety_id,
                'grade': lot.grade,
                'unit': lot.unit,
                'total_received': Decimal('0'),
                'total_available': Decimal('0'),
                'total_reserved': Decimal('0'),
                'total_damaged': Decimal('0'),
                'farmer_ids': set(),
                'village_ids': set(),
                'batch_ids': set(),
                'lot_ids': [],
            }
        g = groups[key]
        g['total_received'] += lot.received_quantity
        g['total_available'] += lot.available_quantity
        g['total_reserved'] += lot.reserved_quantity
        g['total_damaged'] += lot.damaged_quantity
        g['farmer_ids'].add(lot.source_farmer_id)
        if lot.source_village_id:
            g['village_ids'].add(lot.source_village_id)
        if lot.fpo_collection_item_id:
            g['batch_ids'].add(lot.fpo_collection_item.fpo_collection_id)
        g['lot_ids'].append(lot.id)

    result = []
    for g in groups.values():
        result.append({
            'crop': g['crop'],
            'crop_variety_id': g['crop_variety_id'],
            'grade': g['grade'],
            'unit': g['unit'],
            'total_received': _d(g['total_received']),
            'total_available': _d(g['total_available']),
            'total_reserved': _d(g['total_reserved']),
            'total_damaged': _d(g['total_damaged']),
            'farmer_count': len(g['farmer_ids']),
            'village_count': len(g['village_ids']),
            'batch_count': len(g['batch_ids']),
            'lot_ids': g['lot_ids'],
        })

    return Response(result)


# ─── 07.12 Stock Readiness ────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_stock_readiness(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    # Only available (not reserved, not dispatched) finalized lots
    lots = FPOInventoryLot.objects.filter(
        fpo=fpo, status='available', available_quantity__gt=0
    ).select_related('crop_variety', 'warehouse', 'source_village')

    groups = {}
    for lot in lots:
        key = f"{lot.crop_variety_id}_{lot.grade}_{lot.unit}"
        if key not in groups:
            groups[key] = {
                'crop': lot.crop_variety.name,
                'grade': lot.grade,
                'unit': lot.unit,
                'available_quantity': Decimal('0'),
                'warehouse': lot.warehouse.name if lot.warehouse else '',
                'villages': set(),
            }
        groups[key]['available_quantity'] += lot.available_quantity
        if lot.source_village:
            groups[key]['villages'].add(lot.source_village.name)

    return Response([{
        'crop': g['crop'],
        'grade': g['grade'],
        'unit': g['unit'],
        'available_quantity': _d(g['available_quantity']),
        'warehouse': g['warehouse'],
        'source_villages': list(g['villages']),
    } for g in groups.values()])


# ─── 07.13 Reports ────────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_report_receipts(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    qs = FPOCollection.objects.filter(fpo=fpo).select_related('crop_variety')
    status_filter = request.GET.get('status')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if status_filter:
        qs = qs.filter(status=status_filter)
    if date_from:
        qs = qs.filter(collection_date__gte=date_from)
    if date_to:
        qs = qs.filter(collection_date__lte=date_to)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    return Response({
        'count': total, 'page': page, 'page_size': page_size,
        'results': [{
            'id': fc.id,
            'crop': fc.crop_variety.name,
            'collection_date': fc.collection_date,
            'status': fc.status,
            'total_quantity': _d(fc.total_quantity),
            'unit': fc.unit,
            'receipt_finalized': fc.receipt_finalized,
            'received_at': fc.received_at,
            'finalized_at': fc.finalized_at,
            'farmer_count': fc.items.count(),
        } for fc in qs],
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_report_inspections(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    items = FPOCollectionItem.objects.filter(
        fpo_collection__fpo=fpo,
        status__in=['accepted', 'partially_accepted', 'rejected']
    ).select_related('farmer', 'produce_listing__crop_variety', 'fpo_collection')

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = items.count()
    items = items.order_by('-updated_at')[(page - 1) * page_size: page * page_size]

    return Response({
        'count': total, 'page': page, 'page_size': page_size,
        'results': [{
            'id': fi.id,
            'handover_id': fi.fpo_collection_id,
            'farmer': fi.farmer.get_full_name() or fi.farmer.phone,
            'crop': fi.produce_listing.crop_variety.name if fi.produce_listing else '',
            'received': _d(fi.fpo_received_quantity),
            'accepted': _d(fi.fpo_accepted_quantity),
            'rejected': _d(fi.fpo_rejected_quantity),
            'grade': fi.grade_observed,
            'rejection_reason': fi.rejection_reason,
            'status': fi.status,
            'updated_at': fi.updated_at,
        } for fi in items],
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_report_stock_movements(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    qs = FPOStockMovement.objects.filter(lot__fpo=fpo).select_related(
        'lot__crop_variety', 'actor'
    )
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    return Response({
        'count': total, 'page': page, 'page_size': page_size,
        'results': [{
            'id': m.id,
            'crop': m.lot.crop_variety.name,
            'movement_type': m.movement_type,
            'quantity': _d(m.quantity),
            'unit': m.unit,
            'quantity_before': _d(m.quantity_before),
            'quantity_after': _d(m.quantity_after),
            'actor': m.actor.get_full_name() if m.actor else '',
            'reason': m.reason,
            'created_at': m.created_at,
        } for m in qs],
    })


# ─── 07.14 Financial Overview (read-only, no FarmerPayable changes) ───────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_financial_overview(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    from payments.models import FarmerPayable
    # Only payables linked to collection items that went through this FPO
    fpo_item_ids = FPOCollectionItem.objects.filter(
        fpo_collection__fpo=fpo
    ).values_list('village_collection_item_id', flat=True)

    payables = FarmerPayable.objects.filter(collection_item_id__in=fpo_item_ids)
    total = payables.aggregate(s=Sum('total_payable'))['s'] or 0
    paid = payables.filter(status='paid').aggregate(s=Sum('total_payable'))['s'] or 0
    pending = payables.filter(status__in=['pending', 'approved']).aggregate(s=Sum('total_payable'))['s'] or 0

    return Response({
        'note': 'Read-only view of farmer payables linked to this FPO. FPO cannot modify these records.',
        'farmer_payables': {
            'total': _d(total),
            'paid': _d(paid),
            'pending': _d(pending),
            'count': payables.count(),
        },
        'inventory_summary': {
            'total_lots': FPOInventoryLot.objects.filter(fpo=fpo).count(),
            'available_stock': _d(
                FPOInventoryLot.objects.filter(fpo=fpo).aggregate(s=Sum('available_quantity'))['s']
            ),
        },
    })
