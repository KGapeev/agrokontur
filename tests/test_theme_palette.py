"""Пункт 4: цвета экрана остаются в палитре main. Библиотечный CSS карты не входит в проверку."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "src" / "agrokontur" / "ui"
ALLOWED = {
    "f6f7f4",
    "ffffff",
    "fff",
    "4d5759",
    "b1ec52",
    "e4e4e4",
    "15408b",
    "9cd83c",
    "5858f8",
    "5fc9e5",
    "fcbc48",
    "f7f6f2",
    "f4f1ea",
}
HEX = re.compile(r"(?<![0-9A-Fa-f])#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})(?![0-9A-Fa-f])")
COLOR_FN = re.compile(r"(?<![a-z])(?:rgb|hsl|hsla|oklch)\(", re.IGNORECASE)


def _sources():
    files = [UI / "theme.css", UI / "screen.py", UI / "map_component" / "frontend" / "index.html"]
    for path in UI.rglob("*"):
        if path.suffix.lower() not in {".css", ".py", ".html"}:
            continue
        if "maplibre" in path.name:
            continue
        if path not in files:
            files.append(path)
    return files


def test_theme_toml_unchanged():
    import tomllib

    theme = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))["theme"]
    assert theme["base"] == "light"
    assert theme["primaryColor"] == "#B1EC52"
    assert theme["backgroundColor"] == "#F6F7F4"
    assert theme["secondaryBackgroundColor"] == "#FFFFFF"
    assert theme["textColor"] == "#4D5759"


def test_all_hex_colors_in_allowed_palette():
    found = set()
    for path in _sources():
        for match in HEX.findall(path.read_text(encoding="utf-8")):
            found.add(match.lower())
    assert found <= ALLOWED
    assert found


def test_no_new_color_functions():
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        cleaned = text.replace("rgba(0,0,0,0)", "").replace("rgba(0, 0, 0, 0)", "")
        assert COLOR_FN.search(cleaned) is None, path.name


def test_no_dark_scheme():
    for path in _sources():
        text = path.read_text(encoding="utf-8").lower()
        assert "prefers-color-scheme: dark" not in text
        assert "color-scheme: dark" not in text


def test_marker_colors_unchanged():
    from PIL import Image

    expected = {"suz": (252, 188, 72, 255), "vuz": (156, 216, 60, 255), "company": (88, 88, 248, 255)}
    root = UI / "assets" / "markers"
    for name, color in expected.items():
        image = Image.open(root / f"{name}.png").convert("RGBA")
        center = image.getpixel((image.size[0] // 2, image.size[1] // 2))
        assert center == color


def test_logo_is_the_supplied_sk_mark():
    ui = UI / "assets" / "logo-sk.png"
    brand = ROOT / "docs" / "brand" / "logo-sk.png"
    if not ui.is_file() or not brand.is_file():
        pytest.skip("нет файла логотипа")
    assert ui.read_bytes() == brand.read_bytes()
