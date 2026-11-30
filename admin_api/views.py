from django.db.models import Count, Sum, Q
from django.utils import timezone
from datetime import timedelta, date
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status


def _is_admin(user):
    return user.role == 'admin' or user.is_superuser


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_dashboard(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    from accounts.models import User, Machine
    from bookings.models import Booking
    from buyers.models import VillageCollectionOrder, BulkPurchaseOrder, BuyerProfile
    from fpo.models import FPOProfile, FPOInventoryLot
    from marketplace.models import ProduceListing, AgriculturalProduct
    from payments.models import Payment, FarmerPayable, CommissionPool, CommissionAllocation
    from accounts.registration import FarmerProfile, DealerProfile, OperatorProfile
    from notifications.models import Notification

    users = User.objects.all()
    total_users = users.count()
    farmers = users.filter(role='farmer').count()
    dealers = users.filter(role='dealer').count()
    fpos = users.filter(role='fpo').count()
    buyers_count = users.filter(role='buyer').count()
    operators = users.filter(role='operator').count()

    from accounts.registration import RegistrationStatus
    pending_regs = (
        FarmerProfile.objects.filter(status=RegistrationStatus.SUBMITTED).count() +
        DealerProfile.objects.filter(status=RegistrationStatus.SUBMITTED).count() +
        OperatorProfile.objects.filter(status=RegistrationStatus.SUBMITTED).count()
    )
    try:
        from fpo.models import FPOProfile as FP
        pending_regs += FP.objects.filter(status='submitted').count()
    except Exception:
        pass
    try:
        pending_regs += BuyerProfile.objects.filter(status='submitted').count()
    except Exception:
        pass

    from accounts.models import KYCDocument
    pending_kyc = KYCDocument.objects.filter(status='pending').values('user').distinct().count()

    from accounts.registration import RoleApplication
    pending_role_apps = RoleApplication.objects.filter(status=RegistrationStatus.SUBMITTED).count()

    active_listings = ProduceListing.objects.filter(status='active').count()
    total_collection_qty = VillageCollectionOrder.objects.filter(
        status__in=['collected', 'completed']
    ).aggregate(s=Sum('total_quantity'))['s'] or 0

    fpo_inventory = FPOInventoryLot.objects.filter(status='available').aggregate(
        s=Sum('available_quantity'))['s'] or 0

    active_bulk_orders = BulkPurchaseOrder.objects.filter(
        status__in=['reserved', 'fulfilling', 'partially_dispatched']).count()
    pending_orders = BulkPurchaseOrder.objects.filter(status='pending').count()
    completed_orders = BulkPurchaseOrder.objects.filter(status='delivered').count()

    machines = Machine.objects.filter(is_active=True).count()
    active_machine_bookings = Booking.objects.filter(
        machine__isnull=False, status__in=['confirmed', 'operator_assigned', 'in_progress']).count()

    pending_payments = Payment.objects.filter(status__in=['created', 'pending']).count()
    completed_payments = Payment.objects.filter(status='paid').count()
    total_revenue = Payment.objects.filter(status='paid').aggregate(s=Sum('amount'))['s'] or 0

    funded_pools = CommissionPool.objects.filter(status='approved').count()
    pending_allocations = CommissionAllocation.objects.filter(status='pending').count()

    return Response({
        'users': {
            'total': total_users, 'farmers': farmers, 'dealers': dealers,
            'fpos': fpos, 'buyers': buyers_count, 'operators': operators,
        },
        'pending': {
            'registrations': pending_regs, 'kyc': pending_kyc,
            'role_applications': pending_role_apps,
        },
        'marketplace': {
            'active_listings': active_listings,
            'collection_quantity_kg': float(total_collection_qty),
            'fpo_inventory_kg': float(fpo_inventory),
        },
        'orders': {
            'active': active_bulk_orders, 'pending': pending_orders, 'completed': completed_orders,
        },
        'machinery': {
            'total_machines': machines, 'active_bookings': active_machine_bookings,
        },
        'payments': {
            'pending': pending_payments, 'completed': completed_payments,
            'total_revenue': float(total_revenue),
        },
        'commissions': {
            'funded_pools': funded_pools, 'pending_allocations': pending_allocations,
        },
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_dashboard_trends(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)

    from accounts.models import User
    from bookings.models import Booking
    from payments.models import Payment
    from buyers.models import VillageCollectionOrder

    days = int(request.GET.get('days', 30))
    since = timezone.now() - timedelta(days=days)

    user_trend = []
    booking_trend = []
    payment_trend = []
    collection_trend = []

    for i in range(min(days, 30)):
        day = (timezone.now() - timedelta(days=days - 1 - i)).date()
        day_start = timezone.datetime.combine(day, timezone.datetime.min.time(), tzinfo=timezone.get_current_timezone())
        day_end = day_start + timedelta(days=1)
        user_trend.append({
            'date': day.isoformat(),
            'count': User.objects.filter(created_at__gte=day_start, created_at__lt=day_end).count()
        })
        booking_trend.append({
            'date': day.isoformat(),
            'count': Booking.objects.filter(created_at__gte=day_start, created_at__lt=day_end).count()
        })
        rev = Payment.objects.filter(
            status='paid', created_at__gte=day_start, created_at__lt=day_end
        ).aggregate(s=Sum('amount'))['s'] or 0
        payment_trend.append({'date': day.isoformat(), 'amount': float(rev)})
        coll = VillageCollectionOrder.objects.filter(
            created_at__gte=day_start, created_at__lt=day_end
        ).aggregate(s=Sum('total_quantity'))['s'] or 0
        collection_trend.append({'date': day.isoformat(), 'quantity': float(coll)})

    from accounts.models import User as U
    role_dist = list(U.objects.values('role').annotate(count=Count('id')).order_by('-count'))

    from accounts.models import User as U2
    geo_dist = list(
        U2.objects.filter(district__isnull=False).exclude(district='')
        .values('district', 'state').annotate(count=Count('id')).order_by('-count')[:20]
    )

    return Response({
        'user_registrations': user_trend,
        'bookings': booking_trend,
        'payments': payment_trend,
        'collections': collection_trend,
        'role_distribution': role_dist,
        'geographic_distribution': geo_dist,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_users(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from accounts.models import User
    qs = User.objects.all().order_by('-created_at')
    role = request.GET.get('role', '')
    search = request.GET.get('search', '')
    district = request.GET.get('district', '')
    is_active = request.GET.get('is_active', '')
    if role:
        qs = qs.filter(role=role)
    if search:
        qs = qs.filter(
            Q(first_name__icontains=search) | Q(last_name__icontains=search) |
            Q(phone__icontains=search) | Q(email__icontains=search)
        )
    if district:
        qs = qs.filter(district__iexact=district)
    if is_active in ('true', 'false'):
        qs = qs.filter(is_active=(is_active == 'true'))
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': u.id, 'first_name': u.first_name, 'last_name': u.last_name,
        'phone': u.phone, 'email': u.email, 'role': u.role,
        'district': u.district, 'state': u.state,
        'is_active': u.is_active, 'is_verified': u.is_verified,
        'created_at': u.created_at.isoformat() if u.created_at else None,
    } for u in page]
    return paginator.get_paginated_response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_user_detail(request, user_id):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from accounts.models import User, KYCDocument
    from payments.models import UserRole, Payment
    from bookings.models import Booking
    try:
        u = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    roles = list(UserRole.objects.filter(user=u).values('role', 'status', 'is_active', 'assigned_at'))
    docs = list(KYCDocument.objects.filter(user=u).values('doc_type', 'status', 'uploaded_at'))
    bookings_count = Booking.objects.filter(farmer=u).count()
    payments_total = Payment.objects.filter(user=u, status='paid').aggregate(s=Sum('amount'))['s'] or 0
    return Response({
        'id': u.id, 'first_name': u.first_name, 'last_name': u.last_name,
        'phone': u.phone, 'email': u.email, 'role': u.role,
        'district': u.district, 'state': u.state,
        'is_active': u.is_active, 'is_verified': u.is_verified,
        'is_on_duty': u.is_on_duty, 'services': u.services,
        'created_at': u.created_at.isoformat() if u.created_at else None,
        'roles': roles, 'kyc_documents': docs,
        'bookings_count': bookings_count,
        'total_payments': float(payments_total),
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_toggle_user_active(request, user_id):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from accounts.models import User
    try:
        u = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    u.is_active = not u.is_active
    u.save(update_fields=['is_active'])
    _log_audit(request.user, 'user_toggle_active', 'user', user_id,
               {'is_active': not u.is_active}, {'is_active': u.is_active})
    return Response({'is_active': u.is_active})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_collections(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from buyers.models import VillageCollectionOrder
    qs = VillageCollectionOrder.objects.select_related(
        'dealer', 'village', 'crop_variety'
    ).prefetch_related('items').order_by('-created_at')
    status_f = request.GET.get('status', '')
    search = request.GET.get('search', '')
    if status_f:
        qs = qs.filter(status=status_f)
    if search:
        qs = qs.filter(
            Q(collection_reference__icontains=search) |
            Q(village__name__icontains=search) |
            Q(dealer__first_name__icontains=search) |
            Q(dealer__last_name__icontains=search)
        )
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': o.id,
        'collection_reference': o.collection_reference,
        'dealer': f"{o.dealer.first_name} {o.dealer.last_name}".strip() if o.dealer else '',
        'dealer_phone': o.dealer.phone if o.dealer else '',
        'village': o.village.name if o.village else '',
        'crop': o.crop_variety.name if o.crop_variety else '',
        'collection_date': o.collection_date.isoformat() if o.collection_date else None,
        'status': o.status,
        'total_quantity': float(o.total_quantity),
        'unit': o.unit,
        'items_count': o.items.count(),
        'created_at': o.created_at.isoformat(),
    } for o in page]
    return paginator.get_paginated_response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_produce_listings(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from marketplace.models import ProduceListing
    qs = ProduceListing.objects.select_related(
        'farmer', 'crop_variety__category', 'village'
    ).order_by('-created_at')
    status_f = request.GET.get('status', '')
    search = request.GET.get('search', '')
    if status_f:
        qs = qs.filter(status=status_f)
    if search:
        qs = qs.filter(
            Q(farmer__first_name__icontains=search) |
            Q(farmer__last_name__icontains=search) |
            Q(crop_variety__name__icontains=search) |
            Q(district__icontains=search)
        )
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': l.id,
        'farmer': f"{l.farmer.first_name} {l.farmer.last_name}".strip(),
        'farmer_phone': l.farmer.phone,
        'crop': l.crop_variety.name if l.crop_variety else '',
        'category': l.crop_variety.category.name if l.crop_variety and l.crop_variety.category else '',
        'available_quantity': float(l.available_quantity),
        'reserved_quantity': float(l.reserved_quantity),
        'unit': l.unit,
        'farmer_asking_price': float(l.farmer_asking_price),
        'grade': l.grade,
        'district': l.district,
        'state': l.state,
        'status': l.status,
        'created_at': l.created_at.isoformat(),
    } for l in page]
    return paginator.get_paginated_response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_input_products(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from marketplace.models import AgriculturalProduct
    qs = AgriculturalProduct.objects.select_related('seller', 'category').order_by('-created_at')
    status_f = request.GET.get('status', '')
    search = request.GET.get('search', '')
    if status_f:
        qs = qs.filter(status=status_f)
    if search:
        qs = qs.filter(
            Q(name__icontains=search) | Q(brand__icontains=search) |
            Q(seller__first_name__icontains=search) | Q(seller__last_name__icontains=search)
        )
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': p.id, 'name': p.name, 'brand': p.brand,
        'category': p.category.name if p.category else '',
        'seller': f"{p.seller.first_name} {p.seller.last_name}".strip(),
        'seller_phone': p.seller.phone,
        'price_per_unit': float(p.price_per_unit),
        'unit': p.unit, 'stock_quantity': float(p.stock_quantity),
        'district': p.district, 'state': p.state, 'status': p.status,
        'created_at': p.created_at.isoformat(),
    } for p in page]
    return paginator.get_paginated_response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_fpo_list(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from fpo.models import FPOProfile, FPOInventoryLot
    qs = FPOProfile.objects.select_related('contact_person').order_by('name')
    search = request.GET.get('search', '')
    status_f = request.GET.get('status', '')
    if search:
        qs = qs.filter(Q(name__icontains=search) | Q(district__icontains=search))
    if status_f:
        qs = qs.filter(status=status_f)
    data = []
    for f in qs:
        inv = FPOInventoryLot.objects.filter(fpo=f, status='available').aggregate(
            s=Sum('available_quantity'))['s'] or 0
        data.append({
            'id': f.id, 'name': f.name,
            'contact': f.contact_person.get_full_name() if f.contact_person else '',
            'phone': f.contact_person.phone if f.contact_person else '',
            'district': f.district, 'state': f.state,
            'org_type': f.org_type, 'status': f.status,
            'available_inventory_kg': float(inv),
            'created_at': f.created_at.isoformat(),
        })
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_notifications(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from notifications.models import Notification
    qs = Notification.objects.select_related('user').order_by('-created_at')
    notif_type = request.GET.get('type', '')
    search = request.GET.get('search', '')
    if notif_type:
        qs = qs.filter(type=notif_type)
    if search:
        qs = qs.filter(Q(title__icontains=search) | Q(user__phone__icontains=search))
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': n.id,
        'user': n.user.get_full_name() or n.user.phone,
        'user_phone': n.user.phone,
        'type': n.type, 'title': n.title, 'body': n.body,
        'is_read': n.is_read,
        'created_at': n.created_at.isoformat(),
    } for n in page]
    return paginator.get_paginated_response(data)


# ─── Audit Log (in-memory model using a simple DB table) ─────────────────────

def _log_audit(actor, action, entity_type, entity_id, old_value=None, new_value=None):
    try:
        from .models import AuditLog
        AuditLog.objects.create(
            actor=actor, action=action,
            entity_type=entity_type, entity_id=str(entity_id),
            old_value=old_value or {}, new_value=new_value or {},
        )
    except Exception:
        pass


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_audit_logs(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    try:
        from .models import AuditLog
        qs = AuditLog.objects.select_related('actor').order_by('-created_at')
        action_f = request.GET.get('action', '')
        entity_f = request.GET.get('entity_type', '')
        if action_f:
            qs = qs.filter(action=action_f)
        if entity_f:
            qs = qs.filter(entity_type=entity_f)
        from rest_framework.pagination import PageNumberPagination
        paginator = PageNumberPagination()
        paginator.page_size = int(request.GET.get('page_size', 50))
        page = paginator.paginate_queryset(qs, request)
        data = [{
            'id': l.id,
            'actor': l.actor.get_full_name() or l.actor.phone if l.actor else 'System',
            'action': l.action, 'entity_type': l.entity_type,
            'entity_id': l.entity_id,
            'old_value': l.old_value, 'new_value': l.new_value,
            'created_at': l.created_at.isoformat(),
        } for l in page]
        return paginator.get_paginated_response(data)
    except Exception:
        return Response({'results': [], 'count': 0})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def admin_settings(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    try:
        from .models import PlatformSetting
    except Exception:
        return Response({'error': 'Settings model not available'}, status=500)

    if request.method == 'GET':
        settings_qs = PlatformSetting.objects.all()
        data = {s.key: s.value for s in settings_qs}
        defaults = {
            'support_phone': '8886124318',
            'support_email': 'support@manakrishi.in',
            'dealer_commission_percent': '10',
            'platform_name': 'ManaKrishi',
            'max_booking_advance_days': '30',
        }
        defaults.update(data)
        return Response(defaults)

    for key, value in request.data.items():
        PlatformSetting.objects.update_or_create(key=key, defaults={'value': str(value)})
    _log_audit(request.user, 'settings_update', 'settings', 0, {}, dict(request.data))
    return Response({'status': 'updated'})


# ─── Module D — Agricultural Input Orders ────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_product_orders(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from marketplace.models import ProductOrder
    qs = ProductOrder.objects.select_related('buyer', 'seller').prefetch_related('items__product').order_by('-created_at')
    status_f = request.GET.get('status', '')
    search = request.GET.get('search', '')
    if status_f:
        qs = qs.filter(status=status_f)
    if search:
        qs = qs.filter(
            Q(order_id__icontains=search) |
            Q(buyer__first_name__icontains=search) | Q(buyer__last_name__icontains=search) |
            Q(buyer__phone__icontains=search) |
            Q(seller__first_name__icontains=search) | Q(seller__last_name__icontains=search)
        )
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': o.id,
        'order_id': o.order_id,
        'buyer': f"{o.buyer.first_name} {o.buyer.last_name}".strip(),
        'buyer_phone': o.buyer.phone,
        'seller': f"{o.seller.first_name} {o.seller.last_name}".strip(),
        'seller_phone': o.seller.phone,
        'status': o.status,
        'total_amount': float(o.total_amount),
        'items_count': o.items.count(),
        'items': [{
            'product': i.product.name,
            'quantity': float(i.quantity),
            'unit': i.product.unit,
            'unit_price': float(i.unit_price),
            'total_price': float(i.total_price),
        } for i in o.items.all()],
        'delivery_address': o.delivery_address,
        'created_at': o.created_at.isoformat(),
    } for o in page]
    return paginator.get_paginated_response(data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_toggle_product_status(request, product_id):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from marketplace.models import AgriculturalProduct
    try:
        product = AgriculturalProduct.objects.get(pk=product_id)
    except AgriculturalProduct.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    new_status = request.data.get('status')
    valid = [c[0] for c in AgriculturalProduct.STATUS_CHOICES]
    if new_status not in valid:
        return Response({'error': f'status must be one of {valid}'}, status=400)
    old_status = product.status
    product.status = new_status
    product.save(update_fields=['status', 'updated_at'])
    _log_audit(request.user, 'product_status_change', 'product', product_id,
               {'status': old_status}, {'status': new_status})
    return Response({'status': new_status})


# ─── Module F — Dealer Network ────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_dealer_network(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from buyers.models import DealerVillageMapping, DealerFarmerMapping, FarmerInvitation
    tab = request.GET.get('tab', 'village_mappings')
    search = request.GET.get('search', '')
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))

    if tab == 'farmer_mappings':
        qs = DealerFarmerMapping.objects.select_related('dealer', 'farmer', 'village').order_by('-mapped_at')
        if search:
            qs = qs.filter(
                Q(dealer__first_name__icontains=search) | Q(dealer__last_name__icontains=search) |
                Q(farmer__first_name__icontains=search) | Q(farmer__last_name__icontains=search) |
                Q(farmer__phone__icontains=search)
            )
        page = paginator.paginate_queryset(qs, request)
        data = [{
            'id': m.id,
            'dealer': f"{m.dealer.first_name} {m.dealer.last_name}".strip(),
            'dealer_phone': m.dealer.phone,
            'farmer': f"{m.farmer.first_name} {m.farmer.last_name}".strip(),
            'farmer_phone': m.farmer.phone,
            'village': m.village.name if m.village else '',
            'is_active': m.is_active,
            'mapped_at': m.mapped_at.isoformat(),
        } for m in page]
        return paginator.get_paginated_response(data)

    if tab == 'invitations':
        qs = FarmerInvitation.objects.select_related('dealer', 'village', 'farmer_user').order_by('-invited_at')
        if search:
            qs = qs.filter(
                Q(farmer_name__icontains=search) | Q(farmer_phone__icontains=search) |
                Q(dealer__first_name__icontains=search) | Q(dealer__last_name__icontains=search)
            )
        status_f = request.GET.get('status', '')
        if status_f:
            qs = qs.filter(status=status_f)
        page = paginator.paginate_queryset(qs, request)
        data = [{
            'id': i.id,
            'dealer': f"{i.dealer.first_name} {i.dealer.last_name}".strip(),
            'dealer_phone': i.dealer.phone,
            'farmer_name': i.farmer_name,
            'farmer_phone': i.farmer_phone,
            'village': i.village.name if i.village else '',
            'status': i.status,
            'farmer_registered': i.farmer_user_id is not None,
            'invited_at': i.invited_at.isoformat(),
        } for i in page]
        return paginator.get_paginated_response(data)

    # Default: village_mappings
    qs = DealerVillageMapping.objects.select_related(
        'dealer', 'village__mandal__district'
    ).order_by('-assigned_at')
    if search:
        qs = qs.filter(
            Q(dealer__first_name__icontains=search) | Q(dealer__last_name__icontains=search) |
            Q(village__name__icontains=search)
        )
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': m.id,
        'dealer': f"{m.dealer.first_name} {m.dealer.last_name}".strip(),
        'dealer_phone': m.dealer.phone,
        'village': m.village.name if m.village else '',
        'mandal': m.village.mandal.name if m.village and m.village.mandal else '',
        'district': m.village.mandal.district.name if m.village and m.village.mandal and m.village.mandal.district else '',
        'is_active': m.is_active,
        'assigned_at': m.assigned_at.isoformat(),
    } for m in page]
    return paginator.get_paginated_response(data)


