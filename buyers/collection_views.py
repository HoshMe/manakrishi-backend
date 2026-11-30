"""
Phase 06 — Village Produce Collection & Aggregated Orders Management
All endpoints under /api/v2/dealer/collections/ and /api/v2/farmer/collections/
"""
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Sum, Count, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from .models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionOrder, VillageCollectionItem,
    CollectionStatusHistory,
)
from .dealer_views import (
    _require_dealer, _dealer_village_ids, _dealer_farmer_ids,
    _village_authorized, _farmer_authorized,
)
from marketplace.models import ProduceListing
from payments.models import FarmerPayable
from accounts.models import User


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _log_status(entity_type, order=None, item=None, prev=None, new=None,
                changed_by=None, reason='', prev_qty=None, new_qty=None, price=None):
    CollectionStatusHistory.objects.create(
        entity_type=entity_type,
        order=order, item=item,
        previous_status=prev or '',
        new_status=new,
        changed_by=changed_by,
        reason=reason,
        previous_quantity=prev_qty,
        new_quantity=new_qty,
        agreed_price=price,
    )


def _send_notification(user, notif_type, title, body, data=None):
    import logging
    logger = logging.getLogger(__name__)
    try:
        from notifications.models import Notification
        Notification.objects.create(
            user=user, type=notif_type, title=title, body=body,
            data=data or {}
        )
    except Exception as e:
        logger.warning('Notification failed user=%s type=%s: %s', user.id, notif_type, e)


def _d(value):
    """Safe Decimal-to-float: guards against None and NaN."""
    try:
        v = float(value or 0)
        return 0.0 if v != v else v
    except (TypeError, ValueError):
        return 0.0


def _order_summary(order):
    items = order.items.all()
    return {
        'id': order.id,
        'collection_reference': order.collection_reference,
        'village': order.village.name,
        'village_id': order.village_id,
        'crop': order.crop_variety.name,
        'crop_variety_id': order.crop_variety_id,
        'collection_date': order.collection_date,
        'collection_time': str(order.collection_time) if order.collection_time else None,
        'collection_point': order.collection_point,
        'status': order.status,
        'total_quantity': _d(order.total_quantity),
        'unit': order.unit,
        'notes': order.notes,
        'farmer_count': items.count(),
        'planned_quantity': _d(items.aggregate(s=Sum('listed_quantity'))['s']),
        'collected_quantity': _d(items.aggregate(s=Sum('actual_collected_quantity'))['s']),
        'accepted_quantity': _d(items.aggregate(s=Sum('final_accepted_quantity'))['s']),
        'rejected_quantity': _d(items.aggregate(s=Sum('rejected_quantity'))['s']),
        'fpo_handover_submitted': order.fpo_handover_submitted,
        'created_at': order.created_at,
        'updated_at': order.updated_at,
    }


def _item_detail(item):
    return {
        'id': item.id,
        'farmer_id': item.farmer_id,
        'farmer_name': item.farmer.get_full_name() or item.farmer.phone,
        'farmer_phone': item.farmer.phone,
        'produce_listing_id': item.produce_listing_id,
        'crop': item.produce_listing.crop_variety.name if item.produce_listing else '',
        'listed_quantity': _d(item.listed_quantity),
        'reserved_quantity': _d(item.reserved_quantity),
        'actual_collected_quantity': _d(item.actual_collected_quantity),
        'final_accepted_quantity': _d(item.final_accepted_quantity),
        'rejected_quantity': _d(item.rejected_quantity),
        'unit': item.unit,
        'farmer_agreed_price': _d(item.farmer_agreed_price),
        'payment_entitlement': _d(item.payment_entitlement),
        'grade_observed': item.grade_observed,
        'rejection_reason': item.rejection_reason,
        'weighing_date': item.weighing_date,
        'status': item.status,
        'acknowledged_by_farmer': item.acknowledged_by_farmer,
        'acknowledged_at': item.acknowledged_at,
        'notes': item.notes,
        'created_at': item.created_at,
    }


