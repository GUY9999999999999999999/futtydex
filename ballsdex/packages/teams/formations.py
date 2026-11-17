"""Formation and position helpers shared by team commands and rendering."""

from __future__ import annotations

from bd_models.models import positions_for_ball

ROLE_LABELS = {
    "gk": "Goalkeeper",
    "def": "Defender",
    "mf": "Midfielder",
    "atk": "Attacker",
}

ROLE_POSITION_VALUES = {
    "gk": "goalkeeper",
    "def": "defender",
    "mf": "midfielder",
    "atk": "attacker",
}

FORMATION_COUNTS: dict[str, tuple[int, int, int]] = {
    "4-3-3": (4, 3, 3),
    "4-4-2": (4, 4, 2),
    "3-5-2": (3, 5, 2),
    "3-4-3": (3, 4, 3),
    "5-3-2": (5, 3, 2),
    "4-2-3-1": (4, 5, 1),
}

DEFAULT_FORMATION = "4-3-3"


def slots_for_formation(formation: str) -> tuple[str, ...]:
    """Return stable slot IDs for a formation, with goalkeeper first."""
    defenders, midfielders, attackers = FORMATION_COUNTS.get(formation, FORMATION_COUNTS[DEFAULT_FORMATION])
    return (
        "gk",
        *(f"def{i}" for i in range(1, defenders + 1)),
        *(f"mf{i}" for i in range(1, midfielders + 1)),
        *(f"atk{i}" for i in range(1, attackers + 1)),
    )


def role_for_slot(slot: str) -> str:
    if slot == "gk":
        return "gk"
    for prefix in ("def", "mf", "atk"):
        if slot.startswith(prefix):
            return prefix
    raise ValueError(f"Unknown formation slot: {slot}")


def roles_for_ball(ball: object) -> set[str]:
    """Translate a ball's PositionConfiguration values into supported lineup roles."""
    ball_id = getattr(ball, "pk", None)
    if ball_id is None:
        ball_id = getattr(ball, "ball_id", None)
    raw_positions = positions_for_ball(ball_id) if ball_id is not None else []
    normalized = {str(position).strip().casefold() for position in raw_positions}
    aliases = {
        "goalkeeper": "gk",
        "gk": "gk",
        "defender": "def",
        "def": "def",
        "defence": "def",
        "defense": "def",
        "midfielder": "mf",
        "midfield": "mf",
        "mf": "mf",
        "attacker": "atk",
        "attack": "atk",
        "atk": "atk",
    }
    return {aliases[position] for position in normalized if position in aliases}


def format_role(role: str) -> str:
    return ROLE_LABELS.get(role, role.title())