# ─── Module G — Collection Detail ────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_collection_detail(request, collection_id):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from buyers.models import VillageCollectionOrder, VillageCollectionItem, CollectionStatusHistory
    try:
        order = VillageCollectionOrder.objects.select_related(
            'dealer', 'village', 'crop_variety'
        ).get(pk=collection_id)
    except VillageCollectionOrder.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)

    items = VillageCollectionItem.objects.filter(
        collection_order=order
    ).select_related('farmer', 'produce_listing__crop_variety').prefetch_related('weighing_records')

    history = CollectionStatusHistory.objects.filter(
        order=order
    ).select_related('changed_by').order_by('-changed_at')[:20]

    return Response({
        'id': order.id,
        'collection_reference': order.collection_reference,
        'dealer': f"{order.dealer.first_name} {order.dealer.last_name}".strip() if order.dealer else '',
        'dealer_phone': order.dealer.phone if order.dealer else '',
        'village': order.village.name if order.village else '',
        'crop': order.crop_variety.name if order.crop_variety else '',
        'collection_date': order.collection_date.isoformat() if order.collection_date else None,
        'status': order.status,
        'total_quantity': float(order.total_quantity),
        'unit': order.unit,
        'fpo_handover_submitted': order.fpo_handover_submitted,
        'created_at': order.created_at.isoformat(),
        'items': [{
            'id': item.id,
            'farmer': f"{item.farmer.first_name} {item.farmer.last_name}".strip(),
            'farmer_phone': item.farmer.phone,
            'listed_quantity': float(item.listed_quantity),
            'actual_collected_quantity': float(item.actual_collected_quantity),
            'final_accepted_quantity': float(item.final_accepted_quantity),
            'rejected_quantity': float(item.rejected_quantity),
            'unit': item.unit,
            'farmer_agreed_price': float(item.farmer_agreed_price),
            'payment_entitlement': float(item.payment_entitlement),
            'grade_observed': item.grade_observed,
            'status': item.status,
            'acknowledged_by_farmer': item.acknowledged_by_farmer,
            'weighing_records': [{
                'gross_weight': float(w.gross_weight),
                'tare_weight': float(w.tare_weight),
                'net_weight': float(w.net_weight),
                'weighed_at': w.weighed_at.isoformat(),
            } for w in item.weighing_records.all()],
        } for item in items],
        'status_history': [{
            'previous_status': h.previous_status,
            'new_status': h.new_status,
            'changed_by': h.changed_by.get_full_name() if h.changed_by else 'System',
            'reason': h.reason,
            'changed_at': h.changed_at.isoformat(),
        } for h in history],
    })


