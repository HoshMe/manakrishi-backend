"""
payments/views.py — Phase 10A + 10B
Phase 10A security fixes:
  1. Webhook: X-Razorpay-Signature verified with HMAC-SHA256 constant-time comparison.
  2. verify_payment: signature is always required; bypass removed.
  3. Payment status transitions enforced via Payment.transition_to().
  4. Webhook events are idempotent via webhook_event_id.
  5. create_order: duplicate payment prevention via get_or_create guard.

Phase 10B commission engine:
  6. CommissionFundingRecord CRUD (admin only, verification workflow).
  7. CommissionPool management (admin only, links to verified funding).
  8. CommissionAllocation management (admin only, server-side amount calculation).
  9. CommissionPayout workflow (requires verified funding, payment reference).
  10. CommissionReversal (admin only, preserves history, records outstanding recovery).
  11. Participant-facing read-only commission views (own records only).
  12. Commission config extended with effective_date, created_by, history.

COMMISSIONABLE BASE — UNRESOLVED:
  The transaction value on which commission is calculated has not been
  explicitly defined by the business. Auto-calculation is NOT activated.
  Admin must manually create CommissionAllocation records via the API.
"""
import hashlib
import hmac
import logging

import razorpay
from django.conf import settings
from django.db import models, transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework import status

from .models import Payment, Commission

try:
    from notifications.sms_whatsapp import send_booking_sms_whatsapp
except ImportError:
    send_booking_sms_whatsapp = None

logger = logging.getLogger(__name__)

