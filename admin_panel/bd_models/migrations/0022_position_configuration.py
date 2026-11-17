"""Store football-position metadata in its own table, not on the core Ball model."""

import json

import django.db.models.deletion
from django.db import migrations, models


def create_position_configurations(apps, schema_editor):
    """Create one configuration row per existing ball and preserve legacy values when present."""
    database = schema_editor.connection.alias
    Ball = apps.get_model("bd_models", "Ball")
    PositionConfiguration = apps.get_model("bd_models", "PositionConfiguration")

    table_name = Ball._meta.db_table
    quote = schema_editor.connection.ops.quote_name
    with schema_editor.connection.cursor() as cursor:
        columns = {
            column.name
            for column in schema_editor.connection.introspection.get_table_description(cursor, table_name)
        }

        legacy_positions = {}
        if "positions" in columns:
            cursor.execute(
                f"SELECT {quote(Ball._meta.pk.column)}, {quote('positions')} FROM {quote(table_name)}"
            )
            for ball_id, value in cursor.fetchall():
                if isinstance(value, str):
                    try:
                        value = json.loads(value)
                    except (TypeError, ValueError):
                        value = []
                legacy_positions[ball_id] = value if isinstance(value, list) else []

    rows = (
        PositionConfiguration(
            ball_id=ball_id,
            positions=legacy_positions.get(ball_id, []),
        )
        for ball_id in Ball.objects.using(database).values_list("pk", flat=True).iterator()
    )
    PositionConfiguration.objects.using(database).bulk_create(rows, batch_size=1000, ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [("bd_models", "0021_team_models")]

    operations = [
        migrations.CreateModel(
            name="PositionConfiguration",
            fields=[
                (
                    "id",
                    models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"),
                ),
                (
                    "positions",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text=(
                            "Positions this Futtydex can play. Select one or more, or leave empty for no position."
                        ),
                    ),
                ),
                (
                    "ball",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="position_configuration",
                        to="bd_models.ball",
                    ),
                ),
            ],
            options={
                "verbose_name": "position configuration",
                "verbose_name_plural": "position configurations",
                "db_table": "positionconfiguration",
                "ordering": ("ball__country",),
                "managed": True,
            },
        ),
        migrations.RunPython(create_position_configurations, migrations.RunPython.noop),
    ]