# ─── Module H — FPO Handover ──────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_fpo_handover(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from fpo.models import FPOCollection, FPOCollectionItem
    tab = request.GET.get('tab', 'collections')
    search = request.GET.get('search', '')
    status_f = request.GET.get('status', '')
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))

    if tab == 'items':
        qs = FPOCollectionItem.objects.select_related(
            'fpo_collection__fpo', 'farmer', 'produce_listing__crop_variety'
        ).order_by('-created_at')
        if search:
            qs = qs.filter(
                Q(farmer__first_name__icontains=search) | Q(farmer__last_name__icontains=search) |
                Q(farmer__phone__icontains=search) |
                Q(fpo_collection__fpo__name__icontains=search)
            )
        if status_f:
            qs = qs.filter(status=status_f)
        page = paginator.paginate_queryset(qs, request)
        data = [{
            'id': item.id,
            'fpo': item.fpo_collection.fpo.name if item.fpo_collection else '',
            'farmer': f"{item.farmer.first_name} {item.farmer.last_name}".strip(),
            'farmer_phone': item.farmer.phone,
            'crop': item.produce_listing.crop_variety.name if item.produce_listing and item.produce_listing.crop_variety else '',
            'listed_quantity': float(item.listed_quantity),
            'fpo_received_quantity': float(item.fpo_received_quantity),
            'fpo_accepted_quantity': float(item.fpo_accepted_quantity),
            'fpo_rejected_quantity': float(item.fpo_rejected_quantity),
            'unit': item.unit,
            'farmer_agreed_price': float(item.farmer_agreed_price),
            'grade_observed': item.grade_observed,
            'status': item.status,
            'stock_generated': item.stock_generated,
            'created_at': item.created_at.isoformat(),
        } for item in page]
        return paginator.get_paginated_response(data)

    # Default: collections
    qs = FPOCollection.objects.select_related('fpo', 'crop_variety').order_by('-created_at')
    if search:
        qs = qs.filter(
            Q(fpo__name__icontains=search) | Q(crop_variety__name__icontains=search)
        )
    if status_f:
        qs = qs.filter(status=status_f)
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': c.id,
        'fpo': c.fpo.name,
        'fpo_district': c.fpo.district,
        'crop': c.crop_variety.name if c.crop_variety else '',
        'collection_date': c.collection_date.isoformat() if c.collection_date else None,
        'status': c.status,
        'total_quantity': float(c.total_quantity),
        'unit': c.unit,
        'receipt_finalized': c.receipt_finalized,
        'items_count': c.items.count(),
        'created_at': c.created_at.isoformat(),
    } for c in page]
    return paginator.get_paginated_response(data)