_razorpay_client = razorpay.Client(
    auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _verify_razorpay_webhook_signature(raw_body: bytes, signature: str) -> bool:
    """
    Verify Razorpay webhook signature using HMAC-SHA256 with constant-time comparison.
    Returns True only when the signature is valid.
    """
    secret = settings.RAZORPAY_WEBHOOK_SECRET
    if not secret:
        logger.error('RAZORPAY_WEBHOOK_SECRET is not configured')
        return False
    expected = hmac.new(
        secret.encode('utf-8'), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


# ─── Create Razorpay Order ────────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_order(request):
    """Create a Razorpay order for a machinery booking."""
    from bookings.models import Booking

    booking_id = request.data.get('booking_id')
    booking = Booking.objects.filter(booking_id=booking_id, farmer=request.user).first()
    if not booking:
        return Response({'error': 'Booking not found'}, status=status.HTTP_404_NOT_FOUND)

    if not booking.amount or float(booking.amount) <= 0:
        return Response({'error': 'Booking has no amount set'}, status=status.HTTP_400_BAD_REQUEST)

    # Idempotency: return existing payment if already created for this booking
    existing = Payment.objects.filter(
        booking=booking, status__in=['created', 'pending', 'paid']
    ).first()
    if existing and existing.status == 'paid':
        return Response({'error': 'Booking already paid'}, status=status.HTTP_400_BAD_REQUEST)
    if existing:
        return Response({
            'order_id': existing.razorpay_order_id,
            'amount': int(existing.amount * 100),
            'currency': existing.currency,
            'key': settings.RAZORPAY_KEY_ID,
        })

    amount_paise = int(booking.amount * 100)
    order_data = _razorpay_client.order.create({
        'amount': amount_paise,
        'currency': 'INR',
        'receipt': booking.booking_id,
    })

    Payment.objects.create(
        user=request.user,
        order_type='booking',
        booking=booking,
        razorpay_order_id=order_data['id'],
        amount=booking.amount,
        currency='INR',
        status='created',
    )

    return Response({
        'order_id': order_data['id'],
        'amount': amount_paise,
        'currency': 'INR',
        'key': settings.RAZORPAY_KEY_ID,
    })


# ─── Verify Payment ───────────────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def verify_payment(request):
    """
    Verify Razorpay payment after client-side checkout.
    All three Razorpay parameters are mandatory.
    Signature is always verified server-side — no bypass.
    """
    razorpay_order_id = request.data.get('razorpay_order_id', '').strip()
    razorpay_payment_id = request.data.get('razorpay_payment_id', '').strip()
    razorpay_signature = request.data.get('razorpay_signature', '').strip()

    # All three parameters are required — no bypass
    if not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
        return Response(
            {'error': 'razorpay_order_id, razorpay_payment_id and razorpay_signature are all required'},
            status=status.HTTP_400_BAD_REQUEST
        )

    with transaction.atomic():
        try:
            payment = Payment.objects.select_for_update().get(
                razorpay_order_id=razorpay_order_id
            )
        except Payment.DoesNotExist:
            return Response({'error': 'Payment not found'}, status=status.HTTP_404_NOT_FOUND)

        # Idempotency: already verified
        if payment.status == 'paid':
            return Response({
                'status': 'paid',
                'booking_id': payment.booking.booking_id if payment.booking else None,
            })

        # Only process from created/pending
        if payment.status not in ('created', 'pending'):
            return Response(
                {'error': f'Payment cannot be verified in status: {payment.status}'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Verify signature server-side — always required
        try:
            _razorpay_client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature,
            })
        except razorpay.errors.SignatureVerificationError:
            try:
                payment.transition_to('failed')
                payment.failure_reason = 'Signature verification failed'
                payment.save(update_fields=['status', 'failure_reason', 'updated_at'])
            except ValueError:
                pass
            return Response(
                {'error': 'Payment verification failed — invalid signature'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Transition to paid
        try:
            payment.transition_to('paid')
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        payment.razorpay_payment_id = razorpay_payment_id
        payment.razorpay_signature = razorpay_signature
        payment.save(update_fields=[
            'status', 'razorpay_payment_id', 'razorpay_signature', 'updated_at'
        ])

        # Post-payment actions for booking
        if payment.booking:
            booking = payment.booking
            booking.status = 'confirmed'
            booking.save(update_fields=['status', 'updated_at'])

            if booking.dealer and booking.commission_amount > 0:
                Commission.objects.get_or_create(
                    dealer=booking.dealer,
                    booking=booking,
                    defaults={'amount': booking.commission_amount}
                )

            try:
                if send_booking_sms_whatsapp:
                    send_booking_sms_whatsapp(booking, 'payment_received')
            except Exception as e:
                logger.warning('SMS notification failed for booking %s: %s', booking.booking_id, e)

    return Response({
        'status': 'paid',
        'booking_id': payment.booking.booking_id if payment.booking else None,
    })


# ─── Razorpay Webhook ─────────────────────────────────────────────────────────

@api_view(['POST'])
@permission_classes([AllowAny])
def razorpay_webhook(request):
    """
    Handle Razorpay webhook events.
    Security:
      - X-Razorpay-Signature is verified using HMAC-SHA256 with constant-time comparison.
      - Missing or invalid signatures are rejected with 400.
      - Duplicate events are handled idempotently via webhook_event_id.
      - Payment status is only updated through Payment.transition_to().
    """
    signature = request.headers.get('X-Razorpay-Signature', '').strip()
    if not signature:
        logger.warning('Razorpay webhook received without X-Razorpay-Signature header')
        return Response(
            {'error': 'Missing X-Razorpay-Signature header'},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Use raw body for signature verification
    raw_body = request.body
    if not _verify_razorpay_webhook_signature(raw_body, signature):
        logger.warning('Razorpay webhook signature verification failed')
        return Response(
            {'error': 'Invalid webhook signature'},
            status=status.HTTP_400_BAD_REQUEST
        )

    payload = request.data
    event = payload.get('event', '')
    event_id = payload.get('event_id', '')  # Razorpay includes this for deduplication

    if event == 'payment.captured':
        try:
            payment_entity = payload['payload']['payment']['entity']
        except (KeyError, TypeError):
            logger.error('Malformed payment.captured webhook payload')
            return Response({'status': 'ok'})

        order_id = payment_entity.get('order_id', '')
        razorpay_payment_id = payment_entity.get('id', '')

        with transaction.atomic():
            try:
                payment = Payment.objects.select_for_update().get(
                    razorpay_order_id=order_id
                )
            except Payment.DoesNotExist:
                logger.warning('Webhook: payment not found for order_id=%s', order_id)
                return Response({'status': 'ok'})

            # Idempotency: skip if already processed this event
            if event_id and payment.webhook_event_id == event_id:
                logger.info('Duplicate webhook event %s — skipping', event_id)
                return Response({'status': 'ok'})

            # Idempotency: skip if already paid
            if payment.status == 'paid':
                return Response({'status': 'ok'})

            try:
                payment.transition_to('paid')
            except ValueError:
                logger.warning(
                    'Webhook: cannot transition payment %s from %s to paid',
                    payment.id, payment.status
                )
                return Response({'status': 'ok'})

            payment.razorpay_payment_id = razorpay_payment_id
            if event_id:
                payment.webhook_event_id = event_id
            payment.save(update_fields=[
                'status', 'razorpay_payment_id', 'webhook_event_id', 'updated_at'
            ])

            # Post-payment actions for booking
            if payment.booking and payment.booking.status not in ('confirmed', 'completed'):
                payment.booking.status = 'confirmed'
                payment.booking.save(update_fields=['status', 'updated_at'])

    elif event == 'payment.failed':
        try:
            payment_entity = payload['payload']['payment']['entity']
            order_id = payment_entity.get('order_id', '')
        except (KeyError, TypeError):
            return Response({'status': 'ok'})

        with transaction.atomic():
            try:
                payment = Payment.objects.select_for_update().get(
                    razorpay_order_id=order_id
                )
                if payment.status not in ('paid', 'failed'):
                    payment.transition_to('failed')
                    payment.failure_reason = payment_entity.get('error_description', '')[:255]
                    if event_id:
                        payment.webhook_event_id = event_id
                    payment.save(update_fields=[
                        'status', 'failure_reason', 'webhook_event_id', 'updated_at'
                    ])
            except (Payment.DoesNotExist, ValueError):
                pass

    return Response({'status': 'ok'})


# ─── Existing endpoints — preserved unchanged ─────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def list_transactions(request):
    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    payments = Payment.objects.select_related('user', 'booking').order_by('-created_at')[:50]
    data = [{
        'id': p.id,
        'razorpay_order_id': p.razorpay_order_id,
        'user_name': f"{p.user.first_name} {p.user.last_name}",
        'order_type': p.order_type,
        'amount': str(p.amount),
        'status': p.status,
        'created_at': p.created_at.strftime('%d %b %Y'),
    } for p in payments]
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def list_commissions(request):
    if request.user.role not in ('admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    commissions = Commission.objects.select_related('dealer', 'booking').order_by('-created_at')[:50]
    data = [{
        'id': c.id,
        'dealer_name': f"{c.dealer.first_name} {c.dealer.last_name}",
        'booking_id': c.booking.booking_id,
        'amount': str(c.amount),
        'is_withdrawn': c.is_withdrawn,
        'created_at': c.created_at.strftime('%d %b %Y'),
    } for c in commissions]
    return Response(data)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def wallet(request):
    from django.db.models import Sum
    total_spent = Payment.objects.filter(
        user=request.user, status='paid'
    ).aggregate(s=Sum('amount'))['s'] or 0
    payments = Payment.objects.filter(user=request.user).order_by('-created_at')[:20]
    transactions = [{
        'id': p.id,
        'description': (
            f"Payment for {p.booking.booking_id}" if p.booking
            else f"Payment ({p.order_type})"
        ),
        'amount': str(p.amount),
        'type': 'debit',
        'status': p.status,
        'created_at': p.created_at.strftime('%d %b %Y'),
    } for p in payments]
    return Response({
        'balance': '0',  # Phase 10B: replace with ledger-based balance
        'total_spent': str(total_spent),
        'transactions': transactions,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def generate_invoice(request, booking_id):
    import io
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors as rl_colors
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from bookings.models import Booking

    booking = Booking.objects.filter(booking_id=booking_id, farmer=request.user).first()
    if not booking:
        return Response({'error': 'Booking not found'}, status=status.HTTP_404_NOT_FOUND)

    payment = Payment.objects.filter(booking=booking, status='paid').first()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    elements = []
    elements.append(Paragraph('<b>ManaKrishi</b> - Agri Services', styles['Title']))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph(f'Invoice #{booking.booking_id}', styles['Heading2']))
    elements.append(Paragraph(f'Date: {booking.created_at.strftime("%d %b %Y")}', styles['Normal']))
    elements.append(Spacer(1, 20))
    elements.append(Paragraph(f'Farmer: {booking.farmer.first_name} {booking.farmer.last_name}', styles['Normal']))
    elements.append(Paragraph(f'Phone: {booking.farmer.phone}', styles['Normal']))
    elements.append(Spacer(1, 16))
    data = [
        ['Description', 'Details'],
        ['Service', booking.get_service_display()],
        ['Crop', booking.crop],
        ['Area', f'{booking.area_acres} Acres'],
        ['Scheduled Date', booking.scheduled_date.strftime('%d %b %Y')],
        ['Status', booking.get_status_display()],
    ]
    table = Table(data, colWidths=[2.5 * inch, 3.5 * inch])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), rl_colors.HexColor('#2E7D32')),
        ('TEXTCOLOR', (0, 0), (-1, 0), rl_colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('GRID', (0, 0), (-1, -1), 0.5, rl_colors.grey),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    elements.append(table)
    elements.append(Spacer(1, 20))
    pay_data = [
        ['Amount', f'Rs. {booking.amount}'],
        ['Payment Status', payment.status.capitalize() if payment else 'Pending'],
        ['Payment ID', payment.razorpay_payment_id if payment else '-'],
    ]
    pay_table = Table(pay_data, colWidths=[2.5 * inch, 3.5 * inch])
    pay_table.setStyle(TableStyle([
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(pay_table)
    elements.append(Spacer(1, 30))
    elements.append(Paragraph('Thank you for using ManaKrishi!', styles['Normal']))
    doc.build(elements)
    buf.seek(0)
    response = HttpResponse(buf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="invoice_{booking.booking_id}.pdf"'
    return response


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def earnings(request):
    from django.db.models import Sum
    from django.utils import timezone
    from datetime import timedelta
    from bookings.models import Booking

    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0)
    week_start = now - timedelta(days=now.weekday())

    if request.user.role == 'operator':
        completed = Booking.objects.filter(operator=request.user, status='completed')
        total = float(completed.aggregate(s=Sum('amount'))['s'] or 0)
        this_month = float(completed.filter(completed_at__gte=month_start).aggregate(s=Sum('amount'))['s'] or 0)
        this_week = float(completed.filter(completed_at__gte=week_start).aggregate(s=Sum('amount'))['s'] or 0)
        pending = float(Booking.objects.filter(
            operator=request.user, status__in=['confirmed', 'in_progress', 'on_the_way']
        ).aggregate(s=Sum('amount'))['s'] or 0)
        transactions = [{
            'id': b.id, 'service': b.service, 'amount': str(b.amount),
            'created_at': b.completed_at.strftime('%d %b %Y') if b.completed_at else '',
        } for b in completed.order_by('-completed_at')[:20]]
    else:
        commissions = Commission.objects.filter(dealer=request.user)
        total = float(commissions.aggregate(s=Sum('amount'))['s'] or 0)
        this_month = float(commissions.filter(created_at__gte=month_start).aggregate(s=Sum('amount'))['s'] or 0)
        this_week = float(commissions.filter(created_at__gte=week_start).aggregate(s=Sum('amount'))['s'] or 0)
        pending = float(commissions.filter(is_withdrawn=False).aggregate(s=Sum('amount'))['s'] or 0)
        transactions = [{
            'id': c.id, 'service': c.booking.service if c.booking else '',
            'amount': str(c.amount), 'created_at': c.created_at.strftime('%d %b %Y'),
        } for c in commissions.order_by('-created_at')[:20]]

    return Response({
        'total': total, 'this_month': this_month,
        'this_week': this_week, 'pending': pending,
        'transactions': transactions,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def withdraw_commission(request):
    if request.user.role not in ('dealer', 'admin', 'manager'):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    pending = Commission.objects.filter(dealer=request.user, is_withdrawn=False)
    total = sum(c.amount for c in pending)
    if total <= 0:
        return Response({'error': 'No pending commission to withdraw'}, status=status.HTTP_400_BAD_REQUEST)
    pending.update(is_withdrawn=True)
    return Response({'withdrawn': float(total), 'message': f'₹{total} withdrawal initiated'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def wallet_ledger(request):
    from .models import WalletTransaction
    txns = WalletTransaction.objects.filter(user=request.user).order_by('-created_at')[:50]
    data = [{
        'id': t.id, 'type': t.type, 'source': t.source,
        'amount': str(t.amount), 'balance_after': str(t.balance_after),
        'reference_id': t.reference_id, 'description': t.description,
        'created_at': t.created_at.strftime('%d %b %Y %H:%M'),
    } for t in txns]
    return Response(data)


@api_view(['GET', 'POST', 'PATCH'])
@permission_classes([IsAuthenticated])
def commission_config(request):
    from .models import MarketplaceCommissionConfig
    if request.method == 'GET':
        configs = MarketplaceCommissionConfig.objects.filter(is_active=True)
        data = [{
            'id': c.id, 'name': c.name,
            'farmer_percent': str(c.farmer_percent),
            'dealer_percent': str(c.dealer_percent),
            'fpo_percent': str(c.fpo_percent),
            'platform_percent': str(c.platform_percent),
            'notes': c.notes, 'updated_at': c.updated_at.strftime('%d %b %Y'),
        } for c in configs]
        return Response(data)

    if request.user.role not in ('admin',):
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'POST':
        from decimal import Decimal
        fp = Decimal(str(request.data.get('farmer_percent', 20)))
        dp = Decimal(str(request.data.get('dealer_percent', 50)))
        fp2 = Decimal(str(request.data.get('fpo_percent', 20)))
        pp = Decimal(str(request.data.get('platform_percent', 10)))
        if fp + dp + fp2 + pp != Decimal('100'):
            return Response(
                {'error': 'Commission percentages must sum to 100'},
                status=status.HTTP_400_BAD_REQUEST
            )
        config = MarketplaceCommissionConfig.objects.create(
            name=request.data.get('name', 'Default'),
            farmer_percent=fp, dealer_percent=dp,
            fpo_percent=fp2, platform_percent=pp,
            notes=request.data.get('notes', ''),
            updated_by=request.user,
        )
        return Response({'id': config.id, 'name': config.name}, status=status.HTTP_201_CREATED)

    config_id = request.data.get('id')
    try:
        config = MarketplaceCommissionConfig.objects.get(id=config_id)
    except MarketplaceCommissionConfig.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)
    from decimal import Decimal
    for field in ['farmer_percent', 'dealer_percent', 'fpo_percent', 'platform_percent', 'notes', 'name']:
        if field in request.data:
            setattr(config, field, request.data[field])
    total = (Decimal(str(config.farmer_percent)) + Decimal(str(config.dealer_percent)) +
             Decimal(str(config.fpo_percent)) + Decimal(str(config.platform_percent)))
    if total != Decimal('100'):
        return Response(
            {'error': 'Commission percentages must sum to 100'},
            status=status.HTTP_400_BAD_REQUEST
        )
    config.updated_by = request.user
    config.save()
    return Response({'status': 'updated'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def farmer_payables(request):
    from .models import FarmerPayable
    if request.user.role in ('admin', 'manager'):
        qs = FarmerPayable.objects.select_related('farmer').order_by('-created_at')[:50]
    else:
        qs = FarmerPayable.objects.filter(farmer=request.user).order_by('-created_at')
    data = [{
        'id': p.id,
        'farmer': p.farmer.get_full_name() or p.farmer.phone,
        'quantity': str(p.quantity),
        'agreed_price_per_unit': str(p.agreed_price_per_unit),
        'total_payable': str(p.total_payable),
        'status': p.status,
        'reference_id': p.reference_id,
        'created_at': p.created_at.strftime('%d %b %Y'),
    } for p in qs]
    return Response(data)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def payout_requests(request):
    from .models import PayoutRequest
    if request.method == 'GET':
        if request.user.role in ('admin', 'manager'):
            qs = PayoutRequest.objects.select_related('user').order_by('-requested_at')
        else:
            qs = PayoutRequest.objects.filter(user=request.user).order_by('-requested_at')
        data = [{
            'id': p.id,
            'user': p.user.get_full_name() or p.user.phone,
            'amount': str(p.amount),
            'upi_id': p.upi_id,
            'bank_account': p.bank_account,
            'status': p.status,
            'requested_at': p.requested_at.strftime('%d %b %Y'),
        } for p in qs]
        return Response(data)

    amount = request.data.get('amount', 0)
    if not amount or float(amount) <= 0:
        return Response({'error': 'Valid amount required'}, status=status.HTTP_400_BAD_REQUEST)
    payout = PayoutRequest.objects.create(
        user=request.user, amount=amount,
        upi_id=request.data.get('upi_id', ''),
        bank_account=request.data.get('bank_account', ''),
        ifsc_code=request.data.get('ifsc_code', ''),
        notes=request.data.get('notes', ''),
    )
    return Response({'id': payout.id, 'status': payout.status}, status=status.HTTP_201_CREATED)


# ─── Phase 10B — Commission Configuration (extended) ─────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def commission_config_history(request):
    """All configs (active + inactive) — admin only."""
    from .models import MarketplaceCommissionConfig
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)
    configs = MarketplaceCommissionConfig.objects.all()
    data = [{
        'id': c.id, 'name': c.name,
        'farmer_percent': str(c.farmer_percent),
        'dealer_percent': str(c.dealer_percent),
        'fpo_percent': str(c.fpo_percent),
        'platform_percent': str(c.platform_percent),
        'is_active': c.is_active,
        'effective_date': c.effective_date.isoformat() if c.effective_date else None,
        'notes': c.notes,
        'created_by': c.created_by.phone if c.created_by else None,
        'updated_by': c.updated_by.phone if c.updated_by else None,
        'created_at': c.created_at.strftime('%d %b %Y'),
        'updated_at': c.updated_at.strftime('%d %b %Y'),
    } for c in configs]
    return Response(data)


# ─── Phase 10B — Funding Ledger ───────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def funding_records(request):
    """
    GET  — list funding records (admin only).
    POST — record a new funding deposit (admin only, starts as pending verification).
    """
    from .models import CommissionFundingRecord
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        qs = CommissionFundingRecord.objects.select_related(
            'recorded_by', 'verified_by'
        ).order_by('-funding_date', '-created_at')
        data = [{
            'id': r.id,
            'reference': r.reference,
            'amount': str(r.amount),
            'currency': r.currency,
            'funding_date': r.funding_date.isoformat(),
            'funding_source': r.funding_source,
            'verification_status': r.verification_status,
            'verified_by': r.verified_by.phone if r.verified_by else None,
            'verified_at': r.verified_at.strftime('%d %b %Y %H:%M') if r.verified_at else None,
            'recorded_by': r.recorded_by.phone if r.recorded_by else None,
            'notes': r.notes,
            'created_at': r.created_at.strftime('%d %b %Y'),
        } for r in qs]
        return Response(data)

    # POST — record new funding
    from decimal import Decimal, InvalidOperation
    try:
        amount = Decimal(str(request.data.get('amount', '')))
        if amount <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        return Response({'error': 'Valid positive amount required'}, status=status.HTTP_400_BAD_REQUEST)

    funding_date = request.data.get('funding_date')
    if not funding_date:
        return Response({'error': 'funding_date is required (YYYY-MM-DD)'}, status=status.HTTP_400_BAD_REQUEST)

    record = CommissionFundingRecord.objects.create(
        amount=amount,
        currency=request.data.get('currency', 'INR'),
        funding_date=funding_date,
        funding_source=request.data.get('funding_source', ''),
        notes=request.data.get('notes', ''),
        recorded_by=request.user,
    )
    return Response({
        'id': record.id,
        'reference': record.reference,
        'verification_status': record.verification_status,
    }, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def verify_funding_record(request, record_id):
    """
    Verify or reject a funding record.
    Only verified records can back commission pools for payouts.
    """
    from .models import CommissionFundingRecord
    from django.utils import timezone
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    try:
        record = CommissionFundingRecord.objects.get(pk=record_id)
    except CommissionFundingRecord.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    action = request.data.get('action', '').strip()
    if action not in ('verify', 'reject'):
        return Response({'error': 'action must be "verify" or "reject"'}, status=status.HTTP_400_BAD_REQUEST)

    if record.verification_status != 'pending':
        return Response(
            {'error': f'Record is already {record.verification_status}'},
            status=status.HTTP_400_BAD_REQUEST
        )

    record.verification_status = 'verified' if action == 'verify' else 'rejected'
    record.verified_by = request.user
    record.verified_at = timezone.now()
    record.save(update_fields=['verification_status', 'verified_by', 'verified_at', 'updated_at'])

    # Sync funding_status on all allocations in pools backed by this record
    if record.verification_status == 'verified':
        from .models import CommissionAllocation
        CommissionAllocation.objects.filter(
            pool__funding_record=record
        ).update(funding_status='funded')

    return Response({'status': record.verification_status})


# ─── Phase 10B — Commission Pool Management ───────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def commission_pools(request):
    """
    GET  — list pools (admin only).
    POST — create a new pool (admin only).
    """
    from .models import CommissionPool
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        qs = CommissionPool.objects.select_related(
            'created_by', 'approved_by', 'funding_record'
        ).order_by('-created_at')
        data = [{
            'id': p.id,
            'reference': p.reference,
            'amount': str(p.amount),
            'allocated_amount': str(p.allocated_amount),
            'remaining_amount': str(p.remaining_amount),
            'status': p.status,
            'is_funded': p.is_funded,
            'funding_record_id': p.funding_record_id,
            'funding_record_ref': p.funding_record.reference if p.funding_record else None,
            'notes': p.notes,
            'created_by': p.created_by.phone if p.created_by else None,
            'approved_by': p.approved_by.phone if p.approved_by else None,
            'approved_at': p.approved_at.strftime('%d %b %Y') if p.approved_at else None,
            'created_at': p.created_at.strftime('%d %b %Y'),
        } for p in qs]
        return Response(data)

    from decimal import Decimal, InvalidOperation
    try:
        amount = Decimal(str(request.data.get('amount', '')))
        if amount <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        return Response({'error': 'Valid positive amount required'}, status=status.HTTP_400_BAD_REQUEST)

    pool = CommissionPool.objects.create(
        amount=amount,
        notes=request.data.get('notes', ''),
        created_by=request.user,
    )
    return Response({
        'id': pool.id,
        'reference': pool.reference,
        'status': pool.status,
    }, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def approve_commission_pool(request, pool_id):
    """
    Approve a pending pool and optionally link it to a verified funding record.
    Approved pools are ready for allocation.
    """
    from .models import CommissionPool, CommissionFundingRecord
    from django.utils import timezone
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    try:
        pool = CommissionPool.objects.select_related('funding_record').get(pk=pool_id)
    except CommissionPool.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if pool.status != 'pending':
        return Response(
            {'error': f'Pool is already {pool.status}'},
            status=status.HTTP_400_BAD_REQUEST
        )

    funding_record_id = request.data.get('funding_record_id')
    if funding_record_id:
        try:
            fr = CommissionFundingRecord.objects.get(pk=funding_record_id)
        except CommissionFundingRecord.DoesNotExist:
            return Response({'error': 'Funding record not found'}, status=status.HTTP_404_NOT_FOUND)
        if fr.verification_status != 'verified':
            return Response(
                {'error': 'Funding record must be verified before linking to a pool'},
                status=status.HTTP_400_BAD_REQUEST
            )
        pool.funding_record = fr

    pool.status = 'approved'
    pool.approved_by = request.user
    pool.approved_at = timezone.now()
    pool.save(update_fields=['status', 'approved_by', 'approved_at', 'funding_record', 'updated_at'])
    return Response({'status': 'approved', 'is_funded': pool.is_funded})


# ─── Phase 10B — Commission Allocation Management ─────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def commission_allocations(request):
    """
    GET  — list allocations. Admin sees all; participants see own.
    POST — create allocation (admin only).
    """
    from .models import CommissionAllocation, MarketplaceCommissionConfig
    from decimal import Decimal, InvalidOperation

    if request.method == 'GET':
        if request.user.role == 'admin':
            qs = CommissionAllocation.objects.select_related(
                'pool', 'participant', 'allocated_by'
            ).order_by('-created_at')
            # Optional filters
            src = request.query_params.get('source')
            st = request.query_params.get('status')
            pt = request.query_params.get('participant_type')
            fs = request.query_params.get('funding_status')
            if src:
                qs = qs.filter(source=src)
            if st:
                qs = qs.filter(status=st)
            if pt:
                qs = qs.filter(participant_type=pt)
            if fs:
                qs = qs.filter(funding_status=fs)
        else:
            qs = CommissionAllocation.objects.filter(
                participant=request.user
            ).select_related('pool').order_by('-created_at')

        data = [{
            'id': a.id,
            'pool_reference': a.pool.reference,
            'participant_type': a.participant_type,
            'participant': a.participant.phone if request.user.role == 'admin' else None,
            'source': a.source,
            'reference_id': a.reference_id,
            'gross_transaction_amount': str(a.gross_transaction_amount),
            'commission_percent': str(a.commission_percent),
            'commission_amount': str(a.commission_amount),
            'status': a.status,
            'funding_status': a.funding_status,
            'payout_status': a.payout_status,
            'config_snapshot': a.config_snapshot,
            'notes': a.notes,
            'created_at': a.created_at.strftime('%d %b %Y'),
        } for a in qs]
        return Response(data)

    # POST — admin only
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    from .models import CommissionPool
    from accounts.models import User

    pool_id = request.data.get('pool_id')
    try:
        pool = CommissionPool.objects.select_related('funding_record').get(pk=pool_id)
    except CommissionPool.DoesNotExist:
        return Response({'error': 'Pool not found'}, status=status.HTTP_404_NOT_FOUND)

    if pool.status != 'approved':
        return Response(
            {'error': 'Pool must be approved before allocating'},
            status=status.HTTP_400_BAD_REQUEST
        )

    participant_id = request.data.get('participant_id')
    try:
        participant = User.objects.get(pk=participant_id)
    except User.DoesNotExist:
        return Response({'error': 'Participant not found'}, status=status.HTTP_404_NOT_FOUND)

    try:
        gross = Decimal(str(request.data.get('gross_transaction_amount', '')))
        pct = Decimal(str(request.data.get('commission_percent', '')))
        if gross <= 0 or pct < 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        return Response(
            {'error': 'Valid gross_transaction_amount and commission_percent required'},
            status=status.HTTP_400_BAD_REQUEST
        )

    participant_type = request.data.get('participant_type', '')
    source = request.data.get('source', '')
    valid_types = [c[0] for c in CommissionAllocation.PARTICIPANT_CHOICES]
    valid_sources = [c[0] for c in CommissionAllocation.SOURCE_CHOICES]
    if participant_type not in valid_types:
        return Response({'error': f'participant_type must be one of {valid_types}'}, status=status.HTTP_400_BAD_REQUEST)
    if source not in valid_sources:
        return Response({'error': f'source must be one of {valid_sources}'}, status=status.HTTP_400_BAD_REQUEST)

    # Build config snapshot from active config if available
    config_snapshot = {}
    active_config = MarketplaceCommissionConfig.objects.filter(is_active=True).order_by('-created_at').first()
    if active_config:
        config_snapshot = {
            'id': active_config.id,
            'name': active_config.name,
            'farmer_percent': str(active_config.farmer_percent),
            'dealer_percent': str(active_config.dealer_percent),
            'fpo_percent': str(active_config.fpo_percent),
            'platform_percent': str(active_config.platform_percent),
            'effective_date': active_config.effective_date.isoformat() if active_config.effective_date else None,
        }

    # Pre-check balance outside atomic to avoid returning from inside atomic block
    calculated_amount = (gross * pct / Decimal('100')).quantize(Decimal('0.01'))
    pool_check = CommissionPool.objects.select_related('funding_record').get(pk=pool_id)
    if pool_check.remaining_amount < calculated_amount:
        return Response(
            {'error': f'Insufficient pool balance. Available: ₹{pool_check.remaining_amount}'},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        with transaction.atomic():
            # Row-level lock on pool to prevent concurrent over-allocation
            pool = CommissionPool.objects.select_for_update().get(pk=pool_id)
            # Re-check under lock in case of concurrent requests
            if pool.remaining_amount < calculated_amount:
                raise ValueError(f'Insufficient pool balance. Available: ₹{pool.remaining_amount}')

            alloc = CommissionAllocation.objects.create(
                pool=pool,
                participant=participant,
                participant_type=participant_type,
                source=source,
                reference_id=request.data.get('reference_id', ''),
                gross_transaction_amount=gross,
                commission_percent=pct,
                commission_amount=calculated_amount,  # will be recalculated in save()
                config_snapshot=config_snapshot,
                notes=request.data.get('notes', ''),
                allocated_by=request.user,
            )
            # pool.allocated_amount is updated atomically in CommissionAllocation.save()
    except ValueError as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    return Response({
        'id': alloc.id,
        'commission_amount': str(alloc.commission_amount),
        'funding_status': alloc.funding_status,
        'status': alloc.status,
    }, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def approve_allocation(request, allocation_id):
    """Approve a pending allocation (admin only)."""
    from .models import CommissionAllocation
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    try:
        alloc = CommissionAllocation.objects.select_related('pool__funding_record').get(pk=allocation_id)
    except CommissionAllocation.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if alloc.status != 'pending':
        return Response({'error': f'Allocation is already {alloc.status}'}, status=status.HTTP_400_BAD_REQUEST)

    alloc.status = 'approved'
    alloc.save(update_fields=['status', 'updated_at'])
    return Response({'status': 'approved', 'funding_status': alloc.funding_status})


# ─── Phase 10B — Commission Payout ───────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def commission_payouts(request):
    """
    GET  — list payouts. Admin sees all; participants see own.
    POST — initiate a payout for an approved allocation (admin only).
    Requires: allocation is approved, pool is funded (verified funding record).
    """
    from .models import CommissionPayout, CommissionAllocation

    if request.method == 'GET':
        if request.user.role == 'admin':
            qs = CommissionPayout.objects.select_related(
                'allocation__participant', 'initiated_by', 'approved_by'
            ).order_by('-created_at')
        else:
            qs = CommissionPayout.objects.filter(
                allocation__participant=request.user
            ).select_related('allocation').order_by('-created_at')

        data = [{
            'id': p.id,
            'allocation_id': p.allocation_id,
            'participant_type': p.allocation.participant_type,
            'amount': str(p.amount),
            'payment_reference': p.payment_reference,
            'status': p.status,
            'initiated_by': p.initiated_by.phone if p.initiated_by and request.user.role == 'admin' else None,
            'approved_by': p.approved_by.phone if p.approved_by and request.user.role == 'admin' else None,
            'approved_at': p.approved_at.strftime('%d %b %Y') if p.approved_at else None,
            'paid_at': p.paid_at.strftime('%d %b %Y') if p.paid_at else None,
            'failure_reason': p.failure_reason,
            'created_at': p.created_at.strftime('%d %b %Y'),
        } for p in qs]
        return Response(data)

    # POST — admin only
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    allocation_id = request.data.get('allocation_id')
    try:
        alloc = CommissionAllocation.objects.select_related('pool__funding_record').get(pk=allocation_id)
    except CommissionAllocation.DoesNotExist:
        return Response({'error': 'Allocation not found'}, status=status.HTTP_404_NOT_FOUND)

    if alloc.status != 'approved':
        return Response(
            {'error': 'Allocation must be approved before initiating payout'},
            status=status.HTTP_400_BAD_REQUEST
        )

    if not alloc.pool.is_funded:
        return Response(
            {'error': 'Pool does not have a verified funding record — payout not allowed'},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Prevent duplicate successful payout
    if CommissionPayout.objects.filter(allocation=alloc, status__in=['approved', 'paid']).exists():
        return Response(
            {'error': 'A payout already exists for this allocation'},
            status=status.HTTP_400_BAD_REQUEST
        )

    payout = CommissionPayout.objects.create(
        allocation=alloc,
        amount=alloc.commission_amount,
        notes=request.data.get('notes', ''),
        initiated_by=request.user,
    )
    return Response({
        'id': payout.id,
        'amount': str(payout.amount),
        'status': payout.status,
    }, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def mark_payout_paid(request, payout_id):
    """
    Mark a payout as paid. Requires a payment_reference.
    Updates allocation payout_status and status to 'paid'.
    """
    from .models import CommissionPayout
    from django.utils import timezone
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    try:
        payout = CommissionPayout.objects.select_related('allocation').get(pk=payout_id)
    except CommissionPayout.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if payout.status == 'paid':
        return Response({'error': 'Payout already marked paid'}, status=status.HTTP_400_BAD_REQUEST)

    if payout.status not in ('pending', 'approved'):
        return Response({'error': f'Cannot mark paid from status: {payout.status}'}, status=status.HTTP_400_BAD_REQUEST)

    payment_reference = request.data.get('payment_reference', '').strip()
    if not payment_reference:
        return Response(
            {'error': 'payment_reference is required to mark a payout as paid'},
            status=status.HTTP_400_BAD_REQUEST
        )

    with transaction.atomic():
        payout.status = 'paid'
        payout.payment_reference = payment_reference
        payout.approved_by = request.user
        payout.approved_at = timezone.now()
        payout.paid_at = timezone.now()
        payout.save(update_fields=[
            'status', 'payment_reference', 'approved_by', 'approved_at', 'paid_at', 'updated_at'
        ])
        # Sync allocation
        alloc = payout.allocation
        alloc.payout_status = 'paid'
        alloc.status = 'paid'
        alloc.save(update_fields=['payout_status', 'status', 'updated_at'])

    return Response({'status': 'paid', 'payment_reference': payment_reference})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def mark_payout_failed(request, payout_id):
    """Mark a payout as failed and record the reason."""
    from .models import CommissionPayout
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    try:
        payout = CommissionPayout.objects.select_related('allocation').get(pk=payout_id)
    except CommissionPayout.DoesNotExist:
        return Response({'error': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if payout.status not in ('pending', 'approved'):
        return Response({'error': f'Cannot mark failed from status: {payout.status}'}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        payout.status = 'failed'
        payout.failure_reason = request.data.get('failure_reason', '')
        payout.save(update_fields=['status', 'failure_reason', 'updated_at'])
        payout.allocation.payout_status = 'failed'
        payout.allocation.save(update_fields=['payout_status', 'updated_at'])

    return Response({'status': 'failed'})


# ─── Phase 10B — Commission Reversal ─────────────────────────────────────────

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def reverse_allocation(request, allocation_id):
    """
    Reverse a commission allocation.
    - Never deletes history.
    - If money was already paid, records outstanding_recovery for admin review.
    - Prevents duplicate reversals (OneToOne on CommissionReversal).
    """
    from .models import CommissionAllocation, CommissionReversal, CommissionPool
    from decimal import Decimal
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    reason = request.data.get('reason', '').strip()
    if not reason:
        return Response({'error': 'reason is required for reversal'}, status=status.HTTP_400_BAD_REQUEST)

    # Pre-checks outside atomic to avoid returning from inside atomic block
    try:
        alloc = CommissionAllocation.objects.select_related('pool').get(pk=allocation_id)
    except CommissionAllocation.DoesNotExist:
        return Response({'error': 'Allocation not found'}, status=status.HTTP_404_NOT_FOUND)

    if alloc.status == 'reversed':
        return Response({'error': 'Allocation already reversed'}, status=status.HTTP_400_BAD_REQUEST)

    if CommissionReversal.objects.filter(allocation=alloc).exists():
        return Response({'error': 'Reversal already exists for this allocation'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        with transaction.atomic():
            alloc = CommissionAllocation.objects.select_for_update().select_related('pool').get(pk=allocation_id)
            # Re-check under lock for concurrent requests
            if alloc.status == 'reversed' or CommissionReversal.objects.filter(allocation=alloc).exists():
                raise ValueError('Allocation already reversed')

            already_paid = Decimal('0')
            paid_payout = alloc.payouts.filter(status='paid').first()
            if paid_payout:
                already_paid = paid_payout.amount

            reversal = CommissionReversal.objects.create(
                allocation=alloc,
                reason=reason,
                reversed_amount=alloc.commission_amount,
                already_paid_amount=already_paid,
                reversed_by=request.user,
            )
            CommissionPool.objects.filter(pk=alloc.pool_id).update(
                allocated_amount=models.F('allocated_amount') - alloc.commission_amount
            )
            alloc.status = 'reversed'
            alloc.save(update_fields=['status', 'updated_at'])
    except ValueError as e:
        return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    return Response({
        'reversal_id': reversal.id,
        'reversed_amount': str(reversal.reversed_amount),
        'already_paid_amount': str(reversal.already_paid_amount),
        'outstanding_recovery': str(reversal.outstanding_recovery),
    }, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def commission_reversals(request):
    """List reversals — admin only."""
    from .models import CommissionReversal
    if request.user.role != 'admin':
        return Response({'error': 'Not authorized'}, status=status.HTTP_403_FORBIDDEN)

    qs = CommissionReversal.objects.select_related(
        'allocation__participant', 'reversed_by'
    ).order_by('-created_at')
    data = [{
        'id': r.id,
        'allocation_id': r.allocation_id,
        'participant_type': r.allocation.participant_type,
        'participant': r.allocation.participant.phone,
        'reason': r.reason,
        'reversed_amount': str(r.reversed_amount),
        'already_paid_amount': str(r.already_paid_amount),
        'outstanding_recovery': str(r.outstanding_recovery),
        'reversed_by': r.reversed_by.phone if r.reversed_by else None,
        'created_at': r.created_at.strftime('%d %b %Y'),
    } for r in qs]
    return Response(data)


# ─── Phase 10B — Participant-facing commission views ─────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def my_commission_allocations(request):
    """
    Participant's own commission allocation history.
    Farmers, dealers, FPOs see only their own records.
    """
    from .models import CommissionAllocation
    qs = CommissionAllocation.objects.filter(
        participant=request.user
    ).order_by('-created_at')
    data = [{
        'id': a.id,
        'source': a.source,
        'reference_id': a.reference_id,
        'participant_type': a.participant_type,
        'commission_amount': str(a.commission_amount),
        'status': a.status,
        'funding_status': a.funding_status,
        'payout_status': a.payout_status,
        'created_at': a.created_at.strftime('%d %b %Y'),
    } for a in qs]
    return Response(data)
