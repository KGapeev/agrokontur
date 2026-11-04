"""Знаки карты. Логотип шапки — переданный файл, его скрипт не перерисовывает."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "src" / "agrokontur" / "ui" / "assets" / "fonts" / "Manrope.ttf"
MARKERS = ROOT / "src" / "agrokontur" / "ui" / "assets" / "markers"
LOGO = ROOT / "src" / "agrokontur" / "ui" / "assets" / "logo-sk.png"
BRAND = ROOT / "docs" / "brand" / "logo-sk.png"

GRAPHITE = "#4D5759"


def _letter(draw: ImageDraw.ImageDraw, canvas: int, text: str, fill: str, font: ImageFont.FreeTypeFont) -> None:
    box = draw.textbbox((0, 0), text, font=font)
    width = box[2] - box[0]
    height = box[3] - box[1]
    x = (canvas - width) / 2 - box[0]
    y = (canvas - height) / 2 - box[1] - 1
    draw.text((x, y), text, fill=fill, font=font)


def _base() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    return image, ImageDraw.Draw(image)


def _school_marker() -> None:
    """Шестиугольник #237F99 (--ak-cyan-700) и белая «Ш».

    Графитовая линия по самому циану почти не видна. Белое кольцо лежит между
    шестиугольником и тонкой внешней линией, поэтому ореол есть и без слоя «Население».
    """

    import math

    image, draw = _base()
    draw.ellipse((2, 2, 61, 61), fill="#FFFFFF", outline=GRAPHITE, width=3)
    radius = 18
    points = []
    for step in range(6):
        angle = math.radians(-90 + step * 60)
        points.append((32 + radius * math.cos(angle), 32 + radius * math.sin(angle)))
    draw.polygon(points, fill="#237F99")
    _letter(draw, 64, "Ш", "#FFFFFF", ImageFont.truetype(FONT, 18))
    image.save(MARKERS / "school.png")


def build() -> None:
    MARKERS.mkdir(parents=True, exist_ok=True)
    font = ImageFont.truetype(FONT, 30)
    image, draw = _base()
    draw.ellipse((3, 3, 60, 60), fill="#FCBC48", outline=GRAPHITE, width=4)
    _letter(draw, 64, "С", GRAPHITE, font)
    image.save(MARKERS / "suz.png")

    image, draw = _base()
    draw.polygon([(32, 3), (61, 32), (32, 61), (3, 32)], fill="#9CD83C", outline=GRAPHITE, width=4)
    _letter(draw, 64, "В", GRAPHITE, font)
    image.save(MARKERS / "vuz.png")

    image, draw = _base()
    draw.rounded_rectangle((4, 4, 59, 59), radius=6, fill="#5858F8", outline=GRAPHITE, width=4)
    _letter(draw, 64, "К", "#FFFFFF", font)
    image.save(MARKERS / "company.png")

    _school_marker()

    BRAND.parent.mkdir(parents=True, exist_ok=True)
    if not BRAND.is_file():
        raise FileNotFoundError("нет исходного логотипа docs/brand/logo-sk.png")
    LOGO.write_bytes(BRAND.read_bytes())


if __name__ == "__main__":
    build()
