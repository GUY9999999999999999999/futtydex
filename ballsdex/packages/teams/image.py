"""Pillow renderer for saved Futtydex team lineups."""
from __future__ import annotations

import io
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .formations import role_for_slot, slots_for_formation

if TYPE_CHECKING:
    from bd_models.models import BallInstance

ROOT = Path(__file__).resolve().parents[3]
FONT_DIR = ROOT / "ballsdex" / "core" / "image_generator" / "src"

WIDTH, HEIGHT = 1500, 1000


def _font(name: str, size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(FONT_DIR / name), size)
    except OSError:
        return ImageFont.load_default()


def _text(
    draw: ImageDraw.ImageDraw,
    point: tuple[int, int],
    value: str,
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int] = (255, 255, 255),
    anchor: str = "mm",
    stroke: int = 2,
) -> None:
    draw.text(point, value, font=font, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=(10, 15, 25))


def _portrait(instance: BallInstance, size: int = 104) -> tuple[Image.Image, Image.Image | None]:
    """Load player portrait and optional special card icon badge."""
    special_icon = None
    try:
        if instance.special_card and getattr(instance, "specialcard", None) and instance.specialcard.icon:
            with Image.open(instance.specialcard.icon.path) as icon_source:
                special_icon = ImageOps.fit(icon_source.convert("RGBA"), (32, 32), method=Image.Resampling.LANCZOS)
    except (OSError, ValueError, AttributeError, NotImplementedError):
        pass

    try:
        with Image.open(instance.countryball.collection_card.path) as source:
            portrait = ImageOps.fit(source.convert("RGBA"), (size, size), method=Image.Resampling.LANCZOS)
    except (OSError, ValueError, AttributeError, NotImplementedError):
        portrait = Image.new("RGBA", (size, size), (30, 41, 59, 255))
        ImageDraw.Draw(portrait).text((size // 2, size // 2), "?", font=_font("OpenSans-Bold.ttf", 54), anchor="mm")
    
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    portrait.putalpha(mask)
    return portrait, special_icon


def generate_team_pitch_image(
    formation: str,
    assignments: dict[str, BallInstance],
    display_name: str,
) -> discord.File:
    """Render a pitch view with player portraits, names, Futtydex stats, rarity, and special icons."""
    image = Image.new("RGB", (WIDTH, HEIGHT), (14, 22, 38))
    draw = ImageDraw.Draw(image)

    # Pitch stripes, boundary, and markings with neon/ice-blue theme
    for index in range(10):
        x1 = int(index * WIDTH / 10)
        x2 = int((index + 1) * WIDTH / 10)
        draw.rectangle((x1, 112, x2, HEIGHT - 24), fill=(18, 28, 48) if index % 2 == 0 else (14, 22, 38))

    # Outer border and pitch lines
    draw.rounded_rectangle((24, 125, WIDTH - 24, HEIGHT - 26), radius=28, outline=(56, 189, 248), width=3)
    draw.line((WIDTH // 2, 126, WIDTH // 2, HEIGHT - 28), fill=(56, 189, 248), width=2)
    draw.ellipse(
        (WIDTH // 2 - 110, HEIGHT // 2 - 110, WIDTH // 2 + 110, HEIGHT // 2 + 110),
        outline=(56, 189, 248),
        width=2,
    )
    draw.rectangle((WIDTH // 2 - 220, 125, WIDTH // 2 + 220, 240), outline=(56, 189, 248), width=2)
    draw.rectangle((WIDTH // 2 - 220, HEIGHT - 140, WIDTH // 2 + 220, HEIGHT - 26), outline=(56, 189, 248), width=2)

    # Fonts
    title_font = _font("FjallaOne-Regular.ttf", 40)
    subtitle_font = _font("OpenSans-Semibold.ttf", 19)
    name_font = _font("OpenSans-Bold.ttf", 17)
    stat_font = _font("OpenSans-Semibold.ttf", 15)
    tiny_font = _font("OpenSans-Semibold.ttf", 13)

    # Header styling & positioning
    _text(draw, (45, 50), f"{display_name[:32].upper()}'S LINEUP", title_font, fill=(241, 245, 249), anchor="lm")
    _text(draw, (47, 88), f"TACTICAL FORMATION: {formation}", subtitle_font, fill=(56, 189, 248), anchor="lm", stroke=1)

    players = list(assignments.values())
    count = len(players)
    avg_attack = sum(player.attack for player in players) / count if count else 0
    avg_health = sum(player.health for player in players) / count if count else 0

    # Top-right stats container
    draw.rounded_rectangle((1050, 24, WIDTH - 32, 102), radius=14, fill=(24, 38, 64), outline=(56, 189, 248), width=2)
    
    _text(draw, (1145, 45), "TEAM ATK", tiny_font, (148, 163, 184), stroke=1)
    _text(draw, (1145, 76), f"{avg_attack:.1f}", _font("FjallaOne-Regular.ttf", 26), fill=(250, 204, 21), stroke=1)
    
    _text(draw, (1355, 45), "TEAM HP", tiny_font, (148, 163, 184), stroke=1)
    _text(draw, (1355, 76), f"{avg_health:.1f}", _font("FjallaOne-Regular.ttf", 26), fill=(74, 222, 128), stroke=1)

    # Row positioning adjustments
    rows = {"atk": 215, "mf": 425, "def": 635, "gk": 845}
    all_slots = slots_for_formation(formation)

    for slot in all_slots:
        role = role_for_slot(slot)
        row_slots = [candidate for candidate in all_slots if role_for_slot(candidate) == role]
        row_index = row_slots.index(slot)
        x = int(WIDTH * (row_index + 1) / (len(row_slots) + 1))
        y = rows[role]

        # Player node backdrop ring
        draw.ellipse((x - 62, y - 62, x + 62, y + 62), fill=(10, 16, 28), outline=(56, 189, 248), width=3)

        instance = assignments.get(slot)
        if instance is None:
            draw.ellipse((x - 52, y - 52, x + 52, y + 52), fill=(30, 41, 59), outline=(100, 116, 139), width=2)
            _text(draw, (x, y), "OPEN", subtitle_font, (148, 163, 184), stroke=1)
            _text(draw, (x, y + 71), slot.upper(), tiny_font, fill=(125, 211, 252), stroke=1)
        else:
            portrait, special_icon = _portrait(instance)
            image.paste(portrait, (x - 52, y - 52), portrait)
            portrait.close()
            
            # Overlay special icon badge if present on the upper-right of the portrait frame
            if special_icon:
                image.paste(special_icon, (x + 20, y - 52), special_icon)
                special_icon.close()

            draw.ellipse((x - 54, y - 54, x + 54, y + 54), outline=(250, 204, 21), width=3)

            # Display slot + rarity badge together below the node ring
            ball = instance.countryball
            rarity_str = str(ball.rarity) if hasattr(ball, "rarity") else ""
            slot_label = f"{slot.upper()} • {rarity_str}" if rarity_str else slot.upper()
            _text(draw, (x, y + 71), slot_label, tiny_font, fill=(125, 211, 252), stroke=1)

            name = (ball.short_name or ball.country).upper()
            current_font = name_font
            while draw.textbbox((0, 0), name, font=current_font)[2] > 210 and getattr(current_font, "size", 17) > 11:
                current_font = _font("OpenSans-Bold.ttf", getattr(current_font, "size", 17) - 1)

            _text(draw, (x, y + 93), name, current_font, fill=(248, 250, 252), stroke=2)
            _text(draw, (x, y + 114), f"ATK {instance.attack}  HP {instance.health}", stat_font, fill=(253, 224, 71), stroke=1)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    buffer.seek(0)
    image.close()
    return discord.File(buffer, filename="futtydex_team.png")