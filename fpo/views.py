from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from .models import FPOProfile, FPODocument, FPOVillageMapping, FPODealerMapping, FPOCollection, FPOCollectionItem
from .serializers import (
    FPOProfileSerializer, FPODocumentSerializer, FPOVillageMappingSerializer,
    FPODealerMappingSerializer, FPOCollectionSerializer, FPOCollectionItemSerializer,
)


def get_fpo_or_403(user):
    try:
        return FPOProfile.objects.get(contact_person=user), None
    except FPOProfile.DoesNotExist:
        return None, Response({'error': 'FPO profile not found'}, status=status.HTTP_403_FORBIDDEN)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fpo_profiles_list(request):
    """Active FPO list — accessible to authenticated dealers for handover picker."""
    qs = FPOProfile.objects.filter(status='active').only('id', 'name', 'district', 'state')
    return Response([{'id': f.id, 'name': f.name, 'district': f.district, 'state': f.state} for f in qs])


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def fpo_profile(request):
    if request.method == 'GET':
        if request.user.role in ('admin', 'manager'):
            profiles = FPOProfile.objects.all()
            return Response(FPOProfileSerializer(profiles, many=True).data)
        fpo, err = get_fpo_or_403(request.user)
        if err:
            return err
        return Response(FPOProfileSerializer(fpo).data)

    if FPOProfile.objects.filter(contact_person=request.user).exists():
        return Response({'error': 'FPO profile already exists'}, status=status.HTTP_400_BAD_REQUEST)
    serializer = FPOProfileSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(contact_person=request.user)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def fpo_profile_update(request, pk):
    try:
        fpo = FPOProfile.objects.get(pk=pk)
    except FPOProfile.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    if fpo.contact_person != request.user and request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    serializer = FPOProfileSerializer(fpo, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def fpo_documents(request):
    fpo, err = get_fpo_or_403(request.user)
    if err:
        return err
    if request.method == 'GET':
        docs = FPODocument.objects.filter(fpo=fpo)
        return Response(FPODocumentSerializer(docs, many=True).data)
    serializer = FPODocumentSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(fpo=fpo)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def fpo_villages(request):
    fpo, err = get_fpo_or_403(request.user)
    if err and request.user.role not in ('admin', 'manager'):
        return err
    if request.method == 'GET':
        if request.user.role in ('admin', 'manager'):
            fpo_id = request.GET.get('fpo_id')
            qs = FPOVillageMapping.objects.filter(fpo_id=fpo_id) if fpo_id else FPOVillageMapping.objects.all()
        else:
            qs = FPOVillageMapping.objects.filter(fpo=fpo, is_active=True)
        return Response(FPOVillageMappingSerializer(qs, many=True).data)
    serializer = FPOVillageMappingSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def fpo_dealers(request):
    fpo, err = get_fpo_or_403(request.user)
    if err:
        return err
    if request.method == 'GET':
        qs = FPODealerMapping.objects.filter(fpo=fpo, is_active=True)
        return Response(FPODealerMappingSerializer(qs, many=True).data)
    serializer = FPODealerMappingSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(fpo=fpo)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def fpo_collections(request):
    fpo, err = get_fpo_or_403(request.user)
    if err:
        return err
    if request.method == 'GET':
        qs = FPOCollection.objects.filter(fpo=fpo).prefetch_related('items__farmer')
        return Response(FPOCollectionSerializer(qs, many=True).data)
    serializer = FPOCollectionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save(fpo=fpo)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def fpo_collection_detail(request, pk):
    fpo, err = get_fpo_or_403(request.user)
    if err:
        return err
    try:
        collection = FPOCollection.objects.get(pk=pk, fpo=fpo)
    except FPOCollection.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'GET':
        return Response(FPOCollectionSerializer(collection).data)
    serializer = FPOCollectionSerializer(collection, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def fpo_collection_item_update(request, collection_pk, item_pk):
    fpo, err = get_fpo_or_403(request.user)
    if err:
        return err
    try:
        item = FPOCollectionItem.objects.get(pk=item_pk, fpo_collection_id=collection_pk, fpo_collection__fpo=fpo)
    except FPOCollectionItem.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    serializer = FPOCollectionItemSerializer(item, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data)
