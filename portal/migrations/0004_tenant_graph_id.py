import uuid

from django.db import migrations, models


def assign_graph_ids(apps, schema_editor):
    Tenant = apps.get_model('portal', 'Tenant')
    for tenant in Tenant.objects.all():
        tenant.graph_id = uuid.uuid4()
        tenant.save(update_fields=['graph_id'])


class Migration(migrations.Migration):
    dependencies = [('portal', '0003_retire_sqlite_graph_models')]

    operations = [
        migrations.AddField(
            model_name='tenant', name='graph_id',
            field=models.UUIDField(null=True, editable=False),
        ),
        migrations.RunPython(assign_graph_ids, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='tenant', name='graph_id',
            field=models.UUIDField(default=uuid.uuid4, unique=True, editable=False),
        ),
    ]
