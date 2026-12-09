from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sfs', '0002_alter_bpimages_bp'),
    ]

    operations = [
        migrations.AddField(
            model_name='bp',
            name='position',
            field=models.IntegerField(default=0),
        ),
    ]
