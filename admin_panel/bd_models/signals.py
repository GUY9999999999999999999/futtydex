"""Signals for keeping separate Futtydex configuration rows in sync."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Ball, PositionConfiguration, position_configurations


@receiver(post_save, sender=Ball)
def create_position_configuration(sender, instance: Ball, created: bool, **kwargs) -> None:
    """Give newly-created balls an empty PositionConfiguration row."""
    if created:
        PositionConfiguration.objects.get_or_create(ball_id=instance.pk)


@receiver(post_save, sender=PositionConfiguration)
def cache_position_configuration(sender, instance: PositionConfiguration, **kwargs) -> None:
    """Keep the bot's in-process lookup cache in sync with configuration edits."""
    position_configurations[instance.ball_id] = list(instance.positions or [])


@receiver(post_delete, sender=PositionConfiguration)
def remove_position_configuration_from_cache(sender, instance: PositionConfiguration, **kwargs) -> None:
    position_configurations.pop(instance.ball_id, None)
