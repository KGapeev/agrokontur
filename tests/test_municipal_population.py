"""Муниципальный округ режет тот же срез, что и остальные фильтры. Население красится логарифмом."""

from pathlib import Path

from shapely.geometry import Point
from shapely.ops import unary_union

from agrokontur.domain.models import Filters, Org, Selection
from agrokontur.domain.populations import populations
from agrokontur.geo.contours import catalog
from agrokontur.geo.municipal import assign_municipalities, map_areas, match_population, population_color
from agrokontur.geo.population_scale import POPULATION_SCALE
from agrokontur.ingest.population import read_population_file
from agrokontur.ui.screen import _areas_for
from agrokontur.ui.view import build_slice, resolve_territory


def test_every_municipal_polygon_is_valid_and_a_region_draws_them():
    book = catalog()
    assert len(book.municipalities) >= 2000
    assert all(item.geom is not None and item.geom.is_valid and not item.geom.is_empty for item in book.municipalities)
    subject = book.match_subject("Московская область")
    assert subject is not None
    areas = book.municipalities_of(subject.code)
    assert len(areas) >= 20
    geoms = [item.geom for item in areas]
    covered = unary_union(geoms)
    assert sum(geom.area for geom in geoms) <= covered.area * 1.02
    _selection, outline_geoms, token, title, note = resolve_territory(book, subject.district_code, subject.code, None)
    view = build_slice(
        [],
        [],
        _selection,
        Filters(),
        geoms=outline_geoms,
        fit_token=token,
        territory_name=title,
        contour_note=note,
        show_revenue=False,
        show_profit=False,
        show_headcount=False,
    )
    assert view.outline["features"]
    fills, lines, legend = map_areas(areas, {}, False)
    assert lines["features"]
    assert fills["features"] == []
    assert legend == []
    assert len(_areas_for(book, _selection)) == len(areas)


def test_municipal_filter_keeps_one_slice():
    book = catalog()
    subject = book.match_subject("Московская область")
    area = book.municipalities_of(subject.code)[0]
    point = area.geom.representative_point()
    inside = Org(
        row_id="co-in",
        type="company",
        name="Внутри",
        address="Московская область, ул. Полевая, д. 1",
        status="on_map",
        subject_code=subject.code,
        subject_name=subject.name,
        municipal_code=area.code,
        municipal_name=area.name,
        lat=point.y,
        lon=point.x,
    )
    outside = Org(
        row_id="co-out",
        type="company",
        name="Снаружи",
        address="Московская область, ул. Полевая, д. 2",
        status="on_map",
        subject_code=subject.code,
        subject_name=subject.name,
        municipal_code="mo-other",
        lat=0,
        lon=0,
    )
    selection = Selection(subject_codes={subject.code}, municipal_code=area.code, municipal_name=area.name)
    view = build_slice(
        [inside, outside],
        [],
        selection,
        Filters(),
        geoms=[area.geom],
        fit_token=f"municipal:{area.code}",
        territory_name="округ",
        contour_note="",
        show_revenue=True,
        show_profit=True,
        show_headcount=True,
    )
    assert [org.row_id for org in view.pops.registry] == ["co-in"]
    assert view.header.company_registry == 1
    assert len(view.points["company"]["features"]) == 1
    assert populations([inside, outside], selection).territorial == [inside]


def test_point_falls_into_the_municipal_polygon():
    book = catalog()
    subject = book.match_subject("Московская область")
    area = book.municipalities_of(subject.code)[0]
    point = area.geom.representative_point()
    org = Org(
        row_id="co-point",
        type="company",
        name="Точка",
        address="Московская область, ул. Полевая, д. 1",
        status="no_building",
        subject_code=subject.code,
        lat=point.y,
        lon=point.x,
    )
    assign_municipalities([org], book)
    assert org.municipal_code == area.code
    assert Point(point.x, point.y).within(area.geom)


def test_population_file_colors_the_scale_and_matches_polygons():
    rows = read_population_file(Path("data/raw/BUL_MO_2024.db"))
    assert len(rows) >= 2400
    book = catalog()
    matched = match_population(book.municipalities, rows, book)
    assert len(matched) == 2328
    assert len(book.municipalities) - len(matched) == 13
    positives = [value for value in matched.values() if value > 0]
    assert population_color(0, positives) == POPULATION_SCALE.zero_color
    assert population_color(1, positives) == POPULATION_SCALE.stops[0].color
    assert population_color(500_000, positives) == POPULATION_SCALE.stops[-1].color
    assert population_color(None, positives) is None
    areas = book.municipalities_of(book.match_subject("Московская область").code)
    local = match_population(areas, rows, book)
    fills, lines, legend = map_areas(areas, local, True)
    assert lines["features"]
    assert any("fill" in feature["properties"] for feature in fills["features"])
    assert legend[0]["label"].startswith(POPULATION_SCALE.stops[-1].label)
    assert any(item["label"].startswith(POPULATION_SCALE.zero_label) for item in legend)
    assert legend[-1].get("pattern") == "hatch"
    painted = next(feature for feature in fills["features"] if "fill" in feature["properties"])
    assert painted["properties"]["fill_opacity"] == POPULATION_SCALE.fill_opacity
    assert painted["properties"]["residents"] == painted["properties"]["population"]
    missing = next(feature for feature in fills["features"] if feature["properties"].get("hatch") == 1)
    assert missing["properties"]["residents"] is None
    assert any(item["label"].startswith("нет данных") and item.get("pattern") == "hatch" for item in legend)


def test_screen_reads_sqlite_not_the_company_workbook():
    screen = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    view = Path("src/agrokontur/ui/view.py").read_text(encoding="utf-8")
    assert "read_excel" not in screen
    assert "load_companies" not in screen
    assert "read_excel" not in view
    assert "Население" in screen
    assert "Муниципальный округ" in screen
    assert "Нет данных о населении" in screen
