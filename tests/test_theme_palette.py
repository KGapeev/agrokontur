"""Пункт 4: цвета экрана остаются в палитре main. Библиотечный CSS карты не входит в проверку."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "src" / "agrokontur" / "ui"
# Палитра раздела 8 плюс производные токены docs/team/design-brief-redesign.md.
# Фиолетовый #9430FC только как зарезервированная переменная, не на кнопках и метках.
# Пять цветов темы (config.toml и граница) и цвета меток карты. Производные hex и фиолетовый убраны.
ALLOWED = {
    "f6f7f4",
    "ffffff",
    "fff",
    "4d5759",
    "b1ec52",
    "e4e4e4",
    "9cd83c",
    "5858f8",
    "5fc9e5",
    "fcbc48",
    # Тёмный циан метки школы: белая «Ш» на нём даёт контраст не ниже 4,5:1.
    "237f99",
}
ALLOWED_RGBA = {
    (0.0, 0.0, 0.0, 0.0),
    (77.0, 87.0, 89.0, 0.06),
    (77.0, 87.0, 89.0, 0.12),
    (77.0, 87.0, 89.0, 0.25),
    (88.0, 88.0, 248.0, 0.35),
    (255.0, 255.0, 255.0, 0.6),
    (255.0, 255.0, 255.0, 0.92),
    (255.0, 255.0, 255.0, 0.55),
}
RGBA = re.compile(
    r"rgba\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)\s*\)",
    re.IGNORECASE,
)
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
        for match in RGBA.finditer(text):
            got = tuple(round(float(part), 2) for part in match.groups())
            assert got in ALLOWED_RGBA, (path.name, match.group(0))
        cleaned = RGBA.sub("", text)
        assert COLOR_FN.search(cleaned) is None, path.name


def test_purple_stays_off_buttons_markers_and_charts():
    css = (UI / "theme.css").read_text(encoding="utf-8").lower()
    assert "9430fc" not in css
    blob = "\n".join(
        path.read_text(encoding="utf-8").lower()
        for path in (
            UI / "screen.py",
            UI / "charts.py",
            UI / "map_component" / "frontend" / "index.html",
        )
    )
    assert "9430fc" not in blob
    assert "box-shadow: none" not in css


def test_no_dark_scheme():
    for path in _sources():
        text = path.read_text(encoding="utf-8").lower()
        assert "prefers-color-scheme: dark" not in text
        assert "color-scheme: dark" not in text


def test_school_marker_keeps_hexagon_letter_and_a_white_halo():
    from PIL import Image

    image = Image.open(UI / "assets" / "markers" / "school.png").convert("RGBA")
    assert image.getpixel((32, 32))[:3] == (0x23, 0x7F, 0x99)
    assert image.getpixel((32, 6))[:3] == (255, 255, 255)
    page = (UI / "map_component" / "frontend" / "index.html").read_text(encoding="utf-8")
    ring = page.split('id: "school-cluster-ring"', 1)[1].split("map.addLayer", 1)[0]
    fill = page.split('id: "school-cluster",', 1)[1].split("map.addLayer", 1)[0]
    assert '"circle-color": "#FFFFFF"' in ring
    assert '["step", ["get", "point_count"], 19, 10, 23, 50, 29]' in ring
    assert '"circle-stroke-color": "#4D5759"' in ring
    assert '"circle-stroke-width": 1' in ring
    assert '"circle-color": "#237F99"' in fill
    assert '["step", ["get", "point_count"], 16, 10, 20, 50, 26]' in fill
    assert '"circle-stroke-width": 0' in fill
    assert "Noto Sans Bold" in page
    assert "school-cluster-count" in page
    count = page.split("school-cluster-count", 1)[1][:700]
    assert "text-halo" not in count
    assert "? 14 : 13" in page
    assert "KIND_STROKE_WIDTH[kind]" in page
    assert "--ak-cyan-700: #237F99" in (UI / "theme.css").read_text(encoding="utf-8")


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