# ─── 06.03 Dealer Collections Dashboard / List ───────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def dealer_collections(request):
    err = _require_dealer(request)
    if err:
        return err

    if request.method == 'GET':
        qs = VillageCollectionOrder.objects.filter(
            dealer=request.user
        ).select_related('village', 'crop_variety').prefetch_related('items')

        # Filters
        village_id = request.GET.get('village_id')
        crop_variety_id = request.GET.get('crop_variety_id')
        status_filter = request.GET.get('status')
        date_from = request.GET.get('date_from')
        date_to = request.GET.get('date_to')

        if village_id:
            try:
                village_id = int(village_id)
            except (ValueError, TypeError):
                return Response({'error': 'village_id must be a number'}, status=400)
            if not _village_authorized(request.user, village_id):
                return Response({'error': 'Village not authorized'}, status=403)
            qs = qs.filter(village_id=village_id)
        if crop_variety_id:
            qs = qs.filter(crop_variety_id=crop_variety_id)
        if status_filter:
            qs = qs.filter(status=status_filter)
        if date_from:
            qs = qs.filter(collection_date__gte=date_from)
        if date_to:
            qs = qs.filter(collection_date__lte=date_to)

        # Summary stats
        all_orders = VillageCollectionOrder.objects.filter(dealer=request.user)
        summary = {
            'total': all_orders.count(),
            'draft': all_orders.filter(status='draft').count(),
            'confirmed': all_orders.filter(status='confirmed').count(),
            'scheduled': all_orders.filter(status='scheduled').count(),
            'in_progress': all_orders.filter(status__in=['in_progress', 'partially_collected']).count(),
            'completed': all_orders.filter(status='completed').count(),
            'cancelled': all_orders.filter(status='cancelled').count(),
        }

        page = max(int(request.GET.get('page', 1)), 1)
        page_size = 20
        total = qs.count()
        qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

        return Response({
            'summary': summary,
            'count': total,
            'page': page,
            'page_size': page_size,
            'results': [_order_summary(o) for o in qs],
        })

    # POST — create draft collection batch
    return _create_collection(request)


def _create_collection(request):
    """Create a draft collection batch with farmer items."""
    village_id = request.data.get('village_id')
    crop_variety_id = request.data.get('crop_variety_id')
    collection_date = request.data.get('collection_date')
    collection_time = request.data.get('collection_time')
    collection_point = request.data.get('collection_point', '')
    notes = request.data.get('notes', '')
    items_data = request.data.get('items', [])

    if not village_id or not crop_variety_id:
        return Response({'error': 'village_id and crop_variety_id are required'}, status=400)
    if not items_data:
        return Response({'error': 'items list is required'}, status=400)

    try:
        village_id = int(village_id)
    except (ValueError, TypeError):
        return Response({'error': 'village_id must be a number'}, status=400)

    if not _village_authorized(request.user, village_id):
        return Response({'error': 'Village not in your authorized assignments'}, status=403)

    from marketplace.models import CropVariety
    try:
        crop_variety = CropVariety.objects.get(pk=crop_variety_id)
    except CropVariety.DoesNotExist:
        return Response({'error': 'crop_variety not found'}, status=400)

    farmer_ids = _dealer_farmer_ids(request.user)
    errors = []
    validated_items = []
    seen_listings = set()

    for idx, item in enumerate(items_data):
        listing_id = item.get('produce_listing_id')
        qty_raw = item.get('quantity')
        price_raw = item.get('agreed_price')

        if not listing_id or qty_raw is None or price_raw is None:
            errors.append(f'Item {idx}: produce_listing_id, quantity, and agreed_price are required')
            continue

        try:
            qty = Decimal(str(qty_raw))
            price = Decimal(str(price_raw))
        except InvalidOperation:
            errors.append(f'Item {idx}: quantity and agreed_price must be numbers')
            continue

        if qty <= 0:
            errors.append(f'Item {idx}: quantity must be greater than zero')
            continue
        if price <= 0:
            errors.append(f'Item {idx}: agreed_price must be greater than zero')
            continue

        if listing_id in seen_listings:
            errors.append(f'Item {idx}: duplicate listing {listing_id}')
            continue
        seen_listings.add(listing_id)

        try:
            listing = ProduceListing.objects.get(pk=listing_id)
        except ProduceListing.DoesNotExist:
            errors.append(f'Item {idx}: listing {listing_id} not found')
            continue

        if listing.farmer_id not in farmer_ids:
            errors.append(f'Item {idx}: farmer not in your network')
            continue
        if listing.status not in ('active', 'reserved'):
            errors.append(f'Item {idx}: listing is not active (status={listing.status})')
            continue
        if listing.crop_variety_id != crop_variety.id:
            errors.append(f'Item {idx}: listing crop variety does not match batch crop variety')
            continue

        available = listing.available_quantity - listing.reserved_quantity
        if qty > available:
            errors.append(
                f'Item {idx}: requested {qty} exceeds available {available} {listing.unit}'
            )
            continue

        validated_items.append({
            'listing': listing,
            'farmer': listing.farmer,
            'qty': qty,
            'price': price,
            'notes': item.get('notes', ''),
        })

    if errors:
        return Response({'errors': errors}, status=400)

    with transaction.atomic():
        order = VillageCollectionOrder.objects.create(
            dealer=request.user,
            village_id=village_id,
            crop_variety=crop_variety,
            collection_date=collection_date or None,
            collection_time=collection_time or None,
            collection_point=collection_point,
            notes=notes,
            status='draft',
            unit=validated_items[0]['listing'].unit if validated_items else 'kg',
        )
        _log_status('order', order=order, prev='', new='draft', changed_by=request.user)

        created_items = []
        for vi in validated_items:
            ci = VillageCollectionItem.objects.create(
                collection_order=order,
                farmer=vi['farmer'],
                produce_listing=vi['listing'],
                listed_quantity=vi['qty'],
                reserved_quantity=0,
                farmer_agreed_price=vi['price'],
                unit=vi['listing'].unit,
                status='listed',
                notes=vi['notes'],
            )
            _log_status('item', item=ci, prev='', new='listed',
                        changed_by=request.user, new_qty=vi['qty'], price=vi['price'])
            created_items.append(ci)

        total_qty = sum(vi['qty'] for vi in validated_items)
        order.total_quantity = total_qty
        order.save(update_fields=['total_quantity', 'updated_at'])

    return Response({
        'id': order.id,
        'collection_reference': order.collection_reference,
        'status': order.status,
        'village_id': order.village_id,
        'crop_variety_id': order.crop_variety_id,
        'items_count': len(created_items),
        'total_quantity': float(total_qty),
    }, status=201)


