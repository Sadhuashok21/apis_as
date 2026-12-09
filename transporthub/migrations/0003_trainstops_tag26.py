import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('transporthub', '0002_trainstops_from_to_is_stop'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='trainstops',
            options={'managed': True, 'ordering': ['train', 'stop_sequence', 'id']},
        ),
        migrations.RemoveField(
            model_name='trainstops',
            name='from_station',
        ),
        migrations.RemoveField(
            model_name='trainstops',
            name='to_station',
        ),
        migrations.AddField(
            model_name='trainstops',
            name='day_count',
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='trainstops',
            name='is_destination',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='trainstops',
            name='station',
            field=models.ForeignKey(
                db_column='station_id',
                default=1,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='train_stops',
                to='transporthub.stations',
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='trainstops',
            name='stop_sequence',
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='trainstops',
            name='table_page_no',
            field=models.CharField(blank=True, max_length=20, null=True),
        ),
        migrations.AddField(
            model_name='trainstops',
            name='to_table_no',
            field=models.CharField(blank=True, max_length=20, null=True),
        ),
        migrations.AddField(
            model_name='trainstops',
            name='via_station_note',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AlterField(
            model_name='trainstops',
            name='is_stop',
            field=models.BooleanField(default=True),
        ),
    ]
