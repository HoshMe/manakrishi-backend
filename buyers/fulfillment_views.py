"""
Phase 09 — Bulk Order Fulfillment, Dispatch & Delivery
FPO endpoints: /api/v2/fpo/orders/
Buyer endpoints: /api/v2/buyer/orders/ (extensions)
Admin endpoints: /api/v2/admin/orders/
"""
import logging
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Sum, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status as http_status

from buyers.models import (
    BulkPurchaseOrder, PurchaseOrderLotAllocation,
    DispatchRecord, OrderDispatchAllocation, DeliveryRecord,
)
from fpo.models import FPOProfile, FPOInventoryLot, FPOStockMovement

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


def _require_buyer(request):
    from buyers.models import BuyerProfile
    try:
        profile = BuyerProfile.objects.get(user=request.user)
        return profile, None
    except BuyerProfile.DoesNotExist:
        return None, Response(
            {'error': 'Buyer profile not found'},
            status=http_status.HTTP_404_NOT_FOUND
        )


def _order_quantities(order):
    """Compute all quantity metrics for a purchase order."""
    allocs = PurchaseOrderLotAllocation.objects.filter(order=order)
    total_reserved = allocs.aggregate(s=Sum('reserved_quantity'))['s'] or Decimal('0')
    total_dispatched_alloc = allocs.aggregate(s=Sum('dispatched_quantity'))['s'] or Decimal('0')

    dispatches = DispatchRecord.objects.filter(
        bulk_order=order, inventory_deducted=True
    )
    total_dispatched = dispatches.aggregate(s=Sum('dispatched_quantity'))['s'] or Decimal('0')

    deliveries = DeliveryRecord.objects.filter(
        dispatch__bulk_order=order, status='delivered'
    )
    total_delivered = deliveries.aggregate(s=Sum('received_quantity'))['s'] or Decimal('0')

    return {
        'confirmed_quantity': _d(order.total_quantity),
        'reserved_quantity': _d(total_reserved),
        'dispatched_quantity': _d(total_dispatched),
        'delivered_quantity': _d(total_delivered),
        'remaining_to_dispatch': _d(
            max(Decimal('0'), order.total_quantity - total_dispatched)
        ),
        'remaining_to_deliver': _d(
            max(Decimal('0'), total_dispatched - total_delivered)
        ),
    }


def _dispatch_data(d):
    deliveries = d.deliveries.all()
    total_delivered = sum(dv.received_quantity for dv in deliveries if dv.status == 'delivered')
    return {
        'id': d.id,
        'dispatch_reference': d.dispatch_reference,
        'dispatched_quantity': _d(d.dispatched_quantity),
        'unit': d.unit,
        'dispatch_date': d.dispatch_date,
        'status': d.status,
        'vehicle_number': d.vehicle_number,
        'driver_name': d.driver_name,
        'driver_phone': d.driver_phone,
        'dispatch_remarks': d.dispatch_remarks,
        'dispatched_at': d.dispatched_at,
        'delivered_quantity': _d(total_delivered),
        'deliveries': [{
            'id': dv.id,
            'received_quantity': _d(dv.received_quantity),
            'unit': dv.unit,
            'status': dv.status,
            'delivery_date': dv.delivery_date,
            'delivery_remarks': dv.delivery_remarks,
            'confirmed_by_buyer': dv.confirmed_by_buyer,
            'received_at': dv.received_at,
        } for dv in deliveries],
    }


