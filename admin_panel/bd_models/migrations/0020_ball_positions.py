"""Compatibility placeholder for the former Ball.positions migration.

Football positions now live in PositionConfiguration. Keeping this migration node
preserves the existing migration graph without changing the core Ball table.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("bd_models", "0019_guildconfig_tips_enabled")]
    operations = []
