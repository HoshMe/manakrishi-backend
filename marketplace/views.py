from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework import status
from django.db import transaction
from .models import (
    InputCategory, AgriculturalProduct, ProductImage, ProductOrder, ProductOrderItem, ProductReview,
    CropCategory, CropVariety, ProduceListing, ProduceImage, ProducePriceHistory, ProduceStockHistory,
)
from .serializers import (
    InputCategorySerializer, AgriculturalProductSerializer, ProductOrderSerializer,
    ProductReviewSerializer, CropCategorySerializer, CropVarietySerializer,
    ProduceListingSerializer, ProducePriceHistorySerializer,
)


# ─── Input Categories ─────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([AllowAny])
def input_categories(request):
    qs = InputCategory.objects.filter(is_active=True)
    return Response(InputCategorySerializer(qs, many=True).data)


# ─── Agricultural Products (Input Marketplace) ────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def products(request):
    if request.method == 'GET':
        qs = AgriculturalProduct.objects.filter(status='active').select_related('seller', 'category').prefetch_related('images')
        category = request.GET.get('category')
        district = request.GET.get('district')
        state = request.GET.get('state')
        if category:
            qs = qs.filter(category__slug=category)
        if district:
            qs = qs.filter(district__iexact=district)
        if state:
            qs = qs.filter(state__iexact=state)
        return Response(AgriculturalProductSerializer(qs, many=True).data)

    # POST — seller creates product (auth required)
    if not request.user.is_authenticated:
        return Response({'error': 'Authentication required'}, status=status.HTTP_401_UNAUTHORIZED)
    serializer = AgriculturalProductSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(seller=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def product_detail(request, pk):
    try:
        product = AgriculturalProduct.objects.get(pk=pk)
    except AgriculturalProduct.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        return Response(AgriculturalProductSerializer(product).data)

    if product.seller != request.user and request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'PATCH':
        serializer = AgriculturalProductSerializer(product, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    product.delete()
    return Response({'status': 'deleted'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_products(request):
    qs = AgriculturalProduct.objects.filter(seller=request.user).prefetch_related('images')
    return Response(AgriculturalProductSerializer(qs, many=True).data)


# ─── Product Orders ───────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def product_orders(request):
    if request.method == 'GET':
        qs = ProductOrder.objects.filter(buyer=request.user).prefetch_related('items__product')
        return Response(ProductOrderSerializer(qs, many=True).data)

    # POST — create order
    items_data = request.data.get('items', [])
    if not items_data:
        return Response({'error': 'items required'}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        # Validate all items and compute total
        total = 0
        validated_items = []
        seller = None
        for item in items_data:
            try:
                product = AgriculturalProduct.objects.select_for_update().get(pk=item['product_id'], status='active')
            except AgriculturalProduct.DoesNotExist:
                return Response({'error': f"Product {item['product_id']} not found"}, status=status.HTTP_400_BAD_REQUEST)
            qty = item.get('quantity', 0)
            if product.stock_quantity < qty:
                return Response({'error': f"Insufficient stock for {product.name}"}, status=status.HTTP_400_BAD_REQUEST)
            if seller and seller != product.seller:
                return Response({'error': 'All items must be from the same seller'}, status=status.HTTP_400_BAD_REQUEST)
            seller = product.seller
            line_total = qty * product.price_per_unit
            total += line_total
            validated_items.append((product, qty, product.price_per_unit, line_total))

        order = ProductOrder.objects.create(
            buyer=request.user, seller=seller,
            total_amount=total,
            delivery_address=request.data.get('delivery_address', ''),
            notes=request.data.get('notes', ''),
        )
        for product, qty, unit_price, line_total in validated_items:
            ProductOrderItem.objects.create(
                order=order, product=product,
                quantity=qty, unit_price=unit_price, total_price=line_total
            )
            product.stock_quantity -= qty
            product.save(update_fields=['stock_quantity'])

    return Response(ProductOrderSerializer(order).data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def product_order_detail(request, pk):
    try:
        order = ProductOrder.objects.prefetch_related('items__product').get(pk=pk)
    except ProductOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if order.buyer != request.user and order.seller != request.user and request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        return Response(ProductOrderSerializer(order).data)

    new_status = request.data.get('status')
    if new_status:
        order.status = new_status
        order.save(update_fields=['status', 'updated_at'])
    return Response(ProductOrderSerializer(order).data)


# ─── Crop Categories & Varieties ──────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([AllowAny])
def crop_categories(request):
    qs = CropCategory.objects.filter(is_active=True)
    return Response(CropCategorySerializer(qs, many=True).data)


@api_view(['GET'])
@permission_classes([AllowAny])
def crop_varieties(request):
    category = request.GET.get('category_id')
    qs = CropVariety.objects.filter(is_active=True).select_related('category')
    if category:
        qs = qs.filter(category_id=category)
    return Response(CropVarietySerializer(qs, many=True).data)


# ─── Farmer Produce Listings ──────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def produce_listings(request):
    if request.method == 'GET':
        qs = ProduceListing.objects.filter(status='active').select_related('farmer', 'crop_variety__category').prefetch_related('images')
        district = request.GET.get('district')
        state = request.GET.get('state')
        variety = request.GET.get('variety_id')
        if district:
            qs = qs.filter(district__iexact=district)
        if state:
            qs = qs.filter(state__iexact=state)
        if variety:
            qs = qs.filter(crop_variety_id=variety)
        return Response(ProduceListingSerializer(qs, many=True).data)

    if not request.user.is_authenticated:
        return Response({'error': 'Authentication required'}, status=status.HTTP_401_UNAUTHORIZED)
    serializer = ProduceListingSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    listing = serializer.save(farmer=request.user)
    return Response(ProduceListingSerializer(listing).data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def produce_listing_detail(request, pk):
    try:
        listing = ProduceListing.objects.get(pk=pk)
    except ProduceListing.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        return Response(ProduceListingSerializer(listing).data)

    if listing.farmer != request.user and request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'PATCH':
        old_price = listing.farmer_asking_price
        serializer = ProduceListingSerializer(listing, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        # Track price change
        if 'farmer_asking_price' in request.data and updated.farmer_asking_price != old_price:
            ProducePriceHistory.objects.create(
                listing=updated, old_price=old_price,
                new_price=updated.farmer_asking_price, changed_by=request.user
            )
        return Response(ProduceListingSerializer(updated).data)

    listing.status = 'cancelled'
    listing.save(update_fields=['status'])
    return Response({'status': 'cancelled'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_produce_listings(request):
    qs = ProduceListing.objects.filter(farmer=request.user).select_related('crop_variety__category').prefetch_related('images', 'price_history')
    return Response(ProduceListingSerializer(qs, many=True).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def produce_price_history(request, pk):
    try:
        listing = ProduceListing.objects.get(pk=pk, farmer=request.user)
    except ProduceListing.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    history = listing.price_history.all()
    return Response(ProducePriceHistorySerializer(history, many=True).data)


# ─── Phase 04: Farmer Dashboard Summary ──────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def farmer_dashboard(request):
    """Aggregated dashboard data for the authenticated farmer."""
    from django.db.models import Sum, Count, Q
    from payments.models import FarmerPayable
    from buyers.models import VillageCollectionItem, DealerFarmerMapping

    user = request.user

    # Produce listings summary
    listings = ProduceListing.objects.filter(farmer=user)
    active_listings = listings.filter(status='active').count()
    total_stock = listings.filter(status='active').aggregate(s=Sum('available_quantity'))['s'] or 0
    reserved_stock = listings.filter(status='active').aggregate(s=Sum('reserved_quantity'))['s'] or 0

    # Collection items
    collection_items = VillageCollectionItem.objects.filter(farmer=user)
    pending_collections = collection_items.filter(status__in=['listed', 'confirmed', 'collected']).count()
    completed_collections = collection_items.filter(status__in=['weighed', 'paid']).count()

    # Earnings from FarmerPayable
    payables = FarmerPayable.objects.filter(farmer=user)
    total_payable = payables.aggregate(s=Sum('total_payable'))['s'] or 0
    paid_amount = payables.filter(status='paid').aggregate(s=Sum('total_payable'))['s'] or 0
    pending_payment = payables.filter(status__in=['pending', 'approved']).aggregate(s=Sum('total_payable'))['s'] or 0

    # Assigned dealer
    dealer_mapping = DealerFarmerMapping.objects.filter(farmer=user, is_active=True).select_related('dealer', 'village').first()
    dealer_info = None
    if dealer_mapping:
        d = dealer_mapping.dealer
        dealer_info = {
            'id': d.id,
            'name': d.get_full_name() or d.phone,
            'phone': d.phone,
            'village': dealer_mapping.village.name if dealer_mapping.village else '',
            'assigned_at': dealer_mapping.mapped_at,
        }

    # Recent listings (last 5)
    recent_listings = listings.order_by('-created_at')[:5].values(
        'id', 'status', 'available_quantity', 'unit', 'farmer_asking_price',
        'crop_variety__name', 'created_at'
    )

    # Recent collection items (last 5)
    recent_collections = collection_items.order_by('-created_at').select_related(
        'collection_order__village', 'produce_listing__crop_variety'
    )[:5]
    recent_collection_data = [{
        'id': ci.id,
        'crop': ci.produce_listing.crop_variety.name if ci.produce_listing else '',
        'village': ci.collection_order.village.name if ci.collection_order else '',
        'listed_quantity': str(ci.listed_quantity),
        'status': ci.status,
        'farmer_agreed_price': str(ci.farmer_agreed_price),
        'payment_entitlement': str(ci.payment_entitlement),
        'created_at': ci.created_at,
    } for ci in recent_collections]

    return Response({
        'produce': {
            'active_listings': active_listings,
            'total_available_stock': float(total_stock),
            'reserved_stock': float(reserved_stock),
            'remaining_stock': float(total_stock) - float(reserved_stock),
        },
        'collections': {
            'pending': pending_collections,
            'completed': completed_collections,
        },
        'earnings': {
            'total_payable': float(total_payable),
            'paid': float(paid_amount),
            'pending_payment': float(pending_payment),
        },
        'dealer': dealer_info,
        'recent_listings': list(recent_listings),
        'recent_collections': recent_collection_data,
    })


# ─── Phase 04: Inventory Update (transaction-safe, prevents overselling) ──────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def update_inventory(request, pk):
    """
    Update available_quantity on a produce listing.
    - Cannot reduce below reserved_quantity (prevents overselling).
    - Records stock movement in ProduceStockHistory.
    """
    new_qty_raw = request.data.get('available_quantity')
    reason = request.data.get('reason', '')

    if new_qty_raw is None:
        return Response({'error': 'available_quantity is required'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        new_qty = float(new_qty_raw)
    except (ValueError, TypeError):
        return Response({'error': 'available_quantity must be a number'}, status=status.HTTP_400_BAD_REQUEST)

    if new_qty < 0:
        return Response({'error': 'Quantity cannot be negative'}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        try:
            listing = ProduceListing.objects.select_for_update().get(pk=pk, farmer=request.user)
        except ProduceListing.DoesNotExist:
            return Response({'error': 'Listing not found or not yours'}, status=status.HTTP_404_NOT_FOUND)

        if new_qty < float(listing.reserved_quantity):
            return Response({
                'error': f'Cannot reduce below reserved quantity ({listing.reserved_quantity} {listing.unit}). Cancel or adjust collection orders first.'
            }, status=status.HTTP_400_BAD_REQUEST)

        old_qty = listing.available_quantity
        listing.available_quantity = new_qty
        if new_qty == 0:
            listing.status = 'sold'
        elif listing.status == 'sold' and new_qty > 0:
            listing.status = 'active'
        listing.save(update_fields=['available_quantity', 'status', 'updated_at'])

        ProduceStockHistory.objects.create(
            listing=listing,
            old_quantity=old_qty,
            new_quantity=new_qty,
            reason=reason or 'Manual update',
        )

    return Response(ProduceListingSerializer(listing).data)


# ─── Phase 04: Price Update (never changes confirmed order prices) ─────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def update_price(request, pk):
    """
    Update farmer_asking_price on a listing.
    Records price history. Does NOT retroactively change confirmed collection items.
    """
    try:
        listing = ProduceListing.objects.get(pk=pk, farmer=request.user)
    except ProduceListing.DoesNotExist:
        return Response({'error': 'Listing not found or not yours'}, status=status.HTTP_404_NOT_FOUND)

    new_price_raw = request.data.get('farmer_asking_price')
    if new_price_raw is None:
        return Response({'error': 'farmer_asking_price is required'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        new_price = float(new_price_raw)
    except (ValueError, TypeError):
        return Response({'error': 'farmer_asking_price must be a number'}, status=status.HTTP_400_BAD_REQUEST)

    if new_price <= 0:
        return Response({'error': 'Price must be greater than zero'}, status=status.HTTP_400_BAD_REQUEST)

    old_price = listing.farmer_asking_price
    if float(old_price) == new_price:
        return Response(ProduceListingSerializer(listing).data)

    listing.farmer_asking_price = new_price
    listing.save(update_fields=['farmer_asking_price', 'updated_at'])

    ProducePriceHistory.objects.create(
        listing=listing, old_price=old_price,
        new_price=new_price, changed_by=request.user
    )

    return Response(ProduceListingSerializer(listing).data)


# ─── Phase 04: Produce Image Upload ──────────────────────────────────────────

@api_view(['POST', 'DELETE'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def produce_images(request, pk):
    """Upload or delete images for a produce listing."""
    try:
        listing = ProduceListing.objects.get(pk=pk, farmer=request.user)
    except ProduceListing.DoesNotExist:
        return Response({'error': 'Listing not found or not yours'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'POST':
        image_file = request.FILES.get('image')
        if not image_file:
            return Response({'error': 'image file is required'}, status=status.HTTP_400_BAD_REQUEST)

        from payments.file_validators import validate_image_upload
        err_response = validate_image_upload(image_file)
        if err_response:
            return err_response

        is_primary = not listing.images.exists()
        img = ProduceImage.objects.create(listing=listing, image=image_file, is_primary=is_primary)
        return Response({
            'id': img.id,
            'image': request.build_absolute_uri(img.image.url) if img.image else None,
            'is_primary': img.is_primary,
        }, status=status.HTTP_201_CREATED)

    # DELETE
    image_id = request.data.get('image_id')
    if not image_id:
        return Response({'error': 'image_id required'}, status=status.HTTP_400_BAD_REQUEST)
    ProduceImage.objects.filter(id=image_id, listing=listing).delete()
    return Response({'status': 'deleted'})


# ─── Phase 04: Farmer Orders (all order types) ───────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def farmer_orders(request):
    """All order types for the authenticated farmer."""
    from buyers.models import VillageCollectionItem
    from bookings.models import Booking

    order_type = request.GET.get('type', 'all')

    result = {}

    if order_type in ('all', 'input_purchases'):
        input_orders = ProductOrder.objects.filter(buyer=request.user).prefetch_related('items__product').order_by('-created_at')[:20]
        result['input_purchases'] = [{
            'id': o.id, 'order_id': o.order_id, 'status': o.status,
            'total_amount': str(o.total_amount),
            'items_count': o.items.count(),
            'created_at': o.created_at,
        } for o in input_orders]

    if order_type in ('all', 'collection_orders'):
        collection_items = VillageCollectionItem.objects.filter(
            farmer=request.user
        ).select_related('collection_order__village', 'produce_listing__crop_variety').order_by('-created_at')[:20]
        result['collection_orders'] = [{
            'id': ci.id,
            'crop': ci.produce_listing.crop_variety.name if ci.produce_listing else '',
            'unit': ci.produce_listing.unit if ci.produce_listing else 'kg',
            'village': ci.collection_order.village.name if ci.collection_order else '',
            'dealer': ci.collection_order.dealer.get_full_name() if ci.collection_order else '',
            'listed_quantity': str(ci.listed_quantity),
            'final_accepted_quantity': str(ci.final_accepted_quantity),
            'farmer_agreed_price': str(ci.farmer_agreed_price),
            'payment_entitlement': str(ci.payment_entitlement),
            'status': ci.status,
            'collection_date': ci.collection_order.collection_date if ci.collection_order else None,
            'created_at': ci.created_at,
        } for ci in collection_items]

    if order_type in ('all', 'fpo_collections'):
        from fpo.models import FPOCollectionItem
        fpo_items = FPOCollectionItem.objects.filter(
            farmer=request.user
        ).select_related(
            'fpo_collection__fpo', 'produce_listing__crop_variety',
            'village_collection_item__collection_order__village'
        ).order_by('-created_at')[:20]
        result['fpo_collections'] = [{
            'id': fi.id,
            'crop': fi.produce_listing.crop_variety.name if fi.produce_listing else '',
            'unit': fi.produce_listing.unit if fi.produce_listing else 'kg',
            'village': (
                fi.village_collection_item.collection_order.village.name
                if fi.village_collection_item and fi.village_collection_item.collection_order else ''
            ),
            'fpo_name': fi.fpo_collection.fpo.name if fi.fpo_collection else '',
            'listed_quantity': str(fi.listed_quantity),
            'collected_quantity': str(fi.collected_quantity),
            'farmer_agreed_price': str(fi.farmer_agreed_price),
            'payment_entitlement': str(
                fi.village_collection_item.payment_entitlement
                if fi.village_collection_item else 0
            ),
            'status': fi.status,
            'created_at': fi.created_at,
        } for fi in fpo_items]

    if order_type in ('all', 'machinery_bookings'):
        bookings = Booking.objects.filter(farmer=request.user).order_by('-created_at')[:20]
        result['machinery_bookings'] = [{
            'id': b.id, 'booking_id': b.booking_id,
            'service': b.service, 'service_display': b.get_service_display(),
            'status': b.status, 'amount': str(b.amount),
            'scheduled_date': b.scheduled_date,
            'area_acres': str(b.area_acres),
            'created_at': b.created_at,
        } for b in bookings]

    return Response(result)


# ─── Phase 04: Farmer Earnings ────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def farmer_earnings(request):
    """
    Farmer earnings from produce sales.
    Uses FarmerPayable — farmer_agreed_price × final_accepted_quantity.
    Commission is NEVER deducted from farmer payable.
    """
    from django.db.models import Sum
    from payments.models import FarmerPayable
    from buyers.models import VillageCollectionItem

    payables = FarmerPayable.objects.filter(farmer=request.user)
    total = payables.aggregate(s=Sum('total_payable'))['s'] or 0
    paid = payables.filter(status='paid').aggregate(s=Sum('total_payable'))['s'] or 0
    pending = payables.filter(status__in=['pending', 'approved']).aggregate(s=Sum('total_payable'))['s'] or 0
    disputed = payables.filter(status='disputed').aggregate(s=Sum('total_payable'))['s'] or 0

    # Collection value from VillageCollectionItem (pending payment)
    collection_items = VillageCollectionItem.objects.filter(farmer=request.user)
    pending_collection_value = collection_items.filter(
        status__in=['listed', 'confirmed', 'collected', 'weighed']
    ).aggregate(s=Sum('payment_entitlement'))['s'] or 0

    # Transaction history
    transactions = [{
        'id': p.id,
        'reference_id': p.reference_id,
        'quantity': str(p.quantity),
        'agreed_price_per_unit': str(p.agreed_price_per_unit),
        'total_payable': str(p.total_payable),
        'status': p.status,
        'notes': p.notes,
        'created_at': p.created_at,
    } for p in payables.order_by('-created_at')[:30]]

    return Response({
        'summary': {
            'total_payable': float(total),
            'paid': float(paid),
            'pending_payment': float(pending),
            'disputed': float(disputed),
            'pending_collection_value': float(pending_collection_value),
        },
        'transactions': transactions,
    })


# ─── Phase 04: Assigned Dealer Info ──────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_dealer(request):
    """Return the dealer assigned to this farmer via DealerFarmerMapping."""
    from buyers.models import DealerFarmerMapping
    mapping = DealerFarmerMapping.objects.filter(
        farmer=request.user, is_active=True
    ).select_related('dealer', 'village').first()

    if not mapping:
        return Response({'dealer': None, 'message': 'No dealer assigned yet'})

    d = mapping.dealer
    return Response({
        'dealer': {
            'id': d.id,
            'name': d.get_full_name() or d.phone,
            'phone': d.phone,
            'district': d.district,
            'state': d.state,
            'village': mapping.village.name if mapping.village else '',
            'is_active': mapping.is_active,
            'assigned_at': mapping.mapped_at,
        }
    })


# ─── Phase 04: Stock History ──────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def produce_stock_history(request, pk):
    try:
        listing = ProduceListing.objects.get(pk=pk, farmer=request.user)
    except ProduceListing.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    history = listing.stock_history.all()
    data = [{
        'id': h.id, 'old_quantity': str(h.old_quantity),
        'new_quantity': str(h.new_quantity), 'reason': h.reason,
        'changed_at': h.changed_at,
    } for h in history]
    return Response(data)
