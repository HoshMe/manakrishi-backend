import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('buyers', '0005_phase06_collection_workflow'),
        ('fpo', '0003_phase07_warehouse_inventory'),
        ('marketplace', '0002_producelisting_reserved_quantity'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ── BuyerRequirement extensions ──────────────────────────────────────
        migrations.AlterField(
            model_name='buyerrequirement',
            name='status',
            field=models.CharField(
                choices=[
                    ('draft', 'Draft'), ('published', 'Published'),
                    ('offers_received', 'Offers Received'), ('negotiating', 'Negotiating'),
                    ('fulfilled', 'Fulfilled'), ('expired', 'Expired'),
                    ('cancelled', 'Cancelled'), ('open', 'Open'),
                ],
                default='draft', max_length=15,
            ),
        ),
        migrations.AlterField(
            model_name='buyerrequirement',
            name='max_price_per_unit',
            field=models.DecimalField(
                blank=True, decimal_places=2, max_digits=10, null=True,
                help_text='Maximum price buyer is willing to pay (optional)',
            ),
        ),
        migrations.AlterField(
            model_name='buyerrequirement',
            name='preferred_grade',
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='delivery_mandal',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='delivery_address',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='preferred_date_from',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='preferred_date_to',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='expires_at',
            field=models.DateTimeField(
                blank=True, null=True,
                help_text='Requirement auto-expires after this',
            ),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='packaging_requirements',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='additional_specifications',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='buyerrequirement',
            name='published_at',
            field=models.DateTimeField(blank=True, null=True),
        ),

        # ── BulkPurchaseOrder extensions ─────────────────────────────────────
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='grade',
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='commercial_terms',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='cancelled_by',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='cancelled_bulk_orders',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='cancel_reason',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='cancelled_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='reservation_released',
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name='bulkpurchaseorder',
            name='status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'), ('confirmed', 'Confirmed'),
                    ('reserved', 'Inventory Reserved'), ('collecting', 'Collecting'),
                    ('dispatched', 'Dispatched'), ('delivered', 'Delivered'),
                    ('cancelled', 'Cancelled'), ('refunded', 'Refunded'),
                ],
                default='pending', max_length=15,
            ),
        ),

        # ── BuyerOffer ────────────────────────────────────────────────────────
        migrations.CreateModel(
            name='BuyerOffer',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('offer_type', models.CharField(
                    choices=[
                        ('requirement_response', 'FPO Response to Buyer Requirement'),
                        ('direct_offer', 'Buyer Direct Offer on FPO Inventory'),
                    ],
                    max_length=25,
                )),
                ('crop_variety', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='buyer_offers',
                    to='marketplace.cropvariety',
                )),
                ('grade', models.CharField(blank=True, max_length=20)),
                ('unit', models.CharField(default='kg', max_length=10)),
                ('inventory_lot_ids', models.JSONField(
                    blank=True, default=list,
                    help_text='FPOInventoryLot PKs backing this offer',
                )),
                ('current_quantity', models.DecimalField(decimal_places=2, max_digits=12)),
                ('current_price_per_unit', models.DecimalField(decimal_places=2, max_digits=10)),
                ('current_total_value', models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                ('status', models.CharField(
                    choices=[
                        ('pending', 'Pending — Awaiting Response'),
                        ('countered', 'Countered'),
                        ('accepted', 'Accepted'),
                        ('rejected', 'Rejected'),
                        ('withdrawn', 'Withdrawn'),
                        ('expired', 'Expired'),
                        ('order_created', 'Purchase Order Created'),
                    ],
                    default='pending', max_length=15,
                )),
                ('expires_at', models.DateTimeField(blank=True, null=True)),
                ('order_created', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('buyer', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='offers',
                    to='buyers.buyerprofile',
                )),
                ('fpo', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='buyer_offers',
                    to='fpo.fpoprofile',
                )),
                ('requirement', models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='offers',
                    to='buyers.buyerrequirement',
                )),
                ('last_action_by', models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='last_offer_actions',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={'ordering': ['-created_at']},
        ),

        # ── OfferRevision ─────────────────────────────────────────────────────
        migrations.CreateModel(
            name='OfferRevision',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('offer', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='revisions',
                    to='buyers.buyeroffer',
                )),
                ('revision_number', models.PositiveIntegerField(
                    help_text='1-based, increments per offer',
                )),
                ('submitted_by_role', models.CharField(
                    choices=[('buyer', 'Buyer'), ('fpo', 'FPO')],
                    max_length=5,
                )),
                ('submitted_by', models.ForeignKey(
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='offer_revisions',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('action', models.CharField(
                    choices=[
                        ('initial_offer', 'Initial Offer'),
                        ('counter_offer', 'Counter Offer'),
                        ('accepted', 'Accepted'),
                        ('rejected', 'Rejected'),
                        ('withdrawn', 'Withdrawn'),
                    ],
                    max_length=15,
                )),
                ('quantity', models.DecimalField(decimal_places=2, max_digits=12)),
                ('unit', models.CharField(default='kg', max_length=10)),
                ('price_per_unit', models.DecimalField(decimal_places=2, max_digits=10)),
                ('total_value', models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                ('commercial_terms', models.TextField(blank=True)),
                ('valid_until', models.DateTimeField(blank=True, null=True)),
                ('notes', models.TextField(blank=True)),
                ('previous_revision', models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='next_revisions',
                    to='buyers.offerrevision',
                )),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['offer', 'revision_number']},
        ),
        migrations.AddConstraint(
            model_name='offerrevision',
            constraint=models.UniqueConstraint(
                fields=['offer', 'revision_number'],
                name='unique_offer_revision',
            ),
        ),

        # ── BulkPurchaseOrder FK to BuyerOffer / OfferRevision ────────────────
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='offer',
            field=models.OneToOneField(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='purchase_order',
                to='buyers.buyeroffer',
            ),
        ),
        migrations.AddField(
            model_name='bulkpurchaseorder',
            name='confirmed_revision',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='purchase_orders',
                to='buyers.offerrevision',
            ),
        ),

        # ── PurchaseOrderLotAllocation ────────────────────────────────────────
        migrations.CreateModel(
            name='PurchaseOrderLotAllocation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='lot_allocations',
                    to='buyers.bulkpurchaseorder',
                )),
                ('lot', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='order_allocations',
                    to='fpo.fpoinventorylot',
                )),
                ('reserved_quantity', models.DecimalField(decimal_places=2, max_digits=10)),
                ('released_quantity', models.DecimalField(
                    decimal_places=2, default=0, max_digits=10,
                    help_text='Released back on cancellation',
                )),
                ('dispatched_quantity', models.DecimalField(
                    decimal_places=2, default=0, max_digits=10,
                    help_text='Set in next phase on dispatch',
                )),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.AddConstraint(
            model_name='purchaseorderlotallocation',
            constraint=models.UniqueConstraint(
                fields=['order', 'lot'],
                name='unique_order_lot',
            ),
        ),

        # ── BuyerVerificationHistory ──────────────────────────────────────────
        migrations.CreateModel(
            name='BuyerVerificationHistory',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('buyer', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='verification_history',
                    to='buyers.buyerprofile',
                )),
                ('action', models.CharField(
                    choices=[
                        ('submitted', 'Submitted for Review'),
                        ('approved', 'Approved'),
                        ('rejected', 'Rejected'),
                        ('suspended', 'Suspended'),
                        ('correction_required', 'Correction Required'),
                        ('under_review', 'Placed Under Review'),
                    ],
                    max_length=20,
                )),
                ('previous_status', models.CharField(blank=True, max_length=20)),
                ('new_status', models.CharField(max_length=20)),
                ('actor', models.ForeignKey(
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='buyer_verification_actions',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('remarks', models.TextField(blank=True)),
                ('rejection_reason', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['-created_at']},
        ),
    ]
