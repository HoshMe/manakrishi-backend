import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('buyers', '0006_phase08_buyer_marketplace'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ── BulkPurchaseOrder: extend status choices ──────────────────────────
        migrations.AlterField(
            model_name='bulkpurchaseorder',
            name='status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'),
                    ('confirmed', 'Confirmed'),
                    ('reserved', 'Inventory Reserved'),
                    ('fulfilling', 'Fulfillment In Progress'),
                    ('partially_dispatched', 'Partially Dispatched'),
                    ('dispatched', 'Fully Dispatched'),
                    ('partially_delivered', 'Partially Delivered'),
                    ('delivered', 'Fully Delivered'),
                    ('cancelled', 'Cancelled'),
                    ('refunded', 'Refunded'),
                ],
                default='pending', max_length=25,
            ),
        ),

        # ── DispatchRecord: add new fields ────────────────────────────────────
        migrations.AddField(
            model_name='dispatchrecord',
            name='dispatch_reference',
            field=models.CharField(blank=True, default='', max_length=30),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='dispatchrecord',
            name='unit',
            field=models.CharField(default='kg', max_length=10),
        ),
        migrations.AddField(
            model_name='dispatchrecord',
            name='dispatch_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='dispatchrecord',
            name='status',
            field=models.CharField(
                choices=[
                    ('draft', 'Draft'), ('dispatched', 'Dispatched'),
                    ('in_transit', 'In Transit'), ('delivered', 'Delivered'),
                    ('failed', 'Failed'),
                ],
                default='dispatched', max_length=15,
            ),
        ),
        migrations.AddField(
            model_name='dispatchrecord',
            name='dispatch_remarks',
            field=models.TextField(blank=True),
        ),
        migrations.AlterField(
            model_name='dispatchrecord',
            name='notes',
            field=models.TextField(blank=True, default=''),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='dispatchrecord',
            name='inventory_deducted',
            field=models.BooleanField(
                default=False,
                help_text='Guard: inventory deducted exactly once',
            ),
        ),
        migrations.AddField(
            model_name='dispatchrecord',
            name='updated_at',
            field=models.DateTimeField(auto_now=True),
        ),

        # ── OrderDispatchAllocation: new model ───────────────────────────────
        migrations.CreateModel(
            name='OrderDispatchAllocation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('dispatch', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='lot_allocations',
                    to='buyers.dispatchrecord',
                )),
                ('order_allocation', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='dispatch_allocations',
                    to='buyers.purchaseorderlotallocation',
                )),
                ('dispatched_quantity', models.DecimalField(decimal_places=2, max_digits=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.AddConstraint(
            model_name='orderdispatchallocation',
            constraint=models.UniqueConstraint(
                fields=['dispatch', 'order_allocation'],
                name='unique_dispatch_order_allocation',
            ),
        ),

        # ── DeliveryRecord: add new fields (keep old dispatch FK nullable) ────
        # The old OneToOneField 'dispatch' stays; we add new fields alongside it.
        # The model now uses ForeignKey in Python but we keep the DB column.
        migrations.AddField(
            model_name='deliveryrecord',
            name='unit',
            field=models.CharField(default='kg', max_length=10),
        ),
        migrations.AddField(
            model_name='deliveryrecord',
            name='status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'), ('partial', 'Partially Delivered'),
                    ('delivered', 'Delivered'), ('rejected', 'Rejected at Delivery'),
                ],
                default='delivered', max_length=10,
            ),
        ),
        migrations.AddField(
            model_name='deliveryrecord',
            name='delivery_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='deliveryrecord',
            name='delivery_remarks',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='deliveryrecord',
            name='confirmed_by_buyer',
            field=models.BooleanField(default=False),
        ),
        # Change OneToOneField → ForeignKey by altering the field
        migrations.AlterField(
            model_name='deliveryrecord',
            name='dispatch',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='deliveries',
                to='buyers.dispatchrecord',
            ),
        ),
        migrations.AlterField(
            model_name='deliveryrecord',
            name='received_by',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='deliveries',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Rename notes → delivery_remarks handled by AddField above;
        # keep notes column for backward compat (it's blank=True)
    ]
