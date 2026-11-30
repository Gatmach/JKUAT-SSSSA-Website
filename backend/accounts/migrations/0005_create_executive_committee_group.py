from django.db import migrations


def create_executive_committee_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.using(schema_editor.connection.alias).get_or_create(
        name="Executive Committee"
    )


def remove_executive_committee_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.using(schema_editor.connection.alias).filter(
        name="Executive Committee"
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_alter_user_options_user_unique_user_email_ci"),
    ]

    operations = [
        migrations.RunPython(
            create_executive_committee_group,
            remove_executive_committee_group,
        ),
    ]