# ─── Module I — FPO Inventory Lots & Stock Movements ─────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_inventory_lots(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from fpo.models import FPOInventoryLot, FPOStockMovement
    tab = request.GET.get('tab', 'lots')
    search = request.GET.get('search', '')
    status_f = request.GET.get('status', '')
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))

    if tab == 'movements':
        qs = FPOStockMovement.objects.select_related(
            'lot__fpo', 'lot__crop_variety', 'actor'
        ).order_by('-created_at')
        if search:
            qs = qs.filter(
                Q(lot__fpo__name__icontains=search) |
                Q(lot__crop_variety__name__icontains=search) |
                Q(reference_id__icontains=search)
            )
        movement_type = request.GET.get('movement_type', '')
        if movement_type:
            qs = qs.filter(movement_type=movement_type)
        page = paginator.paginate_queryset(qs, request)
        data = [{
            'id': m.id,
            'lot_id': m.lot_id,
            'fpo': m.lot.fpo.name,
            'crop': m.lot.crop_variety.name,
            'movement_type': m.movement_type,
            'quantity': float(m.quantity),
            'unit': m.unit,
            'quantity_before': float(m.quantity_before),
            'quantity_after': float(m.quantity_after),
            'actor': m.actor.get_full_name() if m.actor else 'System',
            'reason': m.reason,
            'reference_id': m.reference_id,
            'created_at': m.created_at.isoformat(),
        } for m in page]
        return paginator.get_paginated_response(data)

    # Default: lots
    qs = FPOInventoryLot.objects.select_related(
        'fpo', 'crop_variety', 'warehouse', 'source_village', 'source_farmer'
    ).order_by('-created_at')
    if search:
        qs = qs.filter(
            Q(fpo__name__icontains=search) |
            Q(crop_variety__name__icontains=search) |
            Q(source_village__name__icontains=search)
        )
    if status_f:
        qs = qs.filter(status=status_f)
    fpo_id = request.GET.get('fpo_id', '')
    if fpo_id:
        qs = qs.filter(fpo_id=fpo_id)
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': lot.id,
        'fpo': lot.fpo.name,
        'fpo_id': lot.fpo_id,
        'crop': lot.crop_variety.name,
        'grade': lot.grade,
        'unit': lot.unit,
        'warehouse': lot.warehouse.name if lot.warehouse else '',
        'source_village': lot.source_village.name if lot.source_village else '',
        'source_farmer': f"{lot.source_farmer.first_name} {lot.source_farmer.last_name}".strip() if lot.source_farmer else '',
        'farmer_agreed_price': float(lot.farmer_agreed_price),
        'received_quantity': float(lot.received_quantity),
        'available_quantity': float(lot.available_quantity),
        'reserved_quantity': float(lot.reserved_quantity),
        'dispatched_quantity': float(lot.dispatched_quantity),
        'damaged_quantity': float(lot.damaged_quantity),
        'status': lot.status,
        'receipt_date': lot.receipt_date.isoformat() if lot.receipt_date else None,
        'created_at': lot.created_at.isoformat(),
    } for lot in page]
    return paginator.get_paginated_response(data)


