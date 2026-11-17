from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from asgiref.sync import sync_to_async
from discord import app_commands
from discord.ext import commands
from django.db.models import Q
from django.utils import timezone

from ballsdex.core.utils.utils import inventory_privacy
from bd_models.models import BallInstance, Player, PositionConfiguration, Team as TeamModel, TeamSlot
from settings.models import settings

from .formations import (
    DEFAULT_FORMATION,
    FORMATION_COUNTS,
    ROLE_POSITION_VALUES,
    role_for_slot,
    roles_for_ball,
    slots_for_formation,
)
from .image import generate_team_pitch_image
from .services import (
    TeamActionError,
    assign_card,
    auto_build_assignments,
    change_formation,
    clear_team,
    remove_card,
    save_autobuilt_team,
)

if TYPE_CHECKING:
    from ballsdex.core.bot import BallsDexBot

FORMATION_CHOICES = [app_commands.Choice(name=name, value=name) for name in FORMATION_COUNTS]


class TeamCog(commands.GroupCog, group_name="team"):
    """Build, manage, and display your Futtydex football XI."""

    def __init__(self, bot: BallsDexBot):
        self.bot = bot

    @app_commands.command(name="view")
    @app_commands.checks.cooldown(1, 5, key=lambda interaction: interaction.user.id)
    async def view(self, interaction: discord.Interaction[BallsDexBot], user: discord.User | None = None):
        """Show your lineup, or another player's lineup when their privacy allows it."""
        target_user = user or interaction.user
        await interaction.response.defer(thinking=True)

        try:
            target_player = await Player.objects.aget(discord_id=target_user.id)
        except Player.DoesNotExist:
            await interaction.followup.send(
                f"{target_user.display_name} has not started collecting {settings.plural_collectible_name} yet."
            )
            return

        if target_user.id != interaction.user.id:
            if not await inventory_privacy(self.bot, interaction, target_player, target_user):
                return

        team = await TeamModel.objects.filter(player=target_player).afirst()
        if not team:
            await interaction.followup.send(
                f"{target_user.display_name} has not built a team yet. Use `/team autobuild` to create one."
            )
            return

        assignments: dict[str, BallInstance] = {}
        query = (
            TeamSlot.objects.filter(team=team)
            .select_related("ball_instance__ball__position_configuration", "ball_instance__special")
            .order_by("position")
        )
        async for team_slot in query:
            card = team_slot.ball_instance
            if card.deleted or card.player_id != target_player.pk:
                continue
            assignments[team_slot.position] = card

        file = await asyncio.to_thread(
            generate_team_pitch_image,
            team.formation,
            assignments,
            target_user.display_name,
        )
        try:
            await interaction.followup.send(
                content=f"**{target_user.display_name}'s {team.formation} lineup** · {len(assignments)}/11 players",
                file=file,
            )
        finally:
            file.close()

    @app_commands.command(name="autobuild")
    async def autobuild(self, interaction: discord.Interaction[BallsDexBot]):
        """Automatically select the strongest compatible XI from your inventory."""
        await interaction.response.defer(thinking=True, ephemeral=True)
        player, _ = await Player.objects.aget_or_create(discord_id=interaction.user.id)
        team = await TeamModel.objects.filter(player=player).afirst()
        formation = team.formation if team else DEFAULT_FORMATION

        cards = [
            card
            async for card in BallInstance.objects.filter(player=player)
            .filter(Q(locked__isnull=True) | Q(locked__lt=timezone.now() - timedelta(minutes=30)))
            .select_related("ball__position_configuration", "special")
            .order_by("id")
        ]
        assignments = auto_build_assignments(cards, formation)
        if not assignments:
            await interaction.followup.send(
                f"I couldn't build a full XI. You need 11 different {settings.plural_collectible_name} with "
                "enough compatible goalkeeper, defender, midfielder, and attacker positions.",
                ephemeral=True,
            )
            return

        try:
            await sync_to_async(save_autobuilt_team, thread_sensitive=True)(player.pk, formation, assignments)
        except TeamActionError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return

        await interaction.followup.send(
            f"Your strongest available XI has been saved in **{formation}**. View it with `/team view`.",
            ephemeral=True,
        )

    @app_commands.command(name="add")
    async def add(self, interaction: discord.Interaction[BallsDexBot], position: str, futtydex: str):
        """Place one of your owned Futtydex cards into a formation slot."""
        player, _ = await Player.objects.aget_or_create(discord_id=interaction.user.id)
        try:
            ball_id = int(futtydex, 16)
        except (TypeError, ValueError):
            await interaction.response.send_message(
                f"Choose a {settings.collectible_name} from the autocomplete list.", ephemeral=True
            )
            return

        try:
            slot, card = await sync_to_async(assign_card, thread_sensitive=True)(player.pk, ball_id, position)
        except TeamActionError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        await interaction.response.send_message(
            f"Added **{card.countryball.country}** (`#{card.pk:0X}`) to **{slot.upper()}**.", ephemeral=True
        )

    @add.autocomplete("position")
    async def add_position_autocomplete(
        self, interaction: discord.Interaction[BallsDexBot], current: str
    ) -> list[app_commands.Choice[str]]:
        player, _ = await Player.objects.aget_or_create(discord_id=interaction.user.id)
        team = await TeamModel.objects.filter(player=player).afirst()
        formation = team.formation if team else DEFAULT_FORMATION
        occupied: set[str] = set()
        if team:
            occupied = {
                slot.position async for slot in TeamSlot.objects.filter(team=team).only("position")
            }

        choices = []
        for slot in slots_for_formation(formation):
            label = f"{slot.upper()} (occupied)" if slot in occupied else slot.upper()
            if current and current.casefold() not in label.casefold():
                continue
            choices.append(app_commands.Choice(name=label, value=slot))
        return choices[:25]

    @add.autocomplete("futtydex")
    async def add_futtydex_autocomplete(
        self, interaction: discord.Interaction[BallsDexBot], current: str
    ) -> list[app_commands.Choice[str]]:
        player, _ = await Player.objects.aget_or_create(discord_id=interaction.user.id)
        requested_slot = getattr(interaction.namespace, "position", None)
        if not isinstance(requested_slot, str):
            return []
        try:
            requested_role = role_for_slot(requested_slot)
        except ValueError:
            return []

        team = await TeamModel.objects.filter(player=player).afirst()
        if team and await TeamSlot.objects.filter(team=team, position=requested_slot).aexists():
            return []

        eligible_ball_ids = PositionConfiguration.objects.filter(
            positions__contains=[ROLE_POSITION_VALUES[requested_role]]
        ).values_list("ball_id", flat=True)
        query = (
            BallInstance.objects.filter(player=player, team_slot__isnull=True, ball_id__in=eligible_ball_ids)
            .filter(Q(locked__isnull=True) | Q(locked__lt=timezone.now() - timedelta(minutes=30)))
            .select_related("ball__position_configuration", "special")
            .order_by("id")
        )
        if current:
            query = query.filter(ball__country__icontains=current)

        choices = []
        async for card in query[:25]:
            if requested_role not in roles_for_ball(card.countryball):
                continue
            label = f"#{card.pk:X} {card.countryball.country} · ATK {card.attack} · HP {card.health}"
            choices.append(app_commands.Choice(name=label[:100], value=f"{card.pk:X}"))
        return choices

    @app_commands.command(name="remove")
    async def remove(self, interaction: discord.Interaction[BallsDexBot], futtydex: str):
        """Remove a card from your XI without deleting it from your inventory."""
        player, _ = await Player.objects.aget_or_create(discord_id=interaction.user.id)
        try:
            ball_id = int(futtydex, 16)
        except (TypeError, ValueError):
            await interaction.response.send_message(
                f"Choose a {settings.collectible_name} from the autocomplete list.", ephemeral=True
            )
            return

        removed = await sync_to_async(remove_card, thread_sensitive=True)(player.pk, ball_id)
        if not removed:
            await interaction.response.send_message(
                f"That {settings.collectible_name} is not in your team.", ephemeral=True
            )
            return
        await interaction.response.send_message(
            f"{settings.collectible_name.title()} removed from your team. "
            f"It is still in your {settings.plural_collectible_name} inventory.",
            ephemeral=True,
        )

    @remove.autocomplete("futtydex")
    async def remove_futtydex_autocomplete(
        self, interaction: discord.Interaction[BallsDexBot], current: str
    ) -> list[app_commands.Choice[str]]:
        query = (
            TeamSlot.objects.filter(team__player__discord_id=interaction.user.id)
            .select_related("ball_instance__ball__position_configuration")
            .order_by("position")
        )
        if current:
            query = query.filter(ball_instance__ball__country__icontains=current)
        choices = []
        async for slot in query[:25]:
            card = slot.ball_instance
            choices.append(
                app_commands.Choice(
                    name=f"{slot.position.upper()} · #{card.pk:0X} {card.countryball.country}"[:100],
                    value=f"{card.pk:X}",
                )
            )
        return choices

    @app_commands.command(name="clear")
    async def clear(self, interaction: discord.Interaction[BallsDexBot]):
        """Clear your lineup while keeping all your cards."""
        player, _ = await Player.objects.aget_or_create(discord_id=interaction.user.id)
        count = await sync_to_async(clear_team, thread_sensitive=True)(player.pk)
        await interaction.response.send_message(
            f"Cleared your team ({count} "
            f"{settings.plural_collectible_name if count != 1 else settings.collectible_name} removed). "
            f"Your {settings.plural_collectible_name} inventory is unchanged.",
            ephemeral=True,
        )

    @app_commands.command(name="formation")
    @app_commands.choices(formation=FORMATION_CHOICES)
    async def formation(self, interaction: discord.Interaction[BallsDexBot], formation: str):
        """Change your team's formation while preserving compatible assigned cards."""
        player, _ = await Player.objects.aget_or_create(discord_id=interaction.user.id)
        try:
            retained = await sync_to_async(change_formation, thread_sensitive=True)(player.pk, formation)
        except TeamActionError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        await interaction.response.send_message(
            f"Formation changed to **{formation}**. Kept **{retained}/11** assigned players.", ephemeral=True
        )
