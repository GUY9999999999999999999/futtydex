"""Transactional team editing helpers."""

from __future__ import annotations

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from bd_models.models import BallInstance, Team, TeamSlot
from settings.models import settings

from .formations import DEFAULT_FORMATION, FORMATION_COUNTS, role_for_slot, roles_for_ball, slots_for_formation


class TeamActionError(ValueError):
    """A safe, user-facing team operation error."""


def _get_or_create_locked_team(player_id: int) -> Team:
    team, _ = Team.objects.get_or_create(player_id=player_id, defaults={"formation": DEFAULT_FORMATION})
    return Team.objects.select_for_update().get(pk=team.pk)


@transaction.atomic
def assign_card(player_id: int, ball_id: int, requested_slot: str) -> tuple[str, BallInstance]:
    """Assign an owned Futtydex to the requested compatible formation slot."""
    team = _get_or_create_locked_team(player_id)
    try:
        card = (
            BallInstance.objects.select_for_update(of=("self",))
            .select_related("ball__position_configuration", "special")
            .get(pk=ball_id, player_id=player_id)
        )
    except BallInstance.DoesNotExist as exc:
        raise TeamActionError(f"That {settings.collectible_name} is no longer in your inventory.") from exc

    if TeamSlot.objects.filter(ball_instance_id=card.pk).exists():
        raise TeamActionError(f"That {settings.collectible_name} is already assigned to a team. Remove it first.")
    if TeamSlot.objects.filter(team=team, ball_instance__ball_id=card.ball_id).exists():
        raise TeamActionError(
            f"Your team already contains another instance of that {settings.collectible_name}. "
            "You can only use one copy of each Futtydex, even if you own multiple instances."
        )
    if card.locked and card.locked + timedelta(minutes=30) > timezone.now():
        raise TeamActionError(
            f"That {settings.collectible_name} is temporarily locked by another action. Try again shortly."
        )

    supported_roles = roles_for_ball(card.countryball)
    if not supported_roles:
        raise TeamActionError(f"That {settings.collectible_name} does not have a football position assigned to it.")

    formation_slots = slots_for_formation(team.formation)
    if requested_slot not in formation_slots:
        raise TeamActionError(
            f"{requested_slot.upper()} is not a position in your current {team.formation} formation."
        )
    if TeamSlot.objects.filter(team=team, position=requested_slot).exists():
        raise TeamActionError(
            f"The {requested_slot.upper()} slot is already occupied. "
            f"Remove its current {settings.collectible_name} first."
        )
    requested_role = role_for_slot(requested_slot)
    if requested_role not in supported_roles:
        raise TeamActionError(
            f"That {settings.collectible_name} cannot play as a {requested_role.upper()}."
        )

    try:
        TeamSlot.objects.create(team=team, position=requested_slot, ball_instance=card)
    except IntegrityError as exc:
        raise TeamActionError(
            f"That {settings.collectible_name} or position was assigned by another command. Please try again."
        ) from exc

    team.save(update_fields=("updated_at",))
    return requested_slot, card


@transaction.atomic
def remove_card(player_id: int, ball_id: int) -> bool:
    team = Team.objects.select_for_update().filter(player_id=player_id).first()
    if not team:
        return False
    deleted, _ = TeamSlot.objects.filter(team=team, ball_instance_id=ball_id).delete()
    if deleted:
        team.save(update_fields=("updated_at",))
    return bool(deleted)


@transaction.atomic
def clear_team(player_id: int) -> int:
    team = Team.objects.select_for_update().filter(player_id=player_id).first()
    if not team:
        return 0
    count, _ = TeamSlot.objects.filter(team=team).delete()
    team.save(update_fields=("updated_at",))
    return count