# ─── FPO Order List ───────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_orders(request):
    fpo, err = _require_fpo(request)
    if err:
        return err

    qs = BulkPurchaseOrder.objects.filter(
        fpo=fpo
    ).select_related('crop_variety', 'buyer')

    status_f = request.GET.get('status')
    order_id_f = request.GET.get('order_id')
    crop_f = request.GET.get('crop_variety_id')

    if status_f:
        qs = qs.filter(status=status_f)
    if order_id_f:
        qs = qs.filter(order_id__icontains=order_id_f)
    if crop_f:
        qs = qs.filter(crop_variety_id=crop_f)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    results = []
    for o in qs:
        qtys = _order_quantities(o)
        results.append({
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
            'dispatched_quantity': qtys['dispatched_quantity'],
            'delivered_quantity': qtys['delivered_quantity'],
            'remaining_to_dispatch': qtys['remaining_to_dispatch'],
            'created_at': o.created_at,
        })

    return Response({'count': total, 'page': page, 'page_size': page_size, 'results': results})


# ─── FPO Order Detail ─────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_order_detail(request, order_id):
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        order = BulkPurchaseOrder.objects.select_related(
            'crop_variety', 'buyer', 'offer', 'confirmed_revision'
        ).get(pk=order_id, fpo=fpo)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    allocs = PurchaseOrderLotAllocation.objects.filter(
        order=order
    ).select_related('lot__crop_variety', 'lot__warehouse', 'lot__source_village',
                     'lot__source_farmer',
                     'lot__fpo_collection_item__village_collection_item__collection_order')

    alloc_data = []
    for a in allocs:
        lot = a.lot
        vci = None
        farmer_name = lot.source_farmer.get_full_name() or lot.source_farmer.phone
        village_name = lot.source_village.name if lot.source_village else ''
        collection_ref = ''
        if lot.fpo_collection_item and lot.fpo_collection_item.village_collection_item:
            vci = lot.fpo_collection_item.village_collection_item
            if vci.collection_order:
                collection_ref = vci.collection_order.collection_reference or ''
        alloc_data.append({
            'allocation_id': a.id,
            'lot_id': lot.id,
            'crop': lot.crop_variety.name,
            'grade': lot.grade,
            'unit': lot.unit,
            'warehouse': lot.warehouse.name if lot.warehouse else '',
            'source_village': village_name,
            'source_farmer': farmer_name,
            'collection_reference': collection_ref,
            'reserved_quantity': _d(a.reserved_quantity),
            'dispatched_quantity': _d(a.dispatched_quantity),
            'released_quantity': _d(a.released_quantity),
            'remaining': _d(a.reserved_quantity - a.dispatched_quantity - a.released_quantity),
        })

    dispatches = DispatchRecord.objects.filter(
        bulk_order=order
    ).prefetch_related('deliveries').order_by('-dispatched_at')

    qtys = _order_quantities(order)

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
        'created_at': order.created_at,
        'quantities': qtys,
        'lot_allocations': alloc_data,
        'dispatches': [_dispatch_data(d) for d in dispatches],
    })


