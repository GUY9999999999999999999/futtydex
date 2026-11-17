from __future__ import annotations

from django import forms
from django.contrib import admin

from ..models import Team, TeamSlot


TEAM_SLOT_CHOICES = (
    ("gk", "GK — Goalkeeper"),
    *((f"def{i}", f"DEF {i} — Defender") for i in range(1, 6)),
    *((f"mf{i}", f"MF {i} — Midfielder") for i in range(1, 6)),
    *((f"atk{i}", f"ATK {i} — Attacker") for i in range(1, 4)),
)


class TeamSlotInline(admin.TabularInline):
    model = TeamSlot
    extra = 0
    autocomplete_fields = ("ball_instance",)
    fields = ("position", "ball_instance")
    ordering = ("position",)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "position":
            kwargs["choices"] = TEAM_SLOT_CHOICES
            kwargs["widget"] = forms.Select
        return super().formfield_for_dbfield(db_field, request, **kwargs)


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    """Staff-facing overview and editor for every player's saved lineup."""

    autocomplete_fields = ("player",)
    inlines = (TeamSlotInline,)
    list_display = ("id", "player", "discord_user_id", "formation", "assigned_count", "updated_at")
    list_filter = ("formation",)
    search_fields = ("player__discord_id", "player__id")
    readonly_fields = ("updated_at",)
    ordering = ("-updated_at",)
    save_on_top = True

    @admin.display(description="Discord user ID", ordering="player__discord_id")
    def discord_user_id(self, obj: Team) -> int:
        return obj.player.discord_id

    @admin.display(description="Assigned cards")
    def assigned_count(self, obj: Team) -> str:
        return f"{obj.slots.count()}/11"
