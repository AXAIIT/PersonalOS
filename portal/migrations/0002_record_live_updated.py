from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('portal', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='record',
            name='live_updated',
            field=models.DateTimeField(null=True),
        ),
    ]