# ─── FPO Dispatch ─────────────────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_record_dispatch(request, order_id):
    """
    FPO records a dispatch against a confirmed purchase order.
    Deducts from FPOInventoryLot.dispatched_quantity atomically.
    Idempotent: inventory_deducted guard prevents double-deduction.
    Supports multiple dispatches (partial fulfillment).
    """
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        order = BulkPurchaseOrder.objects.get(pk=order_id, fpo=fpo)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if order.status not in ('reserved', 'fulfilling', 'partially_dispatched', 'confirmed'):
        return Response(
            {'error': f'Cannot dispatch order in status={order.status}'},
            status=400
        )

    qty_raw = request.data.get('dispatched_quantity')
    if qty_raw is None:
        return Response({'error': 'dispatched_quantity is required'}, status=400)
    try:
        dispatch_qty = Decimal(str(qty_raw))
    except InvalidOperation:
        return Response({'error': 'dispatched_quantity must be a number'}, status=400)
    if dispatch_qty <= 0:
        return Response({'error': 'dispatched_quantity must be positive'}, status=400)

    # allocation_items: list of {allocation_id, quantity}
    allocation_items = request.data.get('allocation_items', [])

    with transaction.atomic():
        # Compute remaining to dispatch
        already_dispatched = DispatchRecord.objects.filter(
            bulk_order=order, inventory_deducted=True
        ).aggregate(s=Sum('dispatched_quantity'))['s'] or Decimal('0')
        remaining = order.total_quantity - already_dispatched

        if dispatch_qty > remaining:
            return Response({
                'error': f'Dispatch quantity {dispatch_qty} exceeds remaining {remaining}'
            }, status=400)

        # Validate allocation_items if provided, else auto-allocate from reserved lots
        allocs = list(PurchaseOrderLotAllocation.objects.select_for_update().filter(
            order=order
        ).select_related('lot'))

        if allocation_items:
            # Validate each provided allocation
            alloc_map = {a.id: a for a in allocs}
            validated = []
            errors = []
            total_from_allocs = Decimal('0')
            for idx, item in enumerate(allocation_items):
                alloc_id = item.get('allocation_id')
                item_qty_raw = item.get('quantity')
                if not alloc_id or item_qty_raw is None:
                    errors.append(f'Item {idx}: allocation_id and quantity required')
                    continue
                try:
                    item_qty = Decimal(str(item_qty_raw))
                except InvalidOperation:
                    errors.append(f'Item {idx}: quantity must be a number')
                    continue
                if alloc_id not in alloc_map:
                    errors.append(f'Item {idx}: allocation {alloc_id} not found')
                    continue
                alloc = alloc_map[alloc_id]
                avail = alloc.reserved_quantity - alloc.dispatched_quantity - alloc.released_quantity
                if item_qty > avail:
                    errors.append(
                        f'Item {idx}: quantity {item_qty} exceeds available {avail} on lot {alloc.lot_id}'
                    )
                    continue
                validated.append({'alloc': alloc, 'qty': item_qty})
                total_from_allocs += item_qty
            if errors:
                return Response({'errors': errors}, status=400)
            if total_from_allocs != dispatch_qty:
                return Response({
                    'error': f'Sum of allocation quantities {total_from_allocs} must equal dispatched_quantity {dispatch_qty}'
                }, status=400)
        else:
            # Auto-allocate greedily from available reserved lots
            validated = []
            remaining_to_alloc = dispatch_qty
            for alloc in allocs:
                if remaining_to_alloc <= 0:
                    break
                avail = alloc.reserved_quantity - alloc.dispatched_quantity - alloc.released_quantity
                if avail <= 0:
                    continue
                take = min(avail, remaining_to_alloc)
                validated.append({'alloc': alloc, 'qty': take})
                remaining_to_alloc -= take
            if remaining_to_alloc > 0:
                return Response({
                    'error': f'Insufficient reserved inventory. Short by {remaining_to_alloc}'
                }, status=400)

        # Create dispatch record
        dispatch = DispatchRecord.objects.create(
            bulk_order=order,
            dispatched_quantity=dispatch_qty,
            unit=order.unit,
            dispatch_date=request.data.get('dispatch_date') or timezone.now().date(),
            vehicle_number=request.data.get('vehicle_number', ''),
            driver_name=request.data.get('driver_name', ''),
            driver_phone=request.data.get('driver_phone', ''),
            dispatch_remarks=request.data.get('dispatch_remarks', ''),
            notes='',
            dispatched_by=request.user,
            status='dispatched',
            inventory_deducted=False,
        )

        # Deduct inventory and create dispatch allocations
        for v in validated:
            alloc = v['alloc']
            qty = v['qty']
            lot = alloc.lot

            qty_before = lot.available_quantity
            # Move from reserved → dispatched on the lot
            lot.reserved_quantity = max(Decimal('0'), lot.reserved_quantity - qty)
            lot.dispatched_quantity += qty
            if lot.reserved_quantity == 0 and lot.available_quantity == 0:
                lot.status = 'dispatched'
            lot.save(update_fields=['reserved_quantity', 'dispatched_quantity', 'status', 'updated_at'])

            FPOStockMovement.objects.create(
                lot=lot, movement_type='dispatch',
                quantity=qty, unit=lot.unit,
                quantity_before=qty_before,
                quantity_after=lot.available_quantity,
                actor=request.user,
                reason=f'Dispatched for order {order.order_id}',
                reference_id=dispatch.dispatch_reference,
            )

            alloc.dispatched_quantity += qty
            alloc.save(update_fields=['dispatched_quantity', 'updated_at'])

            OrderDispatchAllocation.objects.create(
                dispatch=dispatch,
                order_allocation=alloc,
                dispatched_quantity=qty,
            )

        dispatch.inventory_deducted = True
        dispatch.save(update_fields=['inventory_deducted', 'updated_at'])

        # Update order status
        new_dispatched = already_dispatched + dispatch_qty
        if new_dispatched >= order.total_quantity:
            order.status = 'dispatched'
        else:
            order.status = 'partially_dispatched'
        order.save(update_fields=['status', 'updated_at'])

    _notify(order.buyer.user, 'order_dispatched',
            'Order Dispatched',
            f'Order {order.order_id} has been dispatched ({dispatch_qty} {order.unit})',
            {'order_id': order.id, 'dispatch_id': dispatch.id})
    return Response({
        'dispatch_id': dispatch.id,
        'dispatch_reference': dispatch.dispatch_reference,
        'dispatched_quantity': _d(dispatch_qty),
        'order_status': order.status,
    }, status=201)


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def fpo_update_dispatch_status(request, dispatch_id):
    """FPO updates dispatch status (e.g. in_transit → delivered)."""
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        dispatch = DispatchRecord.objects.get(
            pk=dispatch_id, bulk_order__fpo=fpo
        )
    except DispatchRecord.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    new_status = request.data.get('status')
    valid = ['dispatched', 'in_transit', 'delivered', 'failed']
    if new_status not in valid:
        return Response({'error': f'status must be one of {valid}'}, status=400)

    dispatch.status = new_status
    if request.data.get('dispatch_remarks'):
        dispatch.dispatch_remarks = request.data['dispatch_remarks']
    dispatch.save(update_fields=['status', 'dispatch_remarks', 'updated_at'])

    _notify(dispatch.bulk_order.buyer.user, 'dispatch_status_updated',
            'Dispatch Status Updated',
            f'Dispatch {dispatch.dispatch_reference} is now {new_status}',
            {'dispatch_id': dispatch.id, 'order_id': dispatch.bulk_order_id})
    return Response({'status': new_status})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_record_delivery(request, dispatch_id):
    """FPO records delivery against a dispatch."""
    fpo, err = _require_fpo(request)
    if err:
        return err

    try:
        dispatch = DispatchRecord.objects.get(
            pk=dispatch_id, bulk_order__fpo=fpo
        )
    except DispatchRecord.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    qty_raw = request.data.get('received_quantity')
    if qty_raw is None:
        return Response({'error': 'received_quantity is required'}, status=400)
    try:
        recv_qty = Decimal(str(qty_raw))
    except InvalidOperation:
        return Response({'error': 'received_quantity must be a number'}, status=400)
    if recv_qty <= 0:
        return Response({'error': 'received_quantity must be positive'}, status=400)

    # Cannot deliver more than dispatched
    already_delivered = DeliveryRecord.objects.filter(
        dispatch=dispatch, status='delivered'
    ).aggregate(s=Sum('received_quantity'))['s'] or Decimal('0')
    if recv_qty + already_delivered > dispatch.dispatched_quantity:
        return Response({
            'error': f'Delivery quantity exceeds dispatched ({dispatch.dispatched_quantity})'
        }, status=400)

    delivery = DeliveryRecord.objects.create(
        dispatch=dispatch,
        received_quantity=recv_qty,
        unit=dispatch.unit,
        status='delivered',
        delivery_date=request.data.get('delivery_date') or timezone.now().date(),
        delivery_remarks=request.data.get('delivery_remarks', ''),
        received_by=request.user,
    )

    # Update dispatch status
    total_delivered = already_delivered + recv_qty
    if total_delivered >= dispatch.dispatched_quantity:
        dispatch.status = 'delivered'
        dispatch.save(update_fields=['status', 'updated_at'])

    # Update order status
    order = dispatch.bulk_order
    all_dispatches = DispatchRecord.objects.filter(
        bulk_order=order, inventory_deducted=True
    )
    total_dispatched = all_dispatches.aggregate(s=Sum('dispatched_quantity'))['s'] or Decimal('0')
    total_order_delivered = DeliveryRecord.objects.filter(
        dispatch__bulk_order=order, status='delivered'
    ).aggregate(s=Sum('received_quantity'))['s'] or Decimal('0')

    if total_order_delivered >= total_dispatched and total_dispatched >= order.total_quantity:
        order.status = 'delivered'
    elif total_order_delivered > 0:
        order.status = 'partially_delivered'
    order.save(update_fields=['status', 'updated_at'])

    _notify(order.buyer.user, 'delivery_status_updated',
            'Delivery Recorded',
            f'Delivery of {recv_qty} {order.unit} recorded for order {order.order_id}',
            {'order_id': order.id, 'delivery_id': delivery.id})
    return Response({'delivery_id': delivery.id, 'order_status': order.status}, status=201)


