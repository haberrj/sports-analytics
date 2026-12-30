from django.conf import settings
from django.db import migrations


def copy_records(apps, editor):
    # Split installations use the explicit offline import. Never delete the
    # source tables on an upgrade, even if the private server is unreachable.
    if settings.ACCOUNT_DB != "default":
        return
    for name in ("Preferences", "TrackedBet"):
        source = apps.get_model("betting", name)
        target = apps.get_model("vault", name)
        for record in source.objects.using(editor.connection.alias).values().iterator():
            when = record.pop("recorded_at", None)
            record.pop("id")
            item = target.objects.using(editor.connection.alias).create(**record)
            if when:
                target.objects.using(editor.connection.alias).filter(pk=item.pk).update(recorded_at=when)


class Migration(migrations.Migration):
    dependencies = [("betting", "0005_sportsbookfixture_scheduled_start_and_more"), ("vault", "0001_initial")]
    operations = [
        migrations.RunPython(copy_records),
        migrations.SeparateDatabaseAndState(
            state_operations=[migrations.DeleteModel(name="TrackedBet"), migrations.DeleteModel(name="Preferences")]
        ),
    ]