# ─── 06.04 Collection Detail / Update ────────────────────────────────────────

@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def dealer_collection_detail(request, collection_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.select_related(
            'village', 'crop_variety', 'dealer'
        ).get(pk=collection_id, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if request.method == 'GET':
        items = order.items.select_related(
            'farmer', 'produce_listing__crop_variety'
        ).prefetch_related('weighing_records', 'status_history')
        history = order.status_history.all()
        return Response({
            **_order_summary(order),
            'items': [_item_detail(i) for i in items],
            'status_history': [{
                'previous_status': h.previous_status,
                'new_status': h.new_status,
                'changed_by': h.changed_by.get_full_name() if h.changed_by else '',
                'reason': h.reason,
                'changed_at': h.changed_at,
            } for h in history],
        })

    # PATCH — only allowed on draft orders, only non-financial fields
    if order.status not in ('draft',):
        return Response({'error': 'Only draft orders can be edited via PATCH'}, status=400)

    allowed = ['collection_date', 'collection_time', 'collection_point', 'notes']
    for field in allowed:
        if field in request.data:
            setattr(order, field, request.data[field] or None)
    order.save(update_fields=allowed + ['updated_at'])
    return Response({'status': 'updated', 'id': order.id})


# ─── 06.04 Confirm Collection (reserves inventory) ───────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def dealer_collection_confirm(request, collection_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.select_related('village').get(
            pk=collection_id, dealer=request.user
        )
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if order.status != 'draft':
        return Response({'error': f'Cannot confirm order in status={order.status}'}, status=400)

    items = list(order.items.filter(status='listed').select_related('produce_listing', 'farmer'))
    if not items:
        return Response({'error': 'No items to confirm'}, status=400)

    with transaction.atomic():
        for item in items:
            listing = ProduceListing.objects.select_for_update().get(pk=item.produce_listing_id)
            available = listing.available_quantity - listing.reserved_quantity
            if item.listed_quantity > available:
                return Response({
                    'error': f'Insufficient stock for farmer {item.farmer.phone}: '
                             f'requested {item.listed_quantity}, available {available}'
                }, status=400)

            listing.reserved_quantity += item.listed_quantity
            if listing.status == 'active':
                listing.status = 'reserved'
            listing.save(update_fields=['reserved_quantity', 'status', 'updated_at'])

            prev_status = item.status
            item.reserved_quantity = item.listed_quantity
            item.status = 'confirmed'
            item.save(update_fields=['reserved_quantity', 'status', 'updated_at'])

            _log_status('item', item=item, prev=prev_status, new='confirmed',
                        changed_by=request.user, new_qty=item.listed_quantity,
                        price=item.farmer_agreed_price)

            _send_notification(
                item.farmer, 'collection_request',
                'Collection Request',
                f'Dealer has confirmed a collection of {item.listed_quantity} {item.unit} '
                f'of {listing.crop_variety.name}',
                {'collection_id': order.id, 'item_id': item.id}
            )

        prev_order_status = order.status
        order.status = 'confirmed'
        order.confirmed_by = request.user
        order.confirmed_at = timezone.now()
        order.save(update_fields=['status', 'confirmed_by', 'confirmed_at', 'updated_at'])
        _log_status('order', order=order, prev=prev_order_status, new='confirmed',
                    changed_by=request.user)

    return Response({'status': 'confirmed', 'id': order.id,
                     'collection_reference': order.collection_reference})


# ─── 06.06 Schedule Collection ────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def dealer_collection_schedule(request, collection_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.get(pk=collection_id, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if order.status not in ('confirmed', 'scheduled'):
        return Response({'error': f'Cannot schedule order in status={order.status}'}, status=400)

    collection_date = request.data.get('collection_date')
    collection_time = request.data.get('collection_time')
    collection_point = request.data.get('collection_point', '')
    notes = request.data.get('notes', '')

    if not collection_date:
        return Response({'error': 'collection_date is required'}, status=400)

    is_reschedule = order.status == 'scheduled'
    prev_status = order.status

    with transaction.atomic():
        order.collection_date = collection_date
        order.collection_time = collection_time or None
        order.collection_point = collection_point
        if notes:
            order.notes = notes
        order.status = 'scheduled'
        order.scheduled_at = timezone.now()
        order.save(update_fields=[
            'collection_date', 'collection_time', 'collection_point',
            'notes', 'status', 'scheduled_at', 'updated_at'
        ])
        _log_status('order', order=order, prev=prev_status, new='scheduled',
                    changed_by=request.user,
                    reason=request.data.get('reason', ''))

        notif_type = 'collection_rescheduled' if is_reschedule else 'collection_scheduled'
        notif_title = 'Collection Rescheduled' if is_reschedule else 'Collection Scheduled'
        for item in order.items.filter(status__in=['confirmed', 'collected']).select_related('farmer'):
            _send_notification(
                item.farmer, notif_type, notif_title,
                f'Collection scheduled for {collection_date}',
                {'collection_id': order.id}
            )

    return Response({'status': 'scheduled', 'id': order.id,
                     'collection_date': str(collection_date)})


# ─── 06.08 Cancel Collection ──────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def dealer_collection_cancel(request, collection_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.get(pk=collection_id, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if order.status in ('completed', 'cancelled'):
        return Response({'error': f'Cannot cancel order in status={order.status}'}, status=400)

    reason = request.data.get('reason', '')
    prev_status = order.status

    with transaction.atomic():
        # Release reservations for all confirmed/listed items — exactly once per item
        for item in order.items.select_related('produce_listing').select_for_update():
            if item.reservation_released:
                continue
            if item.status in ('confirmed', 'collected', 'partially_collected'):
                listing = ProduceListing.objects.select_for_update().get(
                    pk=item.produce_listing_id
                )
                release_qty = item.reserved_quantity
                listing.reserved_quantity = max(
                    Decimal('0'), listing.reserved_quantity - release_qty
                )
                if listing.reserved_quantity == 0 and listing.status == 'reserved':
                    listing.status = 'active'
                listing.save(update_fields=['reserved_quantity', 'status', 'updated_at'])

            prev_item_status = item.status
            item.status = 'cancelled'
            item.cancelled_by = request.user
            item.cancel_reason = reason
            item.reservation_released = True
            item.save(update_fields=[
                'status', 'cancelled_by', 'cancel_reason',
                'reservation_released', 'updated_at'
            ])
            _log_status('item', item=item, prev=prev_item_status, new='cancelled',
                        changed_by=request.user, reason=reason)

            _send_notification(
                item.farmer, 'collection_cancelled',
                'Collection Cancelled',
                f'Collection order {order.collection_reference} has been cancelled',
                {'collection_id': order.id}
            )

        order.status = 'cancelled'
        order.cancelled_by = request.user
        order.cancel_reason = reason
        order.cancelled_at = timezone.now()
        order.save(update_fields=[
            'status', 'cancelled_by', 'cancel_reason', 'cancelled_at', 'updated_at'
        ])
        _log_status('order', order=order, prev=prev_status, new='cancelled',
                    changed_by=request.user, reason=reason)

    return Response({'status': 'cancelled', 'id': order.id})


# ─── 06.07 Record Actual Collection / Weighing ───────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def dealer_collection_record_item(request, collection_id, item_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.get(pk=collection_id, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Collection not found'}, status=404)

    if order.status not in ('confirmed', 'scheduled', 'in_progress', 'partially_collected'):
        return Response({'error': f'Cannot record items in status={order.status}'}, status=400)

    try:
        item = VillageCollectionItem.objects.select_related(
            'produce_listing', 'farmer'
        ).get(pk=item_id, collection_order=order)
    except VillageCollectionItem.DoesNotExist:
        return Response({'error': 'Item not found'}, status=404)

    if item.status not in ('confirmed', 'collected', 'partially_collected'):
        return Response({'error': f'Cannot record item in status={item.status}'}, status=400)

    actual_raw = request.data.get('actual_collected_quantity')
    accepted_raw = request.data.get('accepted_quantity')
    rejected_raw = request.data.get('rejected_quantity')
    grade_observed = request.data.get('grade_observed', '')
    rejection_reason = request.data.get('rejection_reason', '')
    notes = request.data.get('notes', '')
    weighing_date = request.data.get('weighing_date')

    if actual_raw is None or accepted_raw is None or rejected_raw is None:
        return Response({
            'error': 'actual_collected_quantity, accepted_quantity, and rejected_quantity are required'
        }, status=400)

    try:
        actual = Decimal(str(actual_raw))
        accepted = Decimal(str(accepted_raw))
        rejected = Decimal(str(rejected_raw))
    except InvalidOperation:
        return Response({'error': 'Quantities must be numbers'}, status=400)

    if actual < 0 or accepted < 0 or rejected < 0:
        return Response({'error': 'Quantities cannot be negative'}, status=400)
    if accepted + rejected > actual:
        return Response({
            'error': f'accepted ({accepted}) + rejected ({rejected}) cannot exceed actual ({actual})'
        }, status=400)
    if accepted > actual:
        return Response({'error': 'accepted_quantity cannot exceed actual_collected_quantity'}, status=400)

    prev_status = item.status
    prev_actual = item.actual_collected_quantity

    with transaction.atomic():
        # Release unused reservation if actual < reserved
        if actual < item.reserved_quantity and not item.reservation_released:
            listing = ProduceListing.objects.select_for_update().get(pk=item.produce_listing_id)
            release_qty = item.reserved_quantity - actual
            listing.reserved_quantity = max(Decimal('0'), listing.reserved_quantity - release_qty)
            if listing.reserved_quantity == 0 and listing.status == 'reserved':
                listing.status = 'active'
            listing.save(update_fields=['reserved_quantity', 'status', 'updated_at'])
            item.reserved_quantity = actual
            if actual == 0:
                item.reservation_released = True

        item.actual_collected_quantity = actual
        item.final_accepted_quantity = accepted
        item.rejected_quantity = rejected
        item.grade_observed = grade_observed
        item.rejection_reason = rejection_reason
        item.notes = notes
        item.weighing_date = weighing_date or timezone.now()
        item.weighed_by_user = request.user

        if 'photo_evidence' in request.FILES:
            item.photo_evidence = request.FILES['photo_evidence']

        if actual == 0:
            item.status = 'not_collected'
        elif accepted > 0 and rejected == 0:
            item.status = 'accepted'
        elif accepted > 0 and rejected > 0:
            item.status = 'partially_collected'
        elif rejected > 0 and accepted == 0:
            item.status = 'rejected'
        else:
            item.status = 'collected'

        item.save()

        _log_status('item', item=item, prev=prev_status, new=item.status,
                    changed_by=request.user, reason=rejection_reason,
                    prev_qty=prev_actual, new_qty=actual,
                    price=item.farmer_agreed_price)

        # Update order status
        all_items = list(order.items.all())
        active_items = [i for i in all_items if i.status not in ('cancelled',)]
        recorded = [i for i in active_items if i.status not in ('confirmed', 'listed')]
        if len(recorded) == len(active_items) and active_items:
            order.status = 'collected'
        elif recorded:
            order.status = 'in_progress'
        order.save(update_fields=['status', 'updated_at'])

        # Notify farmer
        if accepted > 0:
            _send_notification(
                item.farmer, 'collection_completed',
                'Produce Collected',
                f'{accepted} {item.unit} of your produce has been accepted',
                {'collection_id': order.id, 'item_id': item.id}
            )
        if rejected > 0:
            _send_notification(
                item.farmer, 'collection_rejected',
                'Produce Rejected',
                f'{rejected} {item.unit} was rejected: {rejection_reason}',
                {'collection_id': order.id, 'item_id': item.id}
            )

    return Response(_item_detail(item))


# ─── 06.09 Finalize Collection (generate FarmerPayable, idempotent) ───────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def dealer_collection_finalize(request, collection_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.get(pk=collection_id, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if order.status in ('completed', 'cancelled'):
        return Response({'error': f'Order already in status={order.status}'}, status=400)

    if order.status not in ('collected', 'in_progress', 'partially_collected'):
        return Response({'error': f'Order must be collected before finalizing (status={order.status})'}, status=400)

    payables_created = []
    payables_skipped = []

    with transaction.atomic():
        # Lock order row
        order = VillageCollectionOrder.objects.select_for_update().get(pk=collection_id)
        if order.status == 'completed':
            return Response({'status': 'already_completed', 'id': order.id})

        items = list(order.items.select_for_update().filter(
            status__in=['accepted', 'partially_collected', 'collected']
        ).select_related('farmer'))

        for item in items:
            accepted_qty = item.final_accepted_quantity
            if accepted_qty <= 0:
                continue

            # Idempotent: one payable per collection_item
            payable, created = FarmerPayable.objects.get_or_create(
                collection_item=item,
                defaults={
                    'farmer': item.farmer,
                    'quantity': accepted_qty,
                    'agreed_price_per_unit': item.farmer_agreed_price,
                    'total_payable': accepted_qty * item.farmer_agreed_price,
                    'reference_id': order.collection_reference,
                    'notes': f'Collection {order.collection_reference}',
                    'status': 'pending',
                }
            )
            if created:
                payables_created.append(item.id)
                # Update item status
                prev = item.status
                item.status = 'paid' if payable.status == 'paid' else item.status
                item.save(update_fields=['status', 'updated_at'])
                _log_status('item', item=item, prev=prev, new=item.status,
                            changed_by=request.user,
                            new_qty=accepted_qty, price=item.farmer_agreed_price)
                _send_notification(
                    item.farmer, 'payable_generated',
                    'Payment Entitlement Created',
                    f'₹{payable.total_payable} payable for {accepted_qty} {item.unit}',
                    {'collection_id': order.id, 'payable_id': payable.id}
                )
            else:
                payables_skipped.append(item.id)

        # Release remaining reservations for non-accepted items
        for item in order.items.select_for_update().filter(
            status__in=['not_collected', 'rejected', 'cancelled']
        ):
            if not item.reservation_released and item.reserved_quantity > 0:
                listing = ProduceListing.objects.select_for_update().get(pk=item.produce_listing_id)
                listing.reserved_quantity = max(
                    Decimal('0'), listing.reserved_quantity - item.reserved_quantity
                )
                if listing.reserved_quantity == 0 and listing.status == 'reserved':
                    listing.status = 'active'
                listing.save(update_fields=['reserved_quantity', 'status', 'updated_at'])
                item.reservation_released = True
                item.save(update_fields=['reservation_released', 'updated_at'])

        prev_order_status = order.status
        order.status = 'completed'
        order.save(update_fields=['status', 'updated_at'])
        _log_status('order', order=order, prev=prev_order_status, new='completed',
                    changed_by=request.user)

    return Response({
        'status': 'completed',
        'id': order.id,
        'collection_reference': order.collection_reference,
        'payables_created': len(payables_created),
        'payables_skipped': len(payables_skipped),
    })


# ─── 06.10 Collection Aggregation ────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_collection_aggregation(request, collection_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.select_related(
            'village', 'crop_variety'
        ).get(pk=collection_id, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    items = order.items.select_related(
        'farmer', 'produce_listing__crop_variety'
    ).all()

    # Aggregate by grade — never merge different units
    by_grade = {}
    for item in items:
        grade = item.grade_observed or item.produce_listing.grade if item.produce_listing else 'ungraded'
        unit = item.unit
        key = f'{grade}_{unit}'
        if key not in by_grade:
            by_grade[key] = {
                'grade': grade,
                'unit': unit,
                'planned_quantity': Decimal('0'),
                'collected_quantity': Decimal('0'),
                'accepted_quantity': Decimal('0'),
                'rejected_quantity': Decimal('0'),
                'pending_quantity': Decimal('0'),
                'farmer_count': 0,
                'farmers': [],
            }
        g = by_grade[key]
        g['planned_quantity'] += item.listed_quantity
        g['collected_quantity'] += item.actual_collected_quantity
        g['accepted_quantity'] += item.final_accepted_quantity
        g['rejected_quantity'] += item.rejected_quantity
        if item.status in ('confirmed', 'listed'):
            g['pending_quantity'] += item.listed_quantity
        g['farmer_count'] += 1
        g['farmers'].append({
            'farmer_id': item.farmer_id,
            'farmer_name': item.farmer.get_full_name() or item.farmer.phone,
            'listed_quantity': float(item.listed_quantity),
            'accepted_quantity': float(item.final_accepted_quantity),
            'rejected_quantity': float(item.rejected_quantity),
            'status': item.status,
        })

    aggregation = []
    for g in by_grade.values():
        aggregation.append({
            'grade': g['grade'],
            'unit': g['unit'],
            'planned_quantity': float(g['planned_quantity']),
            'collected_quantity': float(g['collected_quantity']),
            'accepted_quantity': float(g['accepted_quantity']),
            'rejected_quantity': float(g['rejected_quantity']),
            'pending_quantity': float(g['pending_quantity']),
            'farmer_count': g['farmer_count'],
            'farmers': g['farmers'],
        })

    return Response({
        'collection_reference': order.collection_reference,
        'village': order.village.name,
        'crop': order.crop_variety.name,
        'status': order.status,
        'aggregation': aggregation,
        'totals': {
            'planned': float(items.aggregate(s=Sum('listed_quantity'))['s'] or 0),
            'collected': float(items.aggregate(s=Sum('actual_collected_quantity'))['s'] or 0),
            'accepted': float(items.aggregate(s=Sum('final_accepted_quantity'))['s'] or 0),
            'rejected': float(items.aggregate(s=Sum('rejected_quantity'))['s'] or 0),
            'farmer_count': items.count(),
        },
    })


# ─── 06.12 Collection History ─────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_collection_history(request):
    err = _require_dealer(request)
    if err:
        return err

    qs = VillageCollectionOrder.objects.filter(
        dealer=request.user, status__in=['completed', 'cancelled']
    ).select_related('village', 'crop_variety').prefetch_related('items')

    village_id = request.GET.get('village_id')
    if village_id:
        try:
            village_id = int(village_id)
        except (ValueError, TypeError):
            return Response({'error': 'village_id must be a number'}, status=400)
        qs = qs.filter(village_id=village_id)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = qs.count()
    qs = qs.order_by('-created_at')[(page - 1) * page_size: page * page_size]

    results = []
    for o in qs:
        items = o.items.all()
        results.append({
            **_order_summary(o),
            'fpo_handover_status': 'submitted' if o.fpo_handover_submitted else 'pending',
        })

    return Response({'count': total, 'page': page, 'page_size': page_size, 'results': results})


# ─── 06.11 FPO Handover Preparation ──────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def dealer_collection_handover(request, collection_id):
    err = _require_dealer(request)
    if err:
        return err

    try:
        order = VillageCollectionOrder.objects.select_related(
            'village', 'crop_variety'
        ).get(pk=collection_id, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if order.status != 'completed':
        return Response({'error': 'Only completed collections can be handed over'}, status=400)

    if order.fpo_handover_submitted:
        return Response({'error': 'Handover already submitted for this collection'}, status=400)

    fpo_id = request.data.get('fpo_id')
    notes = request.data.get('notes', '')

    if not fpo_id:
        return Response({'error': 'fpo_id is required'}, status=400)

    from fpo.models import FPOProfile, FPOCollection, FPOCollectionItem
    try:
        fpo = FPOProfile.objects.get(pk=fpo_id, status='active')
    except FPOProfile.DoesNotExist:
        return Response({'error': 'FPO not found or not active'}, status=400)

    accepted_items = list(order.items.filter(
        final_accepted_quantity__gt=0,
        status__in=['accepted', 'partially_collected', 'paid']
    ).select_related('farmer', 'produce_listing'))

    if not accepted_items:
        return Response({'error': 'No accepted items to hand over'}, status=400)

    # Prevent double handover: check if any item already has an FPO record
    from fpo.models import FPOCollectionItem as FCI
    already_handed = FCI.objects.filter(
        village_collection_item__in=accepted_items
    ).exists()
    if already_handed:
        return Response({'error': 'Some items already handed over to FPO'}, status=400)

    with transaction.atomic():
        fpo_collection = FPOCollection.objects.create(
            fpo=fpo,
            crop_variety=order.crop_variety,
            collection_date=order.collection_date or timezone.now().date(),
            status='open',
            unit=order.unit,
            notes=notes or f'Handover from {order.collection_reference}',
        )

        for item in accepted_items:
            FPOCollectionItem.objects.create(
                fpo_collection=fpo_collection,
                village_collection_item=item,  # FK preserved
                farmer=item.farmer,
                produce_listing=item.produce_listing,
                listed_quantity=item.listed_quantity,
                collected_quantity=item.final_accepted_quantity,
                farmer_agreed_price=item.farmer_agreed_price,
                status='pending',
                notes=notes,
            )

        total_accepted = sum(i.final_accepted_quantity for i in accepted_items)
        fpo_collection.total_quantity = total_accepted
        fpo_collection.save(update_fields=['total_quantity'])

        order.fpo_handover_submitted = True
        order.fpo_handover_at = timezone.now()
        order.save(update_fields=['fpo_handover_submitted', 'fpo_handover_at', 'updated_at'])

        _log_status('order', order=order, prev='completed', new='completed',
                    changed_by=request.user,
                    reason=f'FPO handover submitted to {fpo.name}')

        _send_notification(
            fpo.contact_person, 'fpo_handover_submitted',
            'New Handover Request',
            f'Dealer submitted {total_accepted} {order.unit} of {order.crop_variety.name}',
            {'fpo_collection_id': fpo_collection.id, 'collection_id': order.id}
        )

    return Response({
        'status': 'handover_submitted',
        'fpo_collection_id': fpo_collection.id,
        'fpo_name': fpo.name,
        'items_count': len(accepted_items),
        'total_quantity': float(total_accepted),
    }, status=201)


# ─── 06.05 Farmer Collection Visibility ──────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def farmer_collections(request):
    """Farmer sees only their own collection items."""
    items = VillageCollectionItem.objects.filter(
        farmer=request.user
    ).select_related(
        'collection_order__village', 'collection_order__dealer',
        'produce_listing__crop_variety'
    ).order_by('-created_at')

    status_filter = request.GET.get('status')
    if status_filter:
        items = items.filter(status=status_filter)

    page = max(int(request.GET.get('page', 1)), 1)
    page_size = 20
    total = items.count()
    items = items[(page - 1) * page_size: page * page_size]

    data = []
    for item in items:
        order = item.collection_order
        dealer = order.dealer if order else None
        payable = FarmerPayable.objects.filter(collection_item=item).first()
        data.append({
            'id': item.id,
            'collection_reference': order.collection_reference if order else '',
            'dealer_name': dealer.get_full_name() or dealer.phone if dealer else '',
            'village': order.village.name if order and order.village else '',
            'crop': item.produce_listing.crop_variety.name if item.produce_listing else '',
            'collection_date': order.collection_date if order else None,
            'listed_quantity': float(item.listed_quantity),
            'actual_collected_quantity': float(item.actual_collected_quantity),
            'final_accepted_quantity': float(item.final_accepted_quantity),
            'rejected_quantity': float(item.rejected_quantity),
            'unit': item.unit,
            'farmer_agreed_price': float(item.farmer_agreed_price),
            'payment_entitlement': float(item.payment_entitlement),
            'payable_status': payable.status if payable else None,
            'status': item.status,
            'acknowledged_by_farmer': item.acknowledged_by_farmer,
            'created_at': item.created_at,
        })

    return Response({'count': total, 'page': page, 'page_size': page_size, 'results': data})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def farmer_collection_detail(request, item_id):
    """Farmer sees only their own item — strict ownership check."""
    try:
        item = VillageCollectionItem.objects.select_related(
            'collection_order__village', 'collection_order__dealer',
            'produce_listing__crop_variety'
        ).get(pk=item_id, farmer=request.user)
    except VillageCollectionItem.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    order = item.collection_order
    dealer = order.dealer if order else None
    payable = FarmerPayable.objects.filter(collection_item=item).first()

    fpo_status = None
    from fpo.models import FPOCollectionItem as FCI
    fpo_item = FCI.objects.filter(village_collection_item=item).select_related(
        'fpo_collection__fpo'
    ).first()
    if fpo_item:
        fpo_status = {
            'fpo_name': fpo_item.fpo_collection.fpo.name,
            'status': fpo_item.status,
        }

    return Response({
        'id': item.id,
        'collection_reference': order.collection_reference if order else '',
        'dealer_name': dealer.get_full_name() or dealer.phone if dealer else '',
        'dealer_phone': dealer.phone if dealer else '',
        'village': order.village.name if order and order.village else '',
        'crop': item.produce_listing.crop_variety.name if item.produce_listing else '',
        'collection_date': order.collection_date if order else None,
        'collection_point': order.collection_point if order else '',
        'listed_quantity': float(item.listed_quantity),
        'actual_collected_quantity': float(item.actual_collected_quantity),
        'final_accepted_quantity': float(item.final_accepted_quantity),
        'rejected_quantity': float(item.rejected_quantity),
        'unit': item.unit,
        'farmer_agreed_price': float(item.farmer_agreed_price),
        'payment_entitlement': float(item.payment_entitlement),
        'payable_status': payable.status if payable else None,
        'payable_amount': float(payable.total_payable) if payable else None,
        'status': item.status,
        'rejection_reason': item.rejection_reason,
        'grade_observed': item.grade_observed,
        'acknowledged_by_farmer': item.acknowledged_by_farmer,
        'fpo_handover': fpo_status,
        'created_at': item.created_at,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def farmer_collection_acknowledge(request, item_id):
    """Farmer acknowledges collection — does not change price or quantity."""
    try:
        item = VillageCollectionItem.objects.get(pk=item_id, farmer=request.user)
    except VillageCollectionItem.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    if item.acknowledged_by_farmer:
        return Response({'status': 'already_acknowledged'})

    if item.status not in ('confirmed', 'collected', 'accepted', 'partially_collected'):
        return Response({'error': f'Cannot acknowledge item in status={item.status}'}, status=400)

    item.acknowledged_by_farmer = True
    item.acknowledged_at = timezone.now()
    item.save(update_fields=['acknowledged_by_farmer', 'acknowledged_at', 'updated_at'])

    _log_status('item', item=item, prev=item.status, new=item.status,
                changed_by=request.user, reason='Farmer acknowledged')

    return Response({'status': 'acknowledged', 'acknowledged_at': item.acknowledged_at})


# ─── FPO Pending Handovers ────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_pending_handovers(request):
    """FPO sees pending handover items addressed to their FPO."""
    from fpo.models import FPOProfile, FPOCollection, FPOCollectionItem
    try:
        fpo = FPOProfile.objects.get(contact_person=request.user, status='active')
    except FPOProfile.DoesNotExist:
        return Response({'error': 'Active FPO profile not found'}, status=403)

    collections = FPOCollection.objects.filter(
        fpo=fpo, status='open'
    ).select_related('crop_variety').prefetch_related('items__farmer', 'items__village_collection_item')

    data = []
    for fc in collections:
        items = fc.items.all()
        data.append({
            'id': fc.id,
            'crop': fc.crop_variety.name,
            'collection_date': fc.collection_date,
            'total_quantity': float(fc.total_quantity),
            'unit': fc.unit,
            'status': fc.status,
            'farmer_count': items.count(),
            'items': [{
                'id': fi.id,
                'farmer_id': fi.farmer_id,
                'farmer_name': fi.farmer.get_full_name() or fi.farmer.phone,
                'collected_quantity': float(fi.collected_quantity),
                'farmer_agreed_price': float(fi.farmer_agreed_price),
                'village_collection_item_id': fi.village_collection_item_id,
                'status': fi.status,
            } for fi in items],
            'created_at': fc.created_at,
        })

    return Response(data)