# ─── Buyer Delivery Confirmation ──────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def buyer_confirm_delivery(request, delivery_id):
    """Buyer confirms receipt of a delivery."""
    profile, err = _require_buyer(request)
    if err:
        return err

    try:
        delivery = DeliveryRecord.objects.select_related(
            'dispatch__bulk_order__buyer'
        ).get(pk=delivery_id, dispatch__bulk_order__buyer=profile)
    except DeliveryRecord.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if delivery.confirmed_by_buyer:
        return Response({'status': 'already_confirmed'})

    delivery.confirmed_by_buyer = True
    delivery.delivery_remarks = (
        delivery.delivery_remarks + ' | Buyer confirmed: ' +
        request.data.get('remarks', '')
    ).strip(' |')
    delivery.save(update_fields=['confirmed_by_buyer', 'delivery_remarks'])

    order = delivery.dispatch.bulk_order
    _notify(order.fpo.contact_person if order.fpo else request.user,
            'buyer_confirmed_receipt',
            'Buyer Confirmed Receipt',
            f'Buyer confirmed receipt for order {order.order_id}',
            {'order_id': order.id, 'delivery_id': delivery.id})
    return Response({'status': 'confirmed'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_order_fulfillment(request, order_id):
    """Buyer views fulfillment, dispatch and delivery status for their order."""
    profile, err = _require_buyer(request)
    if err:
        return err

    try:
        order = BulkPurchaseOrder.objects.select_related(
            'crop_variety', 'fpo'
        ).get(pk=order_id, buyer=profile)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    dispatches = DispatchRecord.objects.filter(
        bulk_order=order
    ).prefetch_related('deliveries').order_by('-dispatched_at')

    qtys = _order_quantities(order)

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
        'quantities': qtys,
        'dispatches': [_dispatch_data(d) for d in dispatches],
    })


