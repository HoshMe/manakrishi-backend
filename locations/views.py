from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from .models import State, District, Mandal, Village
from .serializers import StateSerializer, DistrictSerializer, MandalSerializer, VillageSerializer


@api_view(['GET'])
@permission_classes([AllowAny])
def states(request):
    qs = State.objects.filter(is_active=True)
    return Response(StateSerializer(qs, many=True).data)


@api_view(['GET'])
@permission_classes([AllowAny])
def districts(request):
    state_id = request.GET.get('state_id')
    qs = District.objects.filter(is_active=True)
    if state_id:
        qs = qs.filter(state_id=state_id)
    return Response(DistrictSerializer(qs, many=True).data)


@api_view(['GET'])
@permission_classes([AllowAny])
def mandals(request):
    district_id = request.GET.get('district_id')
    qs = Mandal.objects.filter(is_active=True)
    if district_id:
        qs = qs.filter(district_id=district_id)
    return Response(MandalSerializer(qs, many=True).data)


@api_view(['GET'])
@permission_classes([AllowAny])
def villages(request):
    mandal_id = request.GET.get('mandal_id')
    qs = Village.objects.filter(is_active=True)
    if mandal_id:
        qs = qs.filter(mandal_id=mandal_id)
    return Response(VillageSerializer(qs, many=True).data)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def admin_states(request):
    from rest_framework.permissions import IsAuthenticated
    if request.user.role not in ('admin', 'manager') and not request.user.is_superuser:
        return Response({'error': 'Not authorized'}, status=403)
    if request.method == 'GET':
        qs = State.objects.all()
        return Response(StateSerializer(qs, many=True).data)
    s = State.objects.create(
        name=request.data.get('name', ''),
        code=request.data.get('code', ''),
        is_active=request.data.get('is_active', True),
    )
    return Response(StateSerializer(s).data, status=201)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def admin_districts(request):
    if request.user.role not in ('admin', 'manager') and not request.user.is_superuser:
        return Response({'error': 'Not authorized'}, status=403)
    if request.method == 'GET':
        state_id = request.GET.get('state_id')
        qs = District.objects.select_related('state').all()
        if state_id:
            qs = qs.filter(state_id=state_id)
        return Response(DistrictSerializer(qs, many=True).data)
    d = District.objects.create(
        state_id=request.data.get('state_id'),
        name=request.data.get('name', ''),
        is_active=request.data.get('is_active', True),
    )
    return Response(DistrictSerializer(d).data, status=201)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def admin_mandals(request):
    if request.user.role not in ('admin', 'manager') and not request.user.is_superuser:
        return Response({'error': 'Not authorized'}, status=403)
    if request.method == 'GET':
        district_id = request.GET.get('district_id')
        qs = Mandal.objects.select_related('district__state').all()
        if district_id:
            qs = qs.filter(district_id=district_id)
        return Response(MandalSerializer(qs, many=True).data)
    m = Mandal.objects.create(
        district_id=request.data.get('district_id'),
        name=request.data.get('name', ''),
        is_active=request.data.get('is_active', True),
    )
    return Response(MandalSerializer(m).data, status=201)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def admin_villages(request):
    if request.user.role not in ('admin', 'manager') and not request.user.is_superuser:
        return Response({'error': 'Not authorized'}, status=403)
    if request.method == 'GET':
        mandal_id = request.GET.get('mandal_id')
        qs = Village.objects.select_related('mandal__district__state').all()
        if mandal_id:
            qs = qs.filter(mandal_id=mandal_id)
        return Response(VillageSerializer(qs, many=True).data)
    v = Village.objects.create(
        mandal_id=request.data.get('mandal_id'),
        name=request.data.get('name', ''),
        pincode=request.data.get('pincode', ''),
        is_active=request.data.get('is_active', True),
    )
    return Response(VillageSerializer(v).data, status=201)
