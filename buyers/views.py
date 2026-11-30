from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from .models import (
    DealerVillageMapping, DealerFarmerMapping,
    VillageCollectionOrder, VillageCollectionItem, WeighingRecord,
    BuyerProfile, BuyerDocument, BuyerRequirement,
    PriceNegotiation, NegotiationMessage,
    BulkPurchaseOrder, BulkOrderAllocation, DispatchRecord, DeliveryRecord,
)
from .serializers import (
    DealerVillageMappingSerializer, DealerFarmerMappingSerializer,
    VillageCollectionOrderSerializer, VillageCollectionItemSerializer, WeighingRecordSerializer,
    BuyerProfileSerializer, BuyerDocumentSerializer, BuyerRequirementSerializer,
    PriceNegotiationSerializer, NegotiationMessageSerializer,
    BulkPurchaseOrderSerializer, BulkOrderAllocationSerializer,
    DispatchRecordSerializer, DeliveryRecordSerializer,
)


# ─── Dealer Village Mappings ──────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def dealer_villages(request):
    if request.method == 'GET':
        qs = DealerVillageMapping.objects.filter(dealer=request.user, is_active=True)
        return Response(DealerVillageMappingSerializer(qs, many=True).data)
    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    serializer = DealerVillageMappingSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(assigned_by=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def dealer_farmers(request):
    if request.method == 'GET':
        qs = DealerFarmerMapping.objects.filter(dealer=request.user, is_active=True)
        return Response(DealerFarmerMappingSerializer(qs, many=True).data)
    serializer = DealerFarmerMappingSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(dealer=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


# ─── Village Collection Orders ────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def collection_orders(request):
    if request.method == 'GET':
        if request.user.role in ('admin', 'manager'):
            qs = VillageCollectionOrder.objects.all()
        else:
            qs = VillageCollectionOrder.objects.filter(dealer=request.user)
        return Response(VillageCollectionOrderSerializer(qs, many=True).data)

    if request.user.role not in ('dealer', 'admin', 'manager'):
        return Response({'error': 'Only dealers can create collection orders'}, status=status.HTTP_403_FORBIDDEN)
    serializer = VillageCollectionOrderSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(dealer=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def collection_order_detail(request, pk):
    try:
        order = VillageCollectionOrder.objects.prefetch_related('items__farmer', 'items__weighing_records').get(pk=pk)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    if order.dealer != request.user and request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    if request.method == 'GET':
        return Response(VillageCollectionOrderSerializer(order).data)
    serializer = VillageCollectionOrderSerializer(order, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def add_collection_item(request, order_pk):
    try:
        order = VillageCollectionOrder.objects.get(pk=order_pk, dealer=request.user)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    serializer = VillageCollectionItemSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    item = serializer.save(collection_order=order)
    # Auto-increment reserved_quantity on the produce listing
    from django.db.models import F
    from marketplace.models import ProduceListing
    ProduceListing.objects.filter(pk=item.produce_listing_id).update(
        reserved_quantity=F('reserved_quantity') + item.listed_quantity
    )
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def update_collection_item(request, order_pk, item_pk):
    try:
        item = VillageCollectionItem.objects.get(pk=item_pk, collection_order_id=order_pk, collection_order__dealer=request.user)
    except VillageCollectionItem.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    old_qty = item.listed_quantity
    old_status = item.status
    serializer = VillageCollectionItemSerializer(item, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    updated = serializer.save()
    # Adjust reserved_quantity if listed_quantity changed or item cancelled
    from django.db.models import F
    from marketplace.models import ProduceListing
    new_status = updated.status
    new_qty = updated.listed_quantity
    if new_status == 'cancelled' and old_status != 'cancelled':
        # Release reservation
        ProduceListing.objects.filter(pk=updated.produce_listing_id).update(
            reserved_quantity=F('reserved_quantity') - old_qty
        )
    elif new_status != 'cancelled' and old_status != 'cancelled' and new_qty != old_qty:
        # Adjust delta
        delta = new_qty - old_qty
        ProduceListing.objects.filter(pk=updated.produce_listing_id).update(
            reserved_quantity=F('reserved_quantity') + delta
        )
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def add_weighing_record(request, item_pk):
    try:
        item = VillageCollectionItem.objects.get(pk=item_pk, collection_order__dealer=request.user)
    except VillageCollectionItem.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    serializer = WeighingRecordSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(collection_item=item, weighed_by=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


# ─── Buyer Profile ────────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def buyer_profile(request):
    if request.method == 'GET':
        if request.user.role in ('admin', 'manager'):
            return Response(BuyerProfileSerializer(BuyerProfile.objects.all(), many=True).data)
        try:
            profile = BuyerProfile.objects.get(user=request.user)
            return Response(BuyerProfileSerializer(profile).data)
        except BuyerProfile.DoesNotExist:
            return Response({'error': 'Buyer profile not found'}, status=status.HTTP_404_NOT_FOUND)

    if BuyerProfile.objects.filter(user=request.user).exists():
        return Response({'error': 'Buyer profile already exists'}, status=status.HTTP_400_BAD_REQUEST)
    serializer = BuyerProfileSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(user=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def buyer_documents(request):
    try:
        profile = BuyerProfile.objects.get(user=request.user)
    except BuyerProfile.DoesNotExist:
        return Response({'error': 'Buyer profile not found'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'GET':
        return Response(BuyerDocumentSerializer(profile.documents.all(), many=True).data)
    serializer = BuyerDocumentSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(buyer=profile)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


# ─── Buyer Requirements ───────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def buyer_requirements(request):
    try:
        profile = BuyerProfile.objects.get(user=request.user)
    except BuyerProfile.DoesNotExist:
        return Response({'error': 'Buyer profile not found'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'GET':
        return Response(BuyerRequirementSerializer(profile.requirements.all(), many=True).data)
    serializer = BuyerRequirementSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(buyer=profile)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def open_requirements(request):
    """Public listing of open buyer requirements — visible to dealers/FPOs."""
    qs = BuyerRequirement.objects.filter(status='open').select_related('buyer', 'crop_variety')
    variety = request.GET.get('variety_id')
    district = request.GET.get('district')
    if variety:
        qs = qs.filter(crop_variety_id=variety)
    if district:
        qs = qs.filter(delivery_district__iexact=district)
    return Response(BuyerRequirementSerializer(qs, many=True).data)


# ─── Price Negotiation ────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def negotiations(request, requirement_pk):
    try:
        requirement = BuyerRequirement.objects.get(pk=requirement_pk)
    except BuyerRequirement.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'GET':
        qs = PriceNegotiation.objects.filter(requirement=requirement).prefetch_related('messages')
        return Response(PriceNegotiationSerializer(qs, many=True).data)
    serializer = PriceNegotiationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(requirement=requirement, initiated_by=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def negotiation_message(request, negotiation_pk):
    try:
        negotiation = PriceNegotiation.objects.get(pk=negotiation_pk)
    except PriceNegotiation.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    serializer = NegotiationMessageSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(negotiation=negotiation, sender=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


# ─── Bulk Purchase Orders ─────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def bulk_orders(request):
    if request.method == 'GET':
        try:
            profile = BuyerProfile.objects.get(user=request.user)
            qs = BulkPurchaseOrder.objects.filter(buyer=profile).prefetch_related('allocations')
        except BuyerProfile.DoesNotExist:
            if request.user.role in ('admin', 'manager'):
                qs = BulkPurchaseOrder.objects.all()
            else:
                return Response({'error': 'Buyer profile not found'}, status=status.HTTP_404_NOT_FOUND)
        return Response(BulkPurchaseOrderSerializer(qs, many=True).data)

    try:
        profile = BuyerProfile.objects.get(user=request.user)
    except BuyerProfile.DoesNotExist:
        return Response({'error': 'Buyer profile not found'}, status=status.HTTP_404_NOT_FOUND)
    serializer = BulkPurchaseOrderSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(buyer=profile)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def bulk_order_detail(request, pk):
    try:
        order = BulkPurchaseOrder.objects.prefetch_related('allocations__farmer').get(pk=pk)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'GET':
        return Response(BulkPurchaseOrderSerializer(order).data)
    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    serializer = BulkPurchaseOrderSerializer(order, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def add_dispatch(request, order_pk):
    if request.user.role not in ('admin', 'manager', 'fpo'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    try:
        order = BulkPurchaseOrder.objects.get(pk=order_pk)
    except BulkPurchaseOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    serializer = DispatchRecordSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(bulk_order=order, dispatched_by=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def confirm_delivery(request, dispatch_pk):
    try:
        dispatch = DispatchRecord.objects.get(pk=dispatch_pk)
    except DispatchRecord.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    if hasattr(dispatch, 'delivery'):
        return Response({'error': 'Delivery already recorded'}, status=status.HTTP_400_BAD_REQUEST)
    serializer = DeliveryRecordSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(dispatch=dispatch, received_by=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)