def _find_formation_assignment(cards: list[BallInstance], formation: str) -> dict[int, str] | None:
    """Find compatible slots for all cards without silently dropping anyone."""
    slots = slots_for_formation(formation)
    slot_roles = {slot: role_for_slot(slot) for slot in slots}
    candidates: list[tuple[BallInstance, tuple[str, ...]]] = []
    for card in cards:
        supported = roles_for_ball(card.countryball)
        choices = tuple(slot for slot in slots if slot_roles[slot] in supported)
        if not choices:
            return None
        candidates.append((card, choices))
    candidates.sort(key=lambda item: len(item[1]))

    occupied: set[str] = set()
    assignment: dict[int, str] = {}

    def search(index: int) -> bool:
        if index >= len(candidates):
            return True
        card, choices = candidates[index]
        for slot in choices:
            if slot in occupied:
                continue
            occupied.add(slot)
            assignment[card.pk] = slot
            if search(index + 1):
                return True
            occupied.remove(slot)
            assignment.pop(card.pk, None)
        return False

    return assignment if search(0) else None


@transaction.atomic
def change_formation(player_id: int, formation: str) -> int:
    if formation not in FORMATION_COUNTS:
        raise TeamActionError("That formation is not supported.")
    team = _get_or_create_locked_team(player_id)
    current_slots = list(
        TeamSlot.objects.select_for_update(of=("self",))
        .filter(team=team)
        .select_related("ball_instance", "ball_instance__ball__position_configuration")
    )
    cards = [slot.ball_instance for slot in current_slots if not slot.ball_instance.deleted]
    assignment = _find_formation_assignment(cards, formation)
    if assignment is None:
        raise TeamActionError(
            "Your current players do not fit that formation. Remove incompatible players first, then try again."
        )

    TeamSlot.objects.filter(team=team).delete()
    team.formation = formation
    team.save(update_fields=("formation", "updated_at"))
    for card in cards:
        TeamSlot.objects.create(team=team, position=assignment[card.pk], ball_instance=card)
    return len(cards)


@transaction.atomic
def save_autobuilt_team(player_id: int, formation: str, assignments: list[tuple[int, str]]) -> int:
    """Atomically replace a team with a validated, unique starting XI."""
    if formation not in FORMATION_COUNTS:
        raise TeamActionError("That formation is not supported.")

    required_slots = set(slots_for_formation(formation))
    assigned_slots = {slot for _, slot in assignments}
    card_ids = [card_id for card_id, _ in assignments]
    if len(assignments) != 11 or len(set(card_ids)) != 11 or assigned_slots != required_slots:
        raise TeamActionError("The automatic lineup was incomplete. Nothing was changed; please try again.")

    team = _get_or_create_locked_team(player_id)
    cards = list(
        BallInstance.objects.select_for_update(of=("self",))
        .select_related("ball__position_configuration", "special")
        .filter(pk__in=card_ids, player_id=player_id)
    )
    cards_by_id = {card.pk: card for card in cards}
    if len(cards_by_id) != 11:
        raise TeamActionError(
            f"One or more {settings.plural_collectible_name} changed while the team was being built. Please try again."
        )
    if len({card.ball_id for card in cards}) != 11:
        raise TeamActionError("Your automatic lineup selected duplicate copies of the same Futtydex.")

    now = timezone.now()
    if any(card.locked and card.locked + timedelta(minutes=30) > now for card in cards):
        raise TeamActionError(
            f"One or more selected {settings.plural_collectible_name} are locked by another action. "
            "Wait for that action to finish, then rebuild."
        )

    if TeamSlot.objects.filter(ball_instance_id__in=card_ids).exclude(team=team).exists():
        raise TeamActionError(f"One of those {settings.plural_collectible_name} is already assigned to another team.")

    for card_id, slot in assignments:
        if role_for_slot(slot) not in roles_for_ball(cards_by_id[card_id].countryball):
            raise TeamActionError("The automatic lineup included an incompatible position. Nothing was changed.")

    TeamSlot.objects.filter(team=team).delete()
    team.formation = formation
    team.save(update_fields=("formation", "updated_at"))
    TeamSlot.objects.bulk_create(
        [TeamSlot(team=team, position=slot, ball_instance_id=card_id) for card_id, slot in assignments]
    )
    return 11