# ─── Module L — Dispatch & Delivery ──────────────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_dispatch_delivery(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from buyers.models import DispatchRecord, DeliveryRecord
    tab = request.GET.get('tab', 'dispatches')
    search = request.GET.get('search', '')
    status_f = request.GET.get('status', '')
    from rest_framework.pagination import PageNumberPagination
    paginator = PageNumberPagination()
    paginator.page_size = int(request.GET.get('page_size', 50))

    if tab == 'deliveries':
        qs = DeliveryRecord.objects.select_related(
            'dispatch__bulk_order__buyer',
            'dispatch__bulk_order__fpo',
            'dispatch__bulk_order__crop_variety',
            'received_by'
        ).order_by('-received_at')
        if search:
            qs = qs.filter(
                Q(dispatch__dispatch_reference__icontains=search) |
                Q(dispatch__bulk_order__order_id__icontains=search)
            )
        if status_f:
            qs = qs.filter(status=status_f)
        page = paginator.paginate_queryset(qs, request)
        data = [{
            'id': d.id,
            'dispatch_reference': d.dispatch.dispatch_reference if d.dispatch else '',
            'order_id': d.dispatch.bulk_order.order_id if d.dispatch and d.dispatch.bulk_order else '',
            'buyer': d.dispatch.bulk_order.buyer.company_name if d.dispatch and d.dispatch.bulk_order and d.dispatch.bulk_order.buyer else '',
            'crop': d.dispatch.bulk_order.crop_variety.name if d.dispatch and d.dispatch.bulk_order and d.dispatch.bulk_order.crop_variety else '',
            'received_quantity': float(d.received_quantity),
            'unit': d.unit,
            'status': d.status,
            'delivery_date': d.delivery_date.isoformat() if d.delivery_date else None,
            'confirmed_by_buyer': d.confirmed_by_buyer,
            'delivery_remarks': d.delivery_remarks,
            'received_at': d.received_at.isoformat(),
        } for d in page]
        return paginator.get_paginated_response(data)

    # Default: dispatches
    qs = DispatchRecord.objects.select_related(
        'bulk_order__buyer',
        'bulk_order__fpo',
        'bulk_order__crop_variety',
        'dispatched_by'
    ).order_by('-dispatched_at')
    if search:
        qs = qs.filter(
            Q(dispatch_reference__icontains=search) |
            Q(bulk_order__order_id__icontains=search) |
            Q(vehicle_number__icontains=search)
        )
    if status_f:
        qs = qs.filter(status=status_f)
    page = paginator.paginate_queryset(qs, request)
    data = [{
        'id': d.id,
        'dispatch_reference': d.dispatch_reference,
        'order_id': d.bulk_order.order_id if d.bulk_order else '',
        'fpo': d.bulk_order.fpo.name if d.bulk_order and d.bulk_order.fpo else '',
        'buyer': d.bulk_order.buyer.company_name if d.bulk_order and d.bulk_order.buyer else '',
        'crop': d.bulk_order.crop_variety.name if d.bulk_order and d.bulk_order.crop_variety else '',
        'dispatched_quantity': float(d.dispatched_quantity),
        'unit': d.unit,
        'status': d.status,
        'vehicle_number': d.vehicle_number,
        'driver_name': d.driver_name,
        'driver_phone': d.driver_phone,
        'dispatch_date': d.dispatch_date.isoformat() if d.dispatch_date else None,
        'inventory_deducted': d.inventory_deducted,
        'dispatched_by': d.dispatched_by.get_full_name() if d.dispatched_by else '',
        'dispatched_at': d.dispatched_at.isoformat(),
    } for d in page]
    return paginator.get_paginated_response(data)


