from django.db import models
from django.conf import settings


class Notification(models.Model):
    TYPE_CHOICES = [
        ('booking_confirmed', 'Booking Confirmed'),
        ('operator_assigned', 'Operator Assigned'),
        ('operator_on_way', 'Operator On Way'),
        ('service_started', 'Service Started'),
        ('service_completed', 'Service Completed'),
        ('payment_received', 'Payment Received'),
        ('new_order', 'New Order'),
        ('commission_credited', 'Commission Credited'),
        # Phase 03 — Registration & Role
        ('registration_submitted', 'Registration Submitted'),
        ('documents_received', 'Documents Received'),
        ('verification_pending', 'Verification Pending'),
        ('registration_approved', 'Registration Approved'),
        ('registration_rejected', 'Registration Rejected'),
        ('documents_requested', 'Additional Documents Requested'),
        ('role_activated', 'Role Activated'),
        ('role_suspended', 'Role Suspended'),
        ('role_application_submitted', 'Role Application Submitted'),
        # Phase 05 — Dealer
        ('farmer_mapped', 'Farmer Mapped to Dealer'),
        ('farmer_registered', 'Farmer Registered via Invitation'),
        ('farmer_produce_listed', 'Farmer Listed New Produce'),
        ('farmer_verification_changed', 'Farmer Verification Status Changed'),
        ('collection_status_changed', 'Collection Status Changed'),
        ('payment_settled', 'Payment Settled'),
        # Phase 06 — Collection Workflow
        ('collection_request', 'New Collection Request'),
        ('collection_confirmed', 'Collection Confirmed'),
        ('collection_scheduled', 'Collection Scheduled'),
        ('collection_rescheduled', 'Collection Rescheduled'),
        ('collection_reminder', 'Collection Reminder'),
        ('collection_completed', 'Collection Completed'),
        ('collection_partial', 'Partial Collection'),
        ('collection_rejected', 'Quantity Rejected'),
        ('collection_cancelled', 'Collection Cancelled'),
        ('payable_generated', 'Payable Generated'),
        ('fpo_handover_submitted', 'FPO Handover Submitted'),
        # Phase 07 — FPO Operations
        ('fpo_handover_received', 'FPO Handover Received'),
        ('fpo_inspection_required', 'FPO Inspection Required'),
        ('fpo_inspection_completed', 'FPO Inspection Completed'),
        ('fpo_partial_acceptance', 'FPO Partial Acceptance'),
        ('fpo_rejection', 'FPO Rejection'),
        ('fpo_stock_updated', 'FPO Warehouse Stock Updated'),
        ('fpo_inventory_adjusted', 'FPO Inventory Adjusted'),
        ('fpo_stock_transfer', 'FPO Stock Transfer'),
        # Phase 08 — Buyer Marketplace
        ('buyer_registration_submitted', 'Buyer Registration Submitted'),
        ('buyer_verification_approved', 'Buyer Verification Approved'),
        ('buyer_verification_rejected', 'Buyer Verification Rejected'),
        ('new_buyer_requirement', 'New Buyer Requirement Published'),
        ('new_fpo_offer', 'New FPO Offer Received'),
        ('buyer_counter_offer', 'Buyer Counter Offer'),
        ('fpo_counter_offer', 'FPO Counter Offer'),
        ('offer_accepted', 'Offer Accepted'),
        ('offer_rejected', 'Offer Rejected'),
        ('offer_withdrawn', 'Offer Withdrawn'),
        ('offer_expiring', 'Offer Expiring Soon'),
        ('purchase_order_created', 'Purchase Order Created'),
        ('purchase_order_confirmed', 'Purchase Order Confirmed'),
        ('purchase_order_cancelled', 'Purchase Order Cancelled'),
        ('inventory_reservation_completed', 'Inventory Reservation Completed'),
        # Phase 09 — Fulfillment & Dispatch
        ('order_ready_for_dispatch', 'Order Ready for Dispatch'),
        ('order_dispatched', 'Order Dispatched'),
        ('dispatch_status_updated', 'Dispatch Status Updated'),
        ('delivery_status_updated', 'Delivery Status Updated'),
        ('delivery_completed', 'Delivery Completed'),
        ('buyer_confirmed_receipt', 'Buyer Confirmed Receipt'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    type = models.CharField(max_length=40, choices=TYPE_CHOICES)
    title = models.CharField(max_length=200)
    body = models.TextField()
    data = models.JSONField(default=dict, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user} - {self.title}"


class FAQ(models.Model):
    question = models.CharField(max_length=300)
    answer = models.TextField()
    order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return self.question