# ─── Admin Order Overview ─────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_orders(request):
    if request.user.role not in ('admin', 'manager') and not request.user.is_superuser:
        return Response({'error': 'Not authorized'}, status=403)

    qs = BulkPurchaseOrder.objects.select_related('crop_variety', 'buyer', 'fpo')

    status_f = request.GET.get('status')
    fpo_f = request.GET.get('fpo_id')
    buyer_f = request.GET.get('buyer_id')
    if status_f:
        qs = qs.filter(status=status_f)
    if fpo_f:
        qs = qs.filter(fpo_id=fpo_f)
    if buyer_f:
        qs = qs.filter(buyer_id=buyer_f)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 30
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    results = []
    for o in qs:
        qtys = _order_quantities(o)
        results.append({
            'id': o.id,
            'order_id': o.order_id,
            'buyer': o.buyer.company_name or str(o.buyer.user),
            'fpo': o.fpo.name if o.fpo else '',
            'crop': o.crop_variety.name,
            'grade': o.grade,
            'total_quantity': _d(o.total_quantity),
            'unit': o.unit,
            'total_amount': _d(o.total_amount),
            'status': o.status,
            'dispatched_quantity': qtys['dispatched_quantity'],
            'delivered_quantity': qtys['delivered_quantity'],
            'created_at': o.created_at,
        })

    return Response({'count': total, 'page': page, 'page_size': page_size, 'results': results})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_order_detail(request, order_id):
    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=403)

    try:
        order = BulkPurchaseOrder.objects.select_related(
            'crop_variety', 'buyer', 'fpo', 'offer', 'confirmed_revision'
        ).get(pk=order_id)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    allocs = PurchaseOrderLotAllocation.objects.filter(
        order=order
    ).select_related(
        'lot__crop_variety', 'lot__warehouse', 'lot__source_village',
        'lot__source_farmer',
        'lot__fpo_collection_item__village_collection_item__collection_order'
    )

    alloc_data = []
    for a in allocs:
        lot = a.lot
        collection_ref = ''
        farmer_name = lot.source_farmer.get_full_name() or lot.source_farmer.phone
        if (lot.fpo_collection_item and
                lot.fpo_collection_item.village_collection_item and
                lot.fpo_collection_item.village_collection_item.collection_order):
            collection_ref = (
                lot.fpo_collection_item.village_collection_item
                .collection_order.collection_reference or ''
            )
        alloc_data.append({
            'allocation_id': a.id,
            'lot_id': lot.id,
            'grade': lot.grade,
            'unit': lot.unit,
            'warehouse': lot.warehouse.name if lot.warehouse else '',
            'source_village': lot.source_village.name if lot.source_village else '',
            'source_farmer': farmer_name,
            'collection_reference': collection_ref,
            'reserved_quantity': _d(a.reserved_quantity),
            'dispatched_quantity': _d(a.dispatched_quantity),
        })

    dispatches = DispatchRecord.objects.filter(
        bulk_order=order
    ).prefetch_related('deliveries', 'lot_allocations__order_allocation__lot').order_by('-dispatched_at')

    qtys = _order_quantities(order)

    return Response({
        'id': order.id,
        'order_id': order.order_id,
        'buyer': order.buyer.company_name or str(order.buyer.user),
        'fpo': order.fpo.name if order.fpo else '',
        'crop': order.crop_variety.name,
        'grade': order.grade,
        'total_quantity': _d(order.total_quantity),
        'unit': order.unit,
        'agreed_price_per_unit': _d(order.agreed_price_per_unit),
        'total_amount': _d(order.total_amount),
        'status': order.status,
        'quantities': qtys,
        'lot_allocations': alloc_data,
        'dispatches': [_dispatch_data(d) for d in dispatches],
        'created_at': order.created_at,
    })


# ─── Dedicated Dispatch Detail (avoids full order fetch) ─────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_dispatch_detail(request, dispatch_id):
    fpo, err = _require_fpo(request)
    if err:
        return err
    try:
        dispatch = DispatchRecord.objects.get(
            pk=dispatch_id, bulk_order__fpo=fpo
        )
    except DispatchRecord.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    return Response(_dispatch_data(dispatch))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def buyer_dispatch_detail(request, dispatch_id):
    profile, err = _require_buyer(request)
    if err:
        return err
    try:
        dispatch = DispatchRecord.objects.get(
            pk=dispatch_id, bulk_order__buyer=profile
        )
    except DispatchRecord.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    return Response(_dispatch_data(dispatch))
