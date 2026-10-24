"""Шкала населения читается из одного объекта. Подмена дизайнера не требует другой логики."""

from pathlib import Path

from shapely.geometry import box

from agrokontur.geo.contours import Territory
from agrokontur.geo.municipal import map_areas, population_color, population_legend, population_paint
from agrokontur.geo.population_scale import POPULATION_SCALE, PopulationScale, ScaleStop

ROOT = Path(__file__).resolve().parents[1]
SCALE_COLORS = ("#7DCEA0", "#1E8C3A", "#E10600")


def _scale(**overrides) -> PopulationScale:
    base = dict(
        mode="log",
        zero_color="#111111",
        zero_label="ноль",
        unknown_swatch="#EEEEEE",
        unknown_label="пусто",
        flat_color="#222222",
        fill_opacity=0.5,
        legend_title="Заголовок",
        toggle_help="подсказка",
        stops=(ScaleStop(0.0, "#000000", "от {value}"), ScaleStop(1.0, "#FFFFFF", "до {value}")),
    )
    base.update(overrides)
    return PopulationScale(**base)


def _area() -> Territory:
    return Territory("municipality", "mo-1", "Один", "s", "d", box(0, 0, 1, 1))


def test_log_stops_and_thresholds_come_from_the_scale_object():
    log = _scale()
    assert population_color(1, [1, 100], log) == "#000000"
    assert population_color(100, [1, 100], log) == "#FFFFFF"
    assert population_color(10, [1, 100], log) == "#808080"
    assert population_color(0, [1, 100], log) == "#111111"
    assert population_color(None, [1, 100], log) is None
    assert population_color(5, [5], log) == "#222222"

    stepped = _scale(
        mode="thresholds",
        fill_opacity=0.4,
        stops=(
            ScaleStop(100, "#00AA00", "от {value}", opacity=0.3),
            ScaleStop(10_000, "#CC0000", "от {value}", opacity=0.8),
        ),
    )
    assert population_color(50, [50], stepped) == "#00AA00"
    assert population_color(100, [100], stepped) == "#00AA00"
    assert population_color(10_000, [10_000], stepped) == "#CC0000"
    paint = population_paint(10_000, [10_000], stepped)
    assert paint is not None and paint.opacity == 0.8
    legend = population_legend([10_000], stepped)
    assert legend[0] == {"color": "#111111", "label": "ноль"}
    assert {"color": "#CC0000", "label": "от 10 000"} in legend
    assert legend[-1]["label"] == "пусто"

    fills, lines, legend = map_areas([_area()], {"mo-1": 10_000}, True, stepped)
    assert lines["features"]
    props = fills["features"][0]["properties"]
    assert props["fill"] == "#CC0000"
    assert props["fill_opacity"] == 0.8
    assert legend[0]["label"] == "ноль"


def test_temporary_scale_is_gray_green_red_and_lives_in_one_file():
    assert POPULATION_SCALE.mode == "log"
    assert [stop.color for stop in POPULATION_SCALE.stops] == ["#7DCEA0", "#1E8C3A", "#E10600"]
    assert POPULATION_SCALE.zero_color == "#E4E4E4"
    text_by_path = {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in (ROOT / "src").rglob("*")
        if path.suffix in {".py", ".html", ".css", ".toml"} and path.name != "population_scale.py"
    }
    for path, text in text_by_path.items():
        for color in SCALE_COLORS:
            assert color not in text, path
    html = text_by_path["src/agrokontur/ui/map_component/frontend/index.html"]
    assert "population_style" in html
    assert "fill_opacity" in html
    assert POPULATION_SCALE.legend_title not in html
    screen = text_by_path["src/agrokontur/ui/screen.py"]
    assert "POPULATION_SCALE.toggle_help" in screen
    assert POPULATION_SCALE.legend_title not in screen