def auto_build_assignments(cards: list[BallInstance], formation: str) -> list[tuple[int, str]]:
    """Choose the strongest legal XI using a maximum-weight slot/card assignment."""
    slots = slots_for_formation(formation)
    if len(cards) < len(slots):
        return []

    # Only one instance of each base Futtydex can be used. Keep the strongest owned copy.
    unique_cards: dict[int, BallInstance] = {}
    for card in cards:
        previous = unique_cards.get(card.ball_id)
        if previous is None or (card.attack + card.health, -card.pk) > (
            previous.attack + previous.health,
            -previous.pk,
        ):
            unique_cards[card.ball_id] = card
    cards = list(unique_cards.values())
    if len(cards) < len(slots):
        return []

    unique_rarities = sorted({float(card.countryball.rarity) for card in cards})
    rarity_rank = {rarity: len(unique_rarities) - index for index, rarity in enumerate(unique_rarities)}
    tie_break_ceiling = len(slots) * (len(unique_rarities) * 12 + 1)
    stat_weight = tie_break_ceiling + 1

    roles_by_card = [roles_for_ball(card.countryball) for card in cards]
    eligible_weights: list[list[int | None]] = []
    max_weight = 0

    def stat_score(card: BallInstance, role: str) -> float:
        if role == "atk":
            return card.attack * 1.15 + card.health * 0.85
        if role == "mf":
            return card.attack + card.health
        return card.attack * 0.85 + card.health * 1.15

    for slot in slots:
        role = role_for_slot(slot)
        row: list[int | None] = []
        for card, supported_roles in zip(cards, roles_by_card):
            if role not in supported_roles:
                row.append(None)
                continue
            stat_units = round(stat_score(card, role) * 20)
            weight = (
                stat_units * stat_weight
                + rarity_rank[float(card.countryball.rarity)] * 12
                + int(card.special_id is not None)
            )
            row.append(weight)
            max_weight = max(max_weight, weight)
        eligible_weights.append(row)

    if max_weight == 0:
        return []

    invalid_cost = 10**30
    infinity = 10**60
    costs = [
        [invalid_cost if weight is None else max_weight - weight for weight in row]
        for row in eligible_weights
    ]

    # Hungarian algorithm; a formation has just eleven rows even for large inventories.
    row_count, column_count = len(costs), len(cards)
    u = [0] * (row_count + 1)
    v = [0] * (column_count + 1)
    matched_row = [0] * (column_count + 1)
    previous_column = [0] * (column_count + 1)

    for row_index in range(1, row_count + 1):
        matched_row[0] = row_index
        min_cost = [infinity] * (column_count + 1)
        used = [False] * (column_count + 1)
        current_column = 0
        while True:
            used[current_column] = True
            current_row = matched_row[current_column]
            delta = infinity
            next_column = 0
            for column in range(1, column_count + 1):
                if used[column]:
                    continue
                reduced_cost = costs[current_row - 1][column - 1] - u[current_row] - v[column]
                if reduced_cost < min_cost[column]:
                    min_cost[column] = reduced_cost
                    previous_column[column] = current_column
                if min_cost[column] < delta:
                    delta = min_cost[column]
                    next_column = column

            for column in range(column_count + 1):
                if used[column]:
                    u[matched_row[column]] += delta
                    v[column] -= delta
                else:
                    min_cost[column] -= delta
            current_column = next_column
            if matched_row[current_column] == 0:
                break

        while True:
            next_column = previous_column[current_column]
            matched_row[current_column] = matched_row[next_column]
            current_column = next_column
            if current_column == 0:
                break

    assigned_columns = [-1] * row_count
    for column in range(1, column_count + 1):
        if matched_row[column]:
            assigned_columns[matched_row[column] - 1] = column - 1

    assignments: list[tuple[int, str]] = []
    for slot_index, card_index in enumerate(assigned_columns):
        if card_index < 0 or eligible_weights[slot_index][card_index] is None:
            return []
        assignments.append((cards[card_index].pk, slots[slot_index]))
    return assignments
