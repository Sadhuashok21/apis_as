import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('transporthub', '0001_initial'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='trainstops',
            name='unique_train_stop_sequence',
        ),
        migrations.AlterModelOptions(
            name='trainstops',
            options={'managed': True},
        ),
        migrations.RemoveField(
            model_name='trainstops',
            name='station',
        ),
        migrations.RemoveField(
            model_name='trainstops',
            name='stop_sequence',
        ),
        migrations.AddField(
            model_name='trainstops',
            name='from_station',
            field=models.ForeignKey(
                db_column='from_station_id',
                default=1,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='train_stops_from',
                to='transporthub.stations',
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='trainstops',
            name='is_stop',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='trainstops',
            name='to_station',
            field=models.ForeignKey(
                db_column='to_station_id',
                default=1,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='train_stops_to',
                to='transporthub.stations',
            ),
            preserve_default=False,
        ),
    ]
