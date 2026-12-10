from django.db import migrations


GROUP_NAMES = [
    "Event Coordinator",
    "Event Organizer",
]


def create_event_role_groups(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    database = schema_editor.connection.alias

    for name in GROUP_NAMES:
        Group.objects.using(database).get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_create_executive_committee_group"),
    ]

    operations = [
        migrations.RunPython(
            create_event_role_groups,
            migrations.RunPython.noop,
        ),
    ]