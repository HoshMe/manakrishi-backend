"""
Phase 10B — Admin-Funded Commission Engine & Distribution Ledger

Changes:
  - MarketplaceCommissionConfig: add created_at, effective_date, created_by FK,
    rename updated_by related_name, remove unique constraint on name.
  - CommissionPool: add funding_record FK.
  - CommissionAllocation: add config_snapshot, funding_status, payout_status.
  - New: CommissionFundingRecord, CommissionPayout, CommissionReversal.
"""
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('payments', '0004_commissionallocation_commissionpool_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ── MarketplaceCommissionConfig changes ──────────────────────────────
        migrations.AlterField(
            model_name='marketplacecommissionconfig',
            name='name',
            field=models.CharField(max_length=100),
        ),
        migrations.AddField(
            model_name='marketplacecommissionconfig',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='marketplacecommissionconfig',
            name='effective_date',
            field=models.DateField(
                blank=True, null=True,
                help_text='Date from which this config is effective. Null = immediately.'
            ),
        ),
        migrations.AddField(
            model_name='marketplacecommissionconfig',
            name='created_by',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='commission_configs_created',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Rename updated_by related_name (no DB change needed — just model state)
        migrations.AlterField(
            model_name='marketplacecommissionconfig',
            name='updated_by',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='commission_configs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterModelOptions(
            name='marketplacecommissionconfig',
            options={'ordering': ['-created_at']},
        ),

        # ── CommissionFundingRecord (new) ────────────────────────────────────
        migrations.CreateModel(
            name='CommissionFundingRecord',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('reference', models.CharField(blank=True, max_length=50, unique=True)),
                ('amount', models.DecimalField(decimal_places=2, max_digits=14)),
                ('currency', models.CharField(default='INR', max_length=3)),
                ('funding_date', models.DateField()),
                ('funding_source', models.CharField(
                    blank=True, max_length=255,
                    help_text='Description of funding source (e.g. bank transfer ref, internal budget code)'
                )),
                ('verification_status', models.CharField(
                    choices=[
                        ('pending', 'Pending Verification'),
                        ('verified', 'Verified'),
                        ('rejected', 'Rejected'),
                    ],
                    default='pending', max_length=10,
                )),
                ('verified_at', models.DateTimeField(blank=True, null=True)),
                ('notes', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('recorded_by', models.ForeignKey(
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='recorded_funding_records',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('verified_by', models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='verified_funding_records',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={'ordering': ['-funding_date', '-created_at']},
        ),

        # ── CommissionPool: add funding_record FK ────────────────────────────
        migrations.AddField(
            model_name='commissionpool',
            name='funding_record',
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='pools',
                to='payments.commissionfundingrecord',
                help_text='Verified funding record backing this pool',
            ),
        ),

        # ── CommissionAllocation: add new fields ─────────────────────────────
        migrations.AddField(
            model_name='commissionallocation',
            name='config_snapshot',
            field=models.JSONField(
                blank=True, default=dict,
                help_text='Snapshot of MarketplaceCommissionConfig at allocation time'
            ),
        ),
        migrations.AddField(
            model_name='commissionallocation',
            name='funding_status',
            field=models.CharField(
                choices=[
                    ('unfunded', 'Unfunded — Pool Not Verified'),
                    ('funded', 'Funded — Verified Pool Available'),
                ],
                default='unfunded', max_length=10,
            ),
        ),
        migrations.AddField(
            model_name='commissionallocation',
            name='payout_status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'),
                    ('approved', 'Approved for Payout'),
                    ('paid', 'Paid'),
                    ('failed', 'Payout Failed'),
                ],
                default='pending', max_length=10,
            ),
        ),

        # ── CommissionPayout (new) ───────────────────────────────────────────
        migrations.CreateModel(
            name='CommissionPayout',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.DecimalField(decimal_places=2, max_digits=12)),
                ('payment_reference', models.CharField(
                    blank=True, max_length=100,
                    help_text='Bank transfer ref, UPI ref, or settlement ID — required before marking paid'
                )),
                ('status', models.CharField(
                    choices=[
                        ('pending', 'Pending Approval'),
                        ('approved', 'Approved'),
                        ('paid', 'Paid'),
                        ('failed', 'Failed'),
                        ('cancelled', 'Cancelled'),
                    ],
                    default='pending', max_length=10,
                )),
                ('approved_at', models.DateTimeField(blank=True, null=True)),
                ('paid_at', models.DateTimeField(blank=True, null=True)),
                ('failure_reason', models.TextField(blank=True)),
                ('notes', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('allocation', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='payouts',
                    to='payments.commissionallocation',
                )),
                ('approved_by', models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='approved_commission_payouts',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('initiated_by', models.ForeignKey(
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='initiated_commission_payouts',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={'ordering': ['-created_at']},
        ),

        # ── CommissionReversal (new) ─────────────────────────────────────────
        migrations.CreateModel(
            name='CommissionReversal',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('reason', models.TextField()),
                ('reversed_amount', models.DecimalField(
                    decimal_places=2, max_digits=12,
                    help_text='Amount being reversed (= allocation.commission_amount for full reversal)'
                )),
                ('already_paid_amount', models.DecimalField(
                    decimal_places=2, default=0, max_digits=12,
                    help_text='Amount already paid out — cannot be auto-recovered'
                )),
                ('outstanding_recovery', models.DecimalField(
                    decimal_places=2, default=0, max_digits=12,
                    help_text='Requires manual admin recovery action'
                )),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('allocation', models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='reversal',
                    to='payments.commissionallocation',
                )),
                ('reversed_by', models.ForeignKey(
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='commission_reversals',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={'ordering': ['-created_at']},
        ),
    ]
