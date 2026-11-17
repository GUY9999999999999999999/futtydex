from __future__ import annotations

from django import forms
from django.contrib import admin

from ..models import BALL_POSITION_CHOICES, PositionConfiguration


class PositionConfigurationForm(forms.ModelForm):
    positions = forms.MultipleChoiceField(
        label="POSITIONS",
        choices=BALL_POSITION_CHOICES,
        required=False,
        help_text="Select every football position this Futtydex can play. Leave empty if it has no position.",
        widget=forms.CheckboxSelectMultiple(attrs={"class": "position-checkboxes"}),
    )

    class Meta:
        model = PositionConfiguration
        fields = ("ball", "positions")


@admin.register(PositionConfiguration)
class PositionConfigurationAdmin(admin.ModelAdmin):
    """Edit football positions without changing the core BallsDex Ball model."""

    form = PositionConfigurationForm
    autocomplete_fields = ("ball",)
    list_display = ("ball", "ball_id", "positions_display")
    list_select_related = ("ball",)
    search_fields = ("ball__country", "ball__pk")
    ordering = ("ball__country",)
    save_on_top = True

    fieldsets = (
        (None, {"fields": ("ball",)}),
        (
            "Football positions",
            {
                "description": "These settings are stored separately from the original BallsDex ball data.",
                "fields": ("positions",),
            },
        ),
    )


    def has_add_permission(self, request):
        # Rows are created automatically for all existing and newly-created balls.
        return False

    def has_delete_permission(self, request, obj=None):
        # Keep the one-to-one configuration row available for every ball.
        return False

    class Media:
        css = {"all": ("bd_models/positions.css",)}
