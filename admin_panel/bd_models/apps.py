from django.apps import AppConfig


class BdModelsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "bd_models"
    default = True

    def ready(self) -> None:
        from . import signals  # noqa: F401
