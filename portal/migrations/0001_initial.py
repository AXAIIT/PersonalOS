import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='Asset',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=240)),
                ('category', models.CharField(blank=True, max_length=100)),
                ('digest', models.CharField(db_index=True, max_length=64)),
                ('size', models.PositiveBigIntegerField()),
                ('mime', models.CharField(default='application/octet-stream', max_length=80)),
                ('archived', models.BooleanField(default=False)),
                ('created', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name='Receipt',
            fields=[
                ('id', models.UUIDField(primary_key=True, serialize=False)),
                ('result', models.JSONField()),
            ],
        ),
        migrations.CreateModel(
            name='Record',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('kind', models.CharField(db_index=True, max_length=24)),
                ('title', models.CharField(max_length=240)),
                ('draft', models.JSONField(default=dict)),
                ('live', models.JSONField(null=True)),
                ('deleted', models.BooleanField(default=False)),
                ('version', models.PositiveIntegerField(default=0)),
                ('remote_version', models.PositiveIntegerField(default=0)),
                ('updated', models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name='SyncState',
            fields=[
                ('id', models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
                ('epoch', models.UUIDField(default=uuid.uuid4)),
                ('remote_epoch', models.CharField(blank=True, max_length=40)),
                ('cursor', models.PositiveBigIntegerField(default=0)),
                ('paused', models.BooleanField(default=False)),
                ('message', models.TextField(blank=True)),
                ('last_sync', models.DateTimeField(null=True)),
            ],
        ),
        migrations.CreateModel(
            name='Operation',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, primary_key=True, serialize=False)),
                ('seq', models.PositiveIntegerField()),
                ('action', models.CharField(max_length=16)),
                ('data', models.JSONField()),
                ('state', models.CharField(default='pending', max_length=16)),
                ('base', models.PositiveIntegerField(null=True)),
                ('remote', models.JSONField(null=True)),
                ('message', models.TextField(blank=True)),
                ('record', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='portal.record')),
            ],
        ),
        migrations.CreateModel(
            name='Change',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('version', models.PositiveIntegerField()),
                ('data', models.JSONField()),
                ('record', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='portal.record')),
            ],
        ),
        migrations.CreateModel(
            name='Revision',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.PositiveIntegerField()),
                ('title', models.CharField(max_length=240)),
                ('data', models.JSONField()),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('record', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='portal.record')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('record', 'number'), name='one_revision_number')],
            },
        ),
    ]