# ─── Module M — Machine Blocked Dates & Toggle ───────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_machine_blocked_dates(request):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from accounts.models import MachineBlockedDate
    machine_id = request.GET.get('machine_id', '')
    search = request.GET.get('search', '')
    qs = MachineBlockedDate.objects.select_related('machine__operator').order_by('blocked_date')
    if machine_id:
        qs = qs.filter(machine_id=machine_id)
    if search:
        qs = qs.filter(
            Q(machine__operator__first_name__icontains=search) |
            Q(machine__operator__last_name__icontains=search) |
            Q(machine__machine_type__icontains=search)
        )
    data = [{
        'id': b.id,
        'machine_id': b.machine_id,
        'machine_type': b.machine.get_machine_type_display(),
        'operator': f"{b.machine.operator.first_name} {b.machine.operator.last_name}".strip(),
        'operator_phone': b.machine.operator.phone,
        'blocked_date': b.blocked_date.isoformat(),
        'reason': b.reason,
    } for b in qs[:200]]
    return Response({'results': data, 'count': len(data)})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_toggle_machine_active(request, machine_id):
    if not _is_admin(request.user):
        return Response({'error': 'Not authorized'}, status=403)
    from accounts.models import Machine
    try:
        machine = Machine.objects.get(pk=machine_id)
    except Machine.DoesNotExist:
        return Response({'error': 'Not found'}, status=404)
    machine.is_active = not machine.is_active
    machine.save(update_fields=['is_active', 'updated_at'])
    _log_audit(request.user, 'machine_toggle_active', 'machine', machine_id,
               {'is_active': not machine.is_active}, {'is_active': machine.is_active})
    return Response({'is_active': machine.is_active})
