from django.db import models
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response

from accounts.models import User
from .models import Booking
from .serializers import BookingSerializer, CreateBookingSerializer
from notifications.tasks import send_booking_notification


class IsRole:
    """Mixin to check user role"""
    def check_role(self, request, allowed_roles):
        return request.user.role in allowed_roles or request.user.role == 'admin'


class BookingViewSet(viewsets.ModelViewSet, IsRole):
    serializer_class = BookingSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = 'booking_id'

    def get_queryset(self):
        user = self.request.user
        if user.role == 'farmer':
            qs = Booking.objects.filter(farmer=user)
        elif user.role == 'operator':
            if user.district:
                qs = Booking.objects.filter(
                    models.Q(operator=user) |
                    models.Q(status='pending', farmer__district__iexact=user.district)
                ).distinct()
            else:
                qs = Booking.objects.filter(operator=user)
        elif user.role == 'dealer':
            qs = Booking.objects.filter(dealer=user)
        elif user.role == 'manager':
            qs = Booking.objects.filter(farmer__district__iexact=user.district) if user.district else Booking.objects.all()
        elif user.role == 'admin':
            qs = Booking.objects.all()
        else:
            return Booking.objects.none()

        # Filter by status query param (supports comma-separated values e.g. ?status=confirmed,on_the_way)
        status_param = self.request.query_params.get('status', '').strip()
        if status_param:
            statuses = [s.strip() for s in status_param.split(',') if s.strip()]
            qs = qs.filter(status__in=statuses)
        return qs

    def get_serializer_class(self):
        if self.action == 'create':
            return CreateBookingSerializer
        return BookingSerializer

    def create(self, request, *args, **kwargs):
        print(f'BOOKING CREATE DATA: {request.data}')
        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            print(f'BOOKING VALIDATION ERRORS: {serializer.errors}')
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        self.perform_create(serializer)
        # Return full booking data including amount and booking_id
        booking = Booking.objects.get(id=serializer.instance.id)
        return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)

    def perform_create(self, serializer):
        user = self.request.user
        if user.role in ('dealer', 'operator', 'manager', 'admin'):
            farmer_id = self.request.data.get('farmer_id')
            farmer_phone = self.request.data.get('farmer_phone', '').strip()
            farmer_name = self.request.data.get('farmer_name', '').strip()
            farmer = None

            if farmer_id:
                farmer = User.objects.filter(id=farmer_id, role='farmer').first()
            elif farmer_phone:
                farmer = User.objects.filter(phone=farmer_phone).first()
                if not farmer:
                    name_parts = farmer_name.split(' ', 1)
                    farmer = User.objects.create_user(
                        username=farmer_phone,
                        phone=farmer_phone,
                        first_name=name_parts[0] if name_parts else farmer_name,
                        last_name=name_parts[1] if len(name_parts) > 1 else '',
                        role='farmer',
                        district=user.district or '',
                        state=user.state or '',
                    )
            elif farmer_name:
                import uuid
                name_parts = farmer_name.split(' ', 1)
                farmer = User.objects.create_user(
                    username=f'farmer_{uuid.uuid4().hex[:8]}',
                    first_name=name_parts[0],
                    last_name=name_parts[1] if len(name_parts) > 1 else '',
                    role='farmer',
                    district=user.district or '',
                    state=user.state or '',
                )

            if not farmer:
                from rest_framework.exceptions import ValidationError
                raise ValidationError({'farmer_name': 'Farmer name or phone is required'})

            kwargs = dict(farmer=farmer, status='pending', amount=0, booked_by=user)
            if user.role == 'dealer':
                kwargs['dealer'] = user
            booking = serializer.save(**kwargs)
        else:
            booking = serializer.save(farmer=self.request.user, status='pending', amount=0)

        # Dispatch to nearby operators
        from notifications.tasks import assign_booking_to_nearby_operators
        assign_booking_to_nearby_operators.delay(booking.id)
        send_booking_notification.delay(booking.id, 'booking_confirmed')

    @action(detail=True, methods=['post'])
    def assign_operator(self, request, booking_id=None):
        if not self.check_role(request, ['manager']):
            return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
        booking = self.get_object()
        operator_id = request.data.get('operator_id')
        booking.operator_id = operator_id
        booking.status = 'operator_assigned'
        booking.save()
        send_booking_notification.delay(booking.id, 'operator_assigned')
        return Response(BookingSerializer(booking).data)

    @action(detail=True, methods=['post'])
    def update_status(self, request, booking_id=None):
        booking = self.get_object()
        new_status = request.data.get('status')
        valid = ['on_the_way', 'in_progress', 'completed', 'cancelled']
        if new_status not in valid:
            return Response({'error': 'Invalid status'}, status=status.HTTP_400_BAD_REQUEST)

        booking.status = new_status
        if new_status == 'completed':
            booking.completed_at = timezone.now()
        booking.save()
        send_booking_notification.delay(booking.id, new_status)
        return Response(BookingSerializer(booking).data)

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Dashboard stats for managers — scoped to their district"""
        if not self.check_role(request, ['manager']):
            return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
        district = request.user.district
        qs = Booking.objects.filter(farmer__district__iexact=district) if district else Booking.objects.all()
        op_qs = User.objects.filter(role='operator', district__iexact=district) if district else User.objects.filter(role='operator')
        farmer_qs = User.objects.filter(role='farmer', district__iexact=district) if district else User.objects.filter(role='farmer')
        dealer_qs = User.objects.filter(role='dealer', district__iexact=district) if district else User.objects.filter(role='dealer')
        return Response({
            'total_bookings': qs.count(),
            'in_progress': qs.filter(status='in_progress').count(),
            'completed': qs.filter(status='completed').count(),
            'total_revenue': float(qs.filter(status='completed').aggregate(s=models.Sum('amount'))['s'] or 0),
            'total_partners': op_qs.count(),
            'total_farmers': farmer_qs.count(),
            'total_dealers': dealer_qs.count(),
            'district': district,
        })


from django.db import models  # noqa: E402

# (models already imported at top)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def rate_booking(request):
    """Rate a completed booking"""
    from .models import Rating
    booking_id = request.data.get('booking_id')
    rating_value = request.data.get('rating')
    review_text = request.data.get('review', '')

    booking = Booking.objects.filter(booking_id=booking_id, farmer=request.user, status='completed').first()
    if not booking:
        return Response({'error': 'Booking not found or not completed'}, status=status.HTTP_400_BAD_REQUEST)

    if hasattr(booking, 'rating'):
        return Response({'error': 'Already rated'}, status=status.HTTP_400_BAD_REQUEST)

    if not booking.operator:
        return Response({'error': 'No operator assigned'}, status=status.HTTP_400_BAD_REQUEST)

    Rating.objects.create(
        booking=booking,
        farmer=request.user,
        operator=booking.operator,
        rating=rating_value,
        review=review_text,
    )
    return Response({'status': 'ok', 'message': 'Rating submitted'})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def service_pricing(request):
    """Get or update service pricing - admin/manager only for POST"""
    from .models import ServicePricing
    DEFAULT_PRICING = {
        'drone_spraying': 600, 'tractor_rental': 700, 'rotavator': 500,
        'harvester': 1000, 'seed_drill': 400, 'water_tanker': 800,
        'cultivator': 450, 'fertilizer_spraying': 550,
    }
    if request.method == 'GET':
        pricing = {}
        db_prices = {p.service: p.price_per_acre for p in ServicePricing.objects.all()}
        for svc, default in DEFAULT_PRICING.items():
            pricing[svc] = float(db_prices.get(svc, default))
        return Response(pricing)

    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    for svc, price in request.data.items():
        if svc in DEFAULT_PRICING:
            ServicePricing.objects.update_or_create(service=svc, defaults={'price_per_acre': price})
    return Response({'status': 'updated'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def update_user_role(request):
    """Update user role - admin/manager only. Clears role-specific data to prevent glitches."""
    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    user_id = request.data.get('user_id')
    new_role = request.data.get('role')
    valid_roles = ['farmer', 'operator', 'dealer', 'manager']
    if new_role not in valid_roles:
        return Response({'error': 'Invalid role'}, status=status.HTTP_400_BAD_REQUEST)
    user = User.objects.filter(id=user_id).first()
    if not user:
        return Response({'error': 'User not found'}, status=status.HTTP_404_NOT_FOUND)
    old_role = user.role
    user.role = new_role
    update_fields = ['role']
    # Reset role-specific flags to prevent app glitches after role change
    if new_role != 'operator':
        user.is_on_duty = False
        update_fields.append('is_on_duty')
    if new_role == 'farmer':
        user.services = []
        user.needs_license = False
        update_fields += ['services', 'needs_license']
    user.save(update_fields=update_fields)
    return Response({'status': 'updated', 'user_id': user_id, 'old_role': old_role, 'role': new_role})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def operators_for_booking(request):
    """Admin/manager: list eligible operators for a booking with service pricing."""
    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    booking_id = request.GET.get('booking_id', '')
    booking = Booking.objects.filter(booking_id=booking_id).first()
    if not booking:
        return Response({'error': 'Booking not found'}, status=status.HTTP_404_NOT_FOUND)

    from .models import ServicePricing
    DEFAULT_PRICING = {
        'drone_spraying': 600, 'tractor_rental': 700, 'rotavator': 500,
        'harvester': 1000, 'seed_drill': 400, 'water_tanker': 800,
        'cultivator': 450, 'fertilizer_spraying': 550,
    }
    db_prices = {p.service: float(p.price_per_acre) for p in ServicePricing.objects.all()}
    price_per_acre = db_prices.get(booking.service, DEFAULT_PRICING.get(booking.service, 0))
    estimated_amount = round(price_per_acre * float(booking.area_acres), 2)

    # Find operators in same district who offer this service
    farmer_district = (booking.farmer.district or '').lower() if booking.farmer else ''
    ops = User.objects.filter(role='operator', is_active=True)
    if farmer_district:
        ops = ops.filter(district__iexact=farmer_district)

    result = []
    for op in ops:
        services = op.services or []
        matches_service = booking.service in services or not services
        result.append({
            'id': op.id,
            'name': op.get_full_name() or op.phone,
            'phone': op.phone,
            'district': op.district,
            'state': op.state,
            'is_on_duty': op.is_on_duty,
            'is_verified': op.is_verified,
            'services': services,
            'matches_service': matches_service,
            'machine_count': op.machines.filter(is_active=True).count(),
            'price_per_acre': price_per_acre,
            'estimated_amount': estimated_amount,
        })
    # Sort: service-matching + on-duty first
    result.sort(key=lambda x: (not x['matches_service'], not x['is_on_duty']))
    return Response({
        'booking_id': booking_id,
        'service': booking.service,
        'area_acres': str(booking.area_acres),
        'price_per_acre': price_per_acre,
        'estimated_amount': estimated_amount,
        'operators': result,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_assign_operator(request):
    """Admin/manager: manually assign an operator to a booking."""
    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    booking_id = request.data.get('booking_id')
    operator_id = request.data.get('operator_id')
    if not booking_id or not operator_id:
        return Response({'error': 'booking_id and operator_id required'}, status=status.HTTP_400_BAD_REQUEST)
    booking = Booking.objects.filter(booking_id=booking_id).first()
    if not booking:
        return Response({'error': 'Booking not found'}, status=status.HTTP_404_NOT_FOUND)
    operator = User.objects.filter(id=operator_id, role='operator').first()
    if not operator:
        return Response({'error': 'Operator not found'}, status=status.HTTP_404_NOT_FOUND)
    booking.operator = operator
    booking.status = 'operator_assigned'
    # Set price if not already set
    if not booking.amount or float(booking.amount) == 0:
        from .models import ServicePricing
        DEFAULT_PRICING = {
            'drone_spraying': 600, 'tractor_rental': 700, 'rotavator': 500,
            'harvester': 1000, 'seed_drill': 400, 'water_tanker': 800,
            'cultivator': 450, 'fertilizer_spraying': 550,
        }
        db_prices = {p.service: float(p.price_per_acre) for p in ServicePricing.objects.all()}
        price = db_prices.get(booking.service, DEFAULT_PRICING.get(booking.service, 0))
        booking.amount = round(price * float(booking.area_acres), 2)
    if booking.dealer:
        from .models import CommissionRule
        rate = CommissionRule.get_rate(booking.service, booking.farmer.district or '')
        booking.commission_amount = round(float(booking.amount) * rate / 100, 2)
    booking.save()
    send_booking_notification.delay(booking.id, 'operator_assigned')
    return Response(BookingSerializer(booking).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_create_booking(request):
    """Admin/manager: create a booking on behalf of a farmer."""
    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    # Resolve or create farmer
    farmer_id = request.data.get('farmer_id')
    farmer_phone = (request.data.get('farmer_phone') or '').strip()
    farmer_name = (request.data.get('farmer_name') or '').strip()
    farmer = None

    if farmer_id:
        farmer = User.objects.filter(id=farmer_id, role='farmer').first()
        if not farmer:
            return Response({'error': 'Farmer not found'}, status=status.HTTP_404_NOT_FOUND)
    elif farmer_phone:
        farmer = User.objects.filter(phone=farmer_phone).first()
        if not farmer:
            name_parts = farmer_name.split(' ', 1) if farmer_name else ['Farmer']
            farmer = User.objects.create_user(
                username=farmer_phone, phone=farmer_phone,
                first_name=name_parts[0],
                last_name=name_parts[1] if len(name_parts) > 1 else '',
                role='farmer',
                district=request.data.get('farmer_district', request.user.district or ''),
                state=request.data.get('farmer_state', request.user.state or ''),
            )
    else:
        return Response({'error': 'farmer_id or farmer_phone is required'}, status=status.HTTP_400_BAD_REQUEST)

    # Validate required booking fields
    required = ['service', 'crop', 'area_acres', 'scheduled_date', 'scheduled_time', 'location_address']
    missing = [f for f in required if not request.data.get(f)]
    if missing:
        return Response({'error': f'Missing fields: {missing}'}, status=status.HTTP_400_BAD_REQUEST)

    svc = request.data['service']
    valid_services = [c[0] for c in Booking.SERVICE_CHOICES]
    if svc not in valid_services:
        return Response({'error': f'service must be one of: {valid_services}'}, status=status.HTTP_400_BAD_REQUEST)

    # Compute amount from pricing
    from .models import ServicePricing
    DEFAULT_PRICING = {
        'drone_spraying': 600, 'tractor_rental': 700, 'rotavator': 500,
        'harvester': 1000, 'seed_drill': 400, 'water_tanker': 800,
        'cultivator': 450, 'fertilizer_spraying': 550,
    }
    db_prices = {p.service: float(p.price_per_acre) for p in ServicePricing.objects.all()}
    price_per_acre = db_prices.get(svc, DEFAULT_PRICING.get(svc, 0))
    area = float(request.data['area_acres'])
    amount = round(price_per_acre * area, 2)

    booking = Booking.objects.create(
        farmer=farmer,
        booked_by=request.user,
        service=svc,
        crop=request.data['crop'],
        area_acres=area,
        scheduled_date=request.data['scheduled_date'],
        scheduled_time=request.data['scheduled_time'],
        location_address=request.data['location_address'],
        location_lat=request.data.get('location_lat') or None,
        location_lng=request.data.get('location_lng') or None,
        spray_type=request.data.get('spray_type', ''),
        status='pending',
        amount=amount,
    )

    # Optional: immediately assign operator
    operator_id = request.data.get('operator_id')
    if operator_id:
        operator = User.objects.filter(id=operator_id, role='operator').first()
        if operator:
            booking.operator = operator
            booking.status = 'operator_assigned'
            from .models import CommissionRule
            rate = CommissionRule.get_rate(svc, farmer.district or '')
            booking.commission_amount = round(amount * rate / 100, 2)
            booking.save()
            send_booking_notification.delay(booking.id, 'operator_assigned')
        else:
            booking.save()
    else:
        booking.save()
        from notifications.tasks import assign_booking_to_nearby_operators
        assign_booking_to_nearby_operators.delay(booking.id)

    send_booking_notification.delay(booking.id, 'booking_confirmed')
    return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_update_booking(request):
    """Admin/manager: update any field on a booking — status, price, date, notes."""
    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    booking_id = request.data.get('booking_id')
    booking = Booking.objects.filter(booking_id=booking_id).first()
    if not booking:
        return Response({'error': 'Booking not found'}, status=status.HTTP_404_NOT_FOUND)

    updatable = ['status', 'amount', 'scheduled_date', 'scheduled_time', 'location_address', 'crop', 'area_acres', 'spray_type']
    changed = False
    for field in updatable:
        if field in request.data:
            setattr(booking, field, request.data[field])
            changed = True

    if 'status' in request.data:
        new_status = request.data['status']
        valid = [c[0] for c in Booking.STATUS_CHOICES]
        if new_status not in valid:
            return Response({'error': f'status must be one of: {valid}'}, status=status.HTTP_400_BAD_REQUEST)
        if new_status == 'completed':
            booking.completed_at = timezone.now()
        send_booking_notification.delay(booking.id, new_status)

    if changed:
        booking.save()
    return Response(BookingSerializer(booking).data)


@api_view(['GET'])
@permission_classes([AllowAny])
def track_booking(request):
    """Public endpoint — look up booking by booking_id or farmer phone. No auth required."""
    booking_id = request.GET.get('booking_id', '').strip()
    phone = request.GET.get('phone', '').strip()

    if not booking_id and not phone:
        return Response({'error': 'Provide booking_id or phone'}, status=status.HTTP_400_BAD_REQUEST)

    if booking_id:
        qs = Booking.objects.filter(booking_id__iexact=booking_id)
    else:
        qs = Booking.objects.filter(farmer__phone=phone).order_by('-created_at')

    if not qs.exists():
        return Response({'error': 'No bookings found'}, status=status.HTTP_404_NOT_FOUND)

    def fmt(b):
        return {
            'booking_id': b.booking_id,
            'service': b.service.replace('_', ' ').title(),
            'crop': b.crop,
            'area_acres': str(b.area_acres),
            'scheduled_date': str(b.scheduled_date),
            'scheduled_time': b.scheduled_time,
            'location_address': b.location_address,
            'status': b.status,
            'amount': str(b.amount),
            'farmer_name': b.farmer.get_full_name() if b.farmer else '',
            'operator_name': b.operator.get_full_name() if b.operator else None,
            'operator_phone': b.operator.phone if b.operator else None,
            'created_at': b.created_at.strftime('%d %b %Y'),
        }

    if booking_id:
        return Response(fmt(qs.first()))
    return Response([fmt(b) for b in qs[:10]])


@api_view(['GET'])
@permission_classes([AllowAny])
def crops_list(request):
    """Return available crops from database"""
    from .models import Crop
    crops = list(Crop.objects.filter(is_active=True).values_list('name', flat=True))
    if not crops:
        crops = ['Paddy', 'Cotton', 'Maize', 'Sugarcane', 'Groundnut', 'Rice', 'Wheat', 'Soybean', 'Chilli', 'Turmeric']
    return Response({'crops': crops})


@api_view(['GET'])
@permission_classes([AllowAny])
def service_info(request):
    """Return service details and pricing"""
    service = request.GET.get('service', '')
    
    services_data = {
        'droneSpraying': {'description': 'Efficient aerial spraying using advanced drones', 'priceRange': '₹500 - ₹800 per acre', 'features': ['Covers up to 10 acres/hour', 'Uniform spray distribution', 'GPS-guided precision']},
        'tractorRental': {'description': 'Rent tractors for ploughing and transportation', 'priceRange': '₹500 - ₹800 per hour', 'features': ['Multiple HP options', 'Experienced operators', 'All attachments available']},
        'rotavator': {'description': 'Rotavator service for soil preparation', 'priceRange': '₹400 - ₹600 per acre', 'features': ['Deep soil mixing', 'Weed incorporation', 'Seedbed preparation']},
        'harvester': {'description': 'Combine harvester for efficient crop harvesting', 'priceRange': '₹800 - ₹1200 per acre', 'features': ['Multi-crop support', 'Minimal grain loss', 'Fast harvesting']},
        'seedDrill': {'description': 'Precision seed drilling for uniform sowing', 'priceRange': '₹300 - ₹500 per acre', 'features': ['Uniform seed placement', 'Adjustable row spacing', 'Depth control']},
        'waterTanker': {'description': 'Water tanker service for irrigation', 'priceRange': '₹500 - ₹1000 per trip', 'features': ['5000-10000 litre capacity', 'Quick delivery', 'Flexible scheduling']},
        'cultivator': {'description': 'Cultivator service for secondary tillage', 'priceRange': '₹350 - ₹550 per acre', 'features': ['Inter-row cultivation', 'Weed removal', 'Soil aeration']},
        'fertilizerSpraying': {'description': 'Professional fertilizer spraying service', 'priceRange': '₹400 - ₹700 per acre', 'features': ['Uniform application', 'Dosage control', 'Trained operators']},
    }
    
    data = services_data.get(service, {})
    return Response(data)



@api_view(['GET'])
@permission_classes([IsAuthenticated])
def check_operators(request):
    import math, re
    service = request.GET.get('service', '')
    district = request.GET.get('district', request.user.district or '')
    lat = request.GET.get('lat')
    lng = request.GET.get('lng')
    if not service:
        return Response({'error': 'service is required'}, status=400)
    # Handle both camelCase (droneSpraying) and snake_case (drone_spraying)
    if '_' in service:
        service_snake = service.lower()
    else:
        service_snake = re.sub(r'([A-Z])', r'_\1', service).lower().lstrip('_')
    operators = User.objects.filter(role='operator', is_active=True, is_on_duty=True)
    matching = [op for op in operators if service_snake in (op.services or [])]
    if district:
        district_match = [op for op in matching if op.district and op.district.lower() == district.lower()]
        if district_match:
            matching = district_match
    if lat and lng and matching:
        lat1, lng1 = float(lat), float(lng)
        def haversine(lat2, lon2):
            R = 6371
            dlat = math.radians(float(lat2) - lat1)
            dlon = math.radians(float(lon2) - lng1)
            a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(float(lat2))) * math.sin(dlon/2)**2
            return R * 2 * math.asin(math.sqrt(a))
        nearby = [op for op in matching if op.location_lat and op.location_lng and haversine(op.location_lat, op.location_lng) <= 30]
        if nearby:
            matching = nearby
    return Response({'available': len(matching) > 0, 'count': len(matching), 'service': service_snake, 'district': district})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def accept_booking(request):
    """Operator/lead partner accepts a pending booking"""
    import redis
    from django.conf import settings as s

    booking_id = request.data.get('booking_id')

    if request.user.role not in ('operator', 'dealer'):
        return Response({'error': 'Only operators or lead partners can accept bookings'}, status=status.HTTP_403_FORBIDDEN)

    booking = Booking.objects.filter(booking_id=booking_id, status='pending').first()
    if not booking:
        return Response({'error': 'Booking not available or already taken'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        r = redis.from_url(s.REDIS_URL)
        notified = r.get(f'booking:{booking_id}:notified')
        if notified:
            notified_ids = notified.decode().split(',')
            if str(request.user.id) not in notified_ids:
                return Response({'error': 'This booking was not offered to you'}, status=status.HTTP_403_FORBIDDEN)
        r.delete(f'booking:{booking_id}:notified')
    except Exception:
        pass

    booking.operator = request.user
    booking.status = 'confirmed'
    if booking.dealer:
        from .models import CommissionRule
        rate = CommissionRule.get_rate(booking.service, booking.farmer.district or '')
        booking.commission_amount = round(float(booking.amount) * rate / 100, 2)
    booking.save()

    from notifications.tasks import send_booking_notification
    send_booking_notification.delay(booking.id, 'operator_assigned')

    return Response({
        'status': 'accepted',
        'booking_id': booking.booking_id,
        'amount': booking.amount,
        'message': 'Booking accepted',
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def set_booking_price(request):
    """Admin/manager sets price on a booking — anytime or after receiving it"""
    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    booking_id = request.data.get('booking_id')
    price = request.data.get('price')

    if not price:
        return Response({'error': 'price is required'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        price = float(price)
        if price <= 0:
            raise ValueError
    except (ValueError, TypeError):
        return Response({'error': 'price must be a positive number'}, status=status.HTTP_400_BAD_REQUEST)

    booking = Booking.objects.filter(booking_id=booking_id).first()
    if not booking:
        return Response({'error': 'Booking not found'}, status=status.HTTP_404_NOT_FOUND)

    booking.amount = price
    if booking.dealer:
        from .models import CommissionRule
        rate = CommissionRule.get_rate(booking.service, booking.farmer.district or '')
        booking.commission_amount = round(price * rate / 100, 2)
    booking.save()

    return Response({'status': 'updated', 'booking_id': booking_id, 'amount': price})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def reject_booking(request):
    """Operator rejects/skips a booking"""
    booking_id = request.data.get('booking_id')
    return Response({'status': 'rejected', 'booking_id': booking_id})


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def commission_rules(request):
    """Admin manages commission rules per service/district"""
    from .models import CommissionRule
    if request.user.role not in ('manager', 'admin'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        rules = CommissionRule.objects.all()
        return Response([{
            'id': r.id,
            'service': r.service,
            'district': r.district,
            'commission_percent': float(r.commission_percent),
            'updated_at': r.updated_at.strftime('%d %b %Y'),
        } for r in rules])

    if request.method == 'POST':
        svc = request.data.get('service', '')
        district = request.data.get('district', '')
        percent = request.data.get('commission_percent')
        if percent is None:
            return Response({'error': 'commission_percent required'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            percent = float(percent)
            if not (0 <= percent <= 100):
                raise ValueError
        except (ValueError, TypeError):
            return Response({'error': 'commission_percent must be 0-100'}, status=status.HTTP_400_BAD_REQUEST)
        rule, _ = CommissionRule.objects.update_or_create(
            service=svc, district=district,
            defaults={'commission_percent': percent}
        )
        return Response({'id': rule.id, 'service': rule.service, 'district': rule.district, 'commission_percent': float(rule.commission_percent)}, status=status.HTTP_201_CREATED)

    if request.method == 'DELETE':
        rule_id = request.data.get('id')
        CommissionRule.objects.filter(id=rule_id).delete()
        return Response({'status': 'deleted'})


    """Operator rejects/skips a booking"""
    booking_id = request.data.get('booking_id')
    # Just acknowledge - booking stays pending for others
    return Response({'status': 'rejected', 'booking_id': booking_id})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def update_operator_location(request):
    """Operator updates their live location"""
    lat = request.data.get('lat')
    lng = request.data.get('lng')
    if lat and lng:
        request.user.location_lat = lat
        request.user.location_lng = lng
        request.user.save()
    return Response({'status': 'ok'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dealer_stats(request):
    """Dealer dashboard stats"""
    from django.db.models import Sum, Count
    user = request.user
    bookings = Booking.objects.filter(dealer=user)
    total = bookings.count()
    completed = bookings.filter(status='completed').count()
    revenue = bookings.filter(status='completed').aggregate(s=Sum('amount'))['s'] or 0
    pending = bookings.filter(status__in=['pending', 'confirmed']).count()
    return Response({
        'total_bookings': total,
        'completed': completed,
        'pending': pending,
        'revenue': float(revenue),
    })


# ─── Phase 11 — Overlap Prevention Helper ────────────────────────────────────

def _check_machine_overlap(machine_id, rental_start, rental_end, exclude_booking_id=None):
    """
    Returns True if the machine has an accepted booking overlapping [rental_start, rental_end).
    Uses select_for_update to prevent race conditions — must be called inside transaction.atomic().
    Overlapping condition: existing.rental_start < rental_end AND existing.rental_end > rental_start
    """
    from .models import Booking
    qs = Booking.objects.select_for_update().filter(
        machine_id=machine_id,
        status__in=['confirmed', 'operator_assigned', 'on_the_way', 'in_progress'],
        rental_start__isnull=False,
        rental_end__isnull=False,
        rental_start__lt=rental_end,
        rental_end__gt=rental_start,
    )
    if exclude_booking_id:
        qs = qs.exclude(booking_id=exclude_booking_id)
    return qs.exists()


# ─── Phase 11 — Machine Marketplace (Farmer-facing) ──────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def machine_marketplace(request):
    """
    Farmer-facing machine discovery.
    Filters: machine_type, district, state, date (checks blocked dates + accepted bookings).
    Returns paginated list of available machines with operator info.
    """
    from accounts.models import Machine, MachineBlockedDate
    from accounts.serializers import MachineSerializer
    from django.db.models import Q

    qs = Machine.objects.filter(
        is_active=True,
        availability_status='available',
        operator__is_verified=True,
    ).select_related('operator').prefetch_related('photos')

    machine_type = request.query_params.get('machine_type', '').strip()
    district = request.query_params.get('district', '').strip()
    state = request.query_params.get('state', '').strip()
    date_str = request.query_params.get('date', '').strip()

    if machine_type:
        qs = qs.filter(machine_type=machine_type)
    if district:
        qs = qs.filter(operating_district__iexact=district)
    elif request.user.district:
        qs = qs.filter(operating_district__iexact=request.user.district)
    if state:
        qs = qs.filter(operating_state__iexact=state)

    # Filter out machines blocked on the requested date
    if date_str:
        try:
            from datetime import date as date_cls
            check_date = date_cls.fromisoformat(date_str)
            blocked_machine_ids = MachineBlockedDate.objects.filter(
                blocked_date=check_date
            ).values_list('machine_id', flat=True)
            # Also exclude machines with accepted bookings on that date
            booked_machine_ids = Booking.objects.filter(
                status__in=['confirmed', 'operator_assigned', 'on_the_way', 'in_progress'],
                scheduled_date=check_date,
            ).exclude(machine__isnull=True).values_list('machine_id', flat=True)
            qs = qs.exclude(id__in=list(blocked_machine_ids) + list(booked_machine_ids))
        except ValueError:
            pass

    # Pagination
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = 20
    page = paginator.paginate_queryset(qs, request)
    serializer = MachineSerializer(page, many=True)
    return paginator.get_paginated_response(serializer.data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def machine_detail(request, machine_id):
    """Machine detail view — any authenticated user."""
    from accounts.models import Machine
    from accounts.serializers import MachineSerializer
    try:
        machine = Machine.objects.select_related('operator').prefetch_related('photos', 'blocked_dates').get(
            id=machine_id, is_active=True
        )
    except Machine.DoesNotExist:
        return Response({'error': 'Machine not found'}, status=status.HTTP_404_NOT_FOUND)
    data = MachineSerializer(machine).data
    # Add upcoming bookings count (public info only)
    data['upcoming_bookings'] = Booking.objects.filter(
        machine=machine,
        status__in=['confirmed', 'operator_assigned', 'on_the_way', 'in_progress'],
    ).count()
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def machine_availability(request, machine_id):
    """
    Return blocked dates and accepted booking dates for a machine.
    Used by farmer to check availability before booking.
    """
    from accounts.models import Machine, MachineBlockedDate
    try:
        machine = Machine.objects.get(id=machine_id, is_active=True)
    except Machine.DoesNotExist:
        return Response({'error': 'Machine not found'}, status=status.HTTP_404_NOT_FOUND)

    blocked = list(
        MachineBlockedDate.objects.filter(machine=machine).values_list('blocked_date', flat=True)
    )
    booked_dates = list(
        Booking.objects.filter(
            machine=machine,
            status__in=['confirmed', 'operator_assigned', 'on_the_way', 'in_progress'],
        ).values_list('scheduled_date', flat=True)
    )
    return Response({
        'machine_id': machine_id,
        'availability_status': machine.availability_status,
        'blocked_dates': [str(d) for d in blocked],
        'booked_dates': [str(d) for d in booked_dates],
    })


# ─── Phase 11 — Machine Management (Operator-facing) ─────────────────────────

@api_view(['GET', 'POST', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def operator_machines(request, machine_id=None):
    """
    Operator manages their own machines.
    GET    — list own machines (or single if machine_id given)
    POST   — register new machine (operator must be verified)
    PATCH  — update own machine
    DELETE — deactivate own machine
    """
    from accounts.models import Machine
    from accounts.serializers import MachineSerializer

    if request.method == 'GET':
        if machine_id:
            try:
                machine = Machine.objects.prefetch_related('photos', 'blocked_dates').get(
                    id=machine_id, operator=request.user
                )
            except Machine.DoesNotExist:
                return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
            return Response(MachineSerializer(machine).data)

        # Admin/manager can view any operator's machines
        target_id = request.query_params.get('operator_id')
        if target_id and request.user.role in ('manager', 'admin'):
            qs = Machine.objects.filter(operator_id=target_id).prefetch_related('photos')
        else:
            qs = Machine.objects.filter(operator=request.user).prefetch_related('photos')
        return Response(MachineSerializer(qs, many=True).data)

    if request.method == 'POST':
        if request.user.role != 'operator':
            return Response({'error': 'Only operators can register machines'}, status=status.HTTP_403_FORBIDDEN)
        if not request.user.is_verified:
            return Response(
                {'error': 'Your account must be KYC-verified before registering machines'},
                status=status.HTTP_403_FORBIDDEN
            )
        machine_type = request.data.get('machine_type', '')
        valid_types = [c[0] for c in Machine.MACHINE_TYPE_CHOICES]
        if machine_type not in valid_types:
            return Response({'error': f'machine_type must be one of: {valid_types}'}, status=status.HTTP_400_BAD_REQUEST)

        machine = Machine.objects.create(
            operator=request.user,
            machine_type=machine_type,
            brand=request.data.get('brand', ''),
            model_name=request.data.get('model_name', ''),
            registration_number=request.data.get('registration_number', ''),
            description=request.data.get('description', ''),
            specifications=request.data.get('specifications', ''),
            manufacturing_year=request.data.get('manufacturing_year') or None,
            rental_price=request.data.get('rental_price') or None,
            pricing_unit=request.data.get('pricing_unit', 'per_acre'),
            operating_state=request.data.get('operating_state', request.user.state or ''),
            operating_district=request.data.get('operating_district', request.user.district or ''),
        )
        return Response(MachineSerializer(machine).data, status=status.HTTP_201_CREATED)

    if request.method == 'PATCH':
        if not machine_id:
            machine_id = request.data.get('id')
        try:
            machine = Machine.objects.get(id=machine_id, operator=request.user)
        except Machine.DoesNotExist:
            return Response({'error': 'Not found or not your machine'}, status=status.HTTP_404_NOT_FOUND)

        updatable = [
            'brand', 'model_name', 'registration_number', 'description',
            'specifications', 'manufacturing_year', 'rental_price', 'pricing_unit',
            'operating_state', 'operating_district', 'availability_status', 'is_active',
        ]
        for field in updatable:
            if field in request.data:
                setattr(machine, field, request.data[field])
        machine.save()
        return Response(MachineSerializer(machine).data)

    if request.method == 'DELETE':
        if not machine_id:
            machine_id = request.data.get('id')
        try:
            machine = Machine.objects.get(id=machine_id, operator=request.user)
        except Machine.DoesNotExist:
            return Response({'error': 'Not found or not your machine'}, status=status.HTTP_404_NOT_FOUND)
        machine.is_active = False
        machine.save(update_fields=['is_active', 'updated_at'])
        return Response({'status': 'deactivated'})


@api_view(['POST', 'DELETE'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def machine_photos(request, machine_id):
    """Upload or delete machine photos. Operator owns the machine."""
    from accounts.models import Machine, MachinePhoto
    from payments.file_validators import validate_image_upload

    try:
        machine = Machine.objects.get(id=machine_id, operator=request.user)
    except Machine.DoesNotExist:
        return Response({'error': 'Not found or not your machine'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'POST':
        photo_file = request.FILES.get('photo')
        if not photo_file:
            return Response({'error': 'photo file is required'}, status=status.HTTP_400_BAD_REQUEST)
        err = validate_image_upload(photo_file)
        if err:
            return err
        is_primary = request.data.get('is_primary', 'false').lower() == 'true'
        if is_primary:
            MachinePhoto.objects.filter(machine=machine).update(is_primary=False)
        photo = MachinePhoto.objects.create(
            machine=machine,
            photo=photo_file,
            caption=request.data.get('caption', ''),
            is_primary=is_primary,
        )
        return Response({'id': photo.id, 'is_primary': photo.is_primary}, status=status.HTTP_201_CREATED)

    # DELETE
    photo_id = request.data.get('photo_id')
    MachinePhoto.objects.filter(id=photo_id, machine=machine).delete()
    return Response({'status': 'deleted'})


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def machine_blocked_dates(request, machine_id):
    """Operator manages blocked dates for their machine."""
    from accounts.models import Machine, MachineBlockedDate

    try:
        machine = Machine.objects.get(id=machine_id, operator=request.user)
    except Machine.DoesNotExist:
        return Response({'error': 'Not found or not your machine'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        dates = MachineBlockedDate.objects.filter(machine=machine).values('id', 'blocked_date', 'reason')
        return Response(list(dates))

    if request.method == 'POST':
        blocked_date = request.data.get('blocked_date')
        if not blocked_date:
            return Response({'error': 'blocked_date (YYYY-MM-DD) is required'}, status=status.HTTP_400_BAD_REQUEST)
        bd, created = MachineBlockedDate.objects.get_or_create(
            machine=machine, blocked_date=blocked_date,
            defaults={'reason': request.data.get('reason', '')}
        )
        return Response({'id': bd.id, 'blocked_date': str(bd.blocked_date), 'created': created},
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    # DELETE
    blocked_date = request.data.get('blocked_date')
    MachineBlockedDate.objects.filter(machine=machine, blocked_date=blocked_date).delete()
    return Response({'status': 'unblocked'})


# ─── Phase 11 — Booking with Overlap Prevention ───────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_machine_booking(request):
    """
    Create a booking for a specific machine with overlap prevention.
    Validates:
      - Machine exists and is active
      - Machine operator is verified
      - Date is not blocked
      - No overlapping accepted bookings (select_for_update)
    """
    from accounts.models import Machine, MachineBlockedDate
    from django.db import transaction as db_transaction

    machine_id = request.data.get('machine_id')
    if not machine_id:
        return Response({'error': 'machine_id is required'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        machine = Machine.objects.select_related('operator').get(id=machine_id, is_active=True)
    except Machine.DoesNotExist:
        return Response({'error': 'Machine not found or unavailable'}, status=status.HTTP_404_NOT_FOUND)

    if not machine.operator.is_verified:
        return Response({'error': 'Machine operator is not verified'}, status=status.HTTP_400_BAD_REQUEST)

    if machine.availability_status == 'unavailable':
        return Response({'error': 'Machine is currently unavailable'}, status=status.HTTP_400_BAD_REQUEST)

    scheduled_date = request.data.get('scheduled_date')
    if not scheduled_date:
        return Response({'error': 'scheduled_date is required'}, status=status.HTTP_400_BAD_REQUEST)

    # Check blocked dates
    if MachineBlockedDate.objects.filter(machine=machine, blocked_date=scheduled_date).exists():
        return Response({'error': 'Machine is not available on this date'}, status=status.HTTP_400_BAD_REQUEST)

    # Parse rental period for overlap check
    rental_start_str = request.data.get('rental_start')
    rental_end_str = request.data.get('rental_end')
    rental_start = None
    rental_end = None

    if rental_start_str and rental_end_str:
        from django.utils.dateparse import parse_datetime
        rental_start = parse_datetime(rental_start_str)
        rental_end = parse_datetime(rental_end_str)
        if not rental_start or not rental_end:
            return Response({'error': 'rental_start and rental_end must be ISO datetime strings'}, status=status.HTTP_400_BAD_REQUEST)
        if rental_end <= rental_start:
            return Response({'error': 'rental_end must be after rental_start'}, status=status.HTTP_400_BAD_REQUEST)

    service = request.data.get('service', '')
    valid_services = [c[0] for c in Booking.SERVICE_CHOICES]
    if service not in valid_services:
        return Response({'error': f'service must be one of: {valid_services}'}, status=status.HTTP_400_BAD_REQUEST)

    required = ['crop', 'area_acres', 'scheduled_time', 'location_address']
    missing = [f for f in required if not request.data.get(f)]
    if missing:
        return Response({'error': f'Missing fields: {missing}'}, status=status.HTTP_400_BAD_REQUEST)

    with db_transaction.atomic():
        # Overlap check with row-level lock
        if rental_start and rental_end:
            if _check_machine_overlap(machine_id, rental_start, rental_end):
                return Response(
                    {'error': 'Machine is already booked for this time period'},
                    status=status.HTTP_409_CONFLICT
                )

        # Compute amount from machine rental price or service pricing
        from .models import ServicePricing
        DEFAULT_PRICING = {
            'drone_spraying': 600, 'tractor_rental': 700, 'rotavator': 500,
            'harvester': 1000, 'seed_drill': 400, 'water_tanker': 800,
            'cultivator': 450, 'fertilizer_spraying': 550,
        }
        if machine.rental_price:
            price_per_unit = float(machine.rental_price)
        else:
            db_prices = {p.service: float(p.price_per_acre) for p in ServicePricing.objects.all()}
            price_per_unit = db_prices.get(service, DEFAULT_PRICING.get(service, 0))

        area = float(request.data.get('area_acres', 1))
        amount = round(price_per_unit * area, 2)

        booking = Booking.objects.create(
            farmer=request.user,
            machine=machine,
            operator=machine.operator,
            service=service,
            crop=request.data['crop'],
            area_acres=area,
            scheduled_date=scheduled_date,
            scheduled_time=request.data['scheduled_time'],
            location_address=request.data['location_address'],
            location_lat=request.data.get('location_lat') or None,
            location_lng=request.data.get('location_lng') or None,
            spray_type=request.data.get('spray_type', ''),
            rental_start=rental_start,
            rental_end=rental_end,
            status='pending',
            amount=amount,
        )

    from notifications.tasks import send_booking_notification
    send_booking_notification.delay(booking.id, 'booking_confirmed')
    from bookings.serializers import BookingSerializer
    return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def accept_machine_booking(request):
    """
    Operator accepts a machine booking with overlap re-validation.
    Uses select_for_update to prevent race conditions.
    """
    from django.db import transaction as db_transaction

    booking_id = request.data.get('booking_id')
    if request.user.role != 'operator':
        return Response({'error': 'Only operators can accept bookings'}, status=status.HTTP_403_FORBIDDEN)

    with db_transaction.atomic():
        try:
            booking = Booking.objects.select_for_update().get(
                booking_id=booking_id, operator=request.user, status='pending'
            )
        except Booking.DoesNotExist:
            return Response({'error': 'Booking not found or not available'}, status=status.HTTP_404_NOT_FOUND)

        # Re-validate overlap at accept time
        if booking.machine_id and booking.rental_start and booking.rental_end:
            if _check_machine_overlap(
                booking.machine_id, booking.rental_start, booking.rental_end,
                exclude_booking_id=booking.booking_id
            ):
                return Response(
                    {'error': 'Machine is already booked for this time period'},
                    status=status.HTTP_409_CONFLICT
                )

        booking.status = 'confirmed'
        if booking.dealer:
            from .models import CommissionRule
            rate = CommissionRule.get_rate(booking.service, booking.farmer.district or '')
            booking.commission_amount = round(float(booking.amount) * rate / 100, 2)
        booking.save()

    from notifications.tasks import send_booking_notification
    send_booking_notification.delay(booking.id, 'operator_assigned')
    return Response({'status': 'accepted', 'booking_id': booking.booking_id})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def confirm_handover(request):
    """
    Operator confirms machine handover to farmer.
    Transitions: confirmed/operator_assigned → on_the_way or in_progress.
    """
    booking_id = request.data.get('booking_id')
    if request.user.role != 'operator':
        return Response({'error': 'Only operators can confirm handover'}, status=status.HTTP_403_FORBIDDEN)

    booking = Booking.objects.filter(
        booking_id=booking_id, operator=request.user,
        status__in=['confirmed', 'operator_assigned', 'on_the_way']
    ).first()
    if not booking:
        return Response({'error': 'Booking not found or not in correct status'}, status=status.HTTP_404_NOT_FOUND)

    booking.handover_at = timezone.now()
    booking.handover_by = request.user
    booking.status = 'in_progress'
    booking.operator_notes = request.data.get('notes', booking.operator_notes)
    booking.save(update_fields=['handover_at', 'handover_by', 'status', 'operator_notes', 'updated_at'])

    from notifications.tasks import send_booking_notification
    send_booking_notification.delay(booking.id, 'in_progress')
    return Response({'status': 'handover_confirmed', 'handover_at': booking.handover_at.isoformat()})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def confirm_return(request):
    """
    Operator confirms machine return / service completion.
    Transitions: in_progress → completed.
    Releases machine availability.
    """
    booking_id = request.data.get('booking_id')
    if request.user.role != 'operator':
        return Response({'error': 'Only operators can confirm return'}, status=status.HTTP_403_FORBIDDEN)

    booking = Booking.objects.filter(
        booking_id=booking_id, operator=request.user, status='in_progress'
    ).first()
    if not booking:
        return Response({'error': 'Booking not found or not in_progress'}, status=status.HTTP_404_NOT_FOUND)

    booking.returned_at = timezone.now()
    booking.completed_at = timezone.now()
    booking.status = 'completed'
    booking.operator_notes = request.data.get('notes', booking.operator_notes)
    booking.save(update_fields=['returned_at', 'completed_at', 'status', 'operator_notes', 'updated_at'])

    # Release machine availability
    if booking.machine:
        from accounts.models import Machine
        Machine.objects.filter(id=booking.machine_id, availability_status='booked').update(
            availability_status='available'
        )

    from notifications.tasks import send_booking_notification
    send_booking_notification.delay(booking.id, 'completed')
    return Response({'status': 'completed', 'returned_at': booking.returned_at.isoformat()})


# ─── Phase 11 — Admin Machine Management ─────────────────────────────────────

@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def admin_machines(request, machine_id=None):
    """Admin/manager: list all machines or update a specific machine."""
    from accounts.models import Machine
    from accounts.serializers import MachineSerializer

    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        qs = Machine.objects.select_related('operator').prefetch_related('photos').all()
        machine_type = request.query_params.get('machine_type', '')
        district = request.query_params.get('district', '')
        is_active = request.query_params.get('is_active', '')
        if machine_type:
            qs = qs.filter(machine_type=machine_type)
        if district:
            qs = qs.filter(operating_district__iexact=district)
        if is_active in ('true', 'false'):
            qs = qs.filter(is_active=is_active == 'true')
        if machine_id:
            try:
                machine = qs.get(id=machine_id)
                return Response(MachineSerializer(machine).data)
            except Machine.DoesNotExist:
                return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
        return Response(MachineSerializer(qs, many=True).data)

    # PATCH — activate/deactivate
    try:
        machine = Machine.objects.get(id=machine_id)
    except Machine.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    if 'is_active' in request.data:
        machine.is_active = request.data['is_active']
        machine.save(update_fields=['is_active', 'updated_at'])
    if 'availability_status' in request.data:
        machine.availability_status = request.data['availability_status']
        machine.save(update_fields=['availability_status', 'updated_at'])
    return Response(MachineSerializer(machine).data)
