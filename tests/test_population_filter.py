"""Фильтр численности оставляет на карте, в сводке и в таблице только точки внутри подходящих территорий."""

from shapely.geometry import box

from agrokontur.domain.models import Filters, Org, Selection
from agrokontur.geo.contours import Territory
from agrokontur.geo.population_filter import (
    BANDS,
    apply_population_filter,
    bands_covering,
    edge_pair,
    filter_active,
    span_of,
    values_of,
)
from agrokontur.geo.population_scale import POPULATION_SCALE
from agrokontur.ui.view import build_slice, territory_table_rows

PALETTE = {
    1: "#D2E6B7",
    1000: "#B2D88E",
    5000: "#8EC661",
    10_000: "#A4AB34",
    25_000: "#C18201",
    50_000: "#CB5B25",
    100_000: "#C92A28",
    500_000: "#B3012C",
}


def _org(row_id: str, type_: str, lon: float, lat: float, subject: str = "s") -> Org:
    return Org(
        row_id=row_id,
        type=type_,
        name=row_id,
        address="ул. Полевая, д. 1",
        status="on_map",
        subject_code=subject,
        subject_name=subject,
        lat=lat,
        lon=lon,
        precision="building",
    )


def _world():
    small = Territory("municipal", "mo-small", "Малый", "s", "south", box(0, 0, 1, 1))
    big = Territory("municipal", "mo-big", "Большой", "s", "south", box(2, 2, 3, 3))
    unknown = Territory("municipal", "mo-empty", "Пустой", "s", "south", box(4, 4, 5, 5))
    matched = {"mo-small": 800, "mo-big": 80_000}
    orgs = [
        _org("co-small", "company", 0.5, 0.5),
        _org("co-big", "company", 2.5, 2.5),
        _org("school-small", "school", 0.2, 0.2),
        _org("vuz-big", "vuz", 2.2, 2.2),
        _org("co-none", "company", 9, 9),
        Org(
            row_id="co-nocoord",
            type="company",
            name="без точки",
            address="ул. Полевая, д. 2",
            status="no_building",
            subject_code="s",
            subject_name="s",
        ),
    ]
    return [small, big, unknown], matched, orgs


def test_slider_and_classes_stay_on_one_range():
    assert values_of("0", "50 тыс.") == (0, 50_000)
    assert bands_covering(0, 50_000) == ["до 1 тыс.", "1–5", "5–10", "10–25", "25–50"]
    assert edge_pair(0, 50_000) == ("0", "50 тыс.")
    assert span_of(["до 1 тыс.", "25–50"]) == (0, 50_000)
    assert bands_covering(*span_of(["до 1 тыс.", "25–50"])) == bands_covering(0, 50_000)
    assert filter_active(0, None) is False
    assert filter_active(0, 50_000) is True
    assert [band.label for band in BANDS] == [
        "до 1 тыс.",
        "1–5",
        "5–10",
        "10–25",
        "25–50",
        "50–100",
        "100–500",
        "от 500 тыс.",
    ]


def test_population_filter_limits_map_summary_and_table():
    areas, matched, orgs = _world()
    cut = apply_population_filter(orgs, areas, matched, 0, 50_000)
    assert cut.active
    assert cut.territories_in == 1 and cut.territories_out == 2
    assert {org.row_id for org in cut.orgs} == {"co-small", "school-small"}
    assert cut.orgs_in == 2 and cut.orgs_out == 4
    assert "вне фильтра 4" in cut.caption
    view = build_slice(
        cut.orgs,
        [],
        Selection(subject_codes={"s"}),
        Filters(types_on={"suz", "vuz", "company", "school"}),
        geoms=[areas[0].geom],
        fit_token="subject:s",
        territory_name="срез",
        contour_note="",
        show_revenue=False,
        show_profit=False,
        show_headcount=False,
    )
    assert view.header.company_registry == 1
    assert view.header.company_map == 1
    assert [item["properties"]["row_id"] for item in view.points["company"]["features"]] == ["co-small"]
    assert [item["properties"]["row_id"] for item in view.points["school"]["features"]] == ["school-small"]
    assert view.points["vuz"]["features"] == []
    table = territory_table_rows(view)
    assert sum(row["Компании"] for row in table) == 1
    assert sum(row["Школы"] for row in table) == 1
    assert sum(row["Вузы"] for row in table) == 0

    opened = apply_population_filter(orgs, areas, matched, 0, None)
    assert opened.active is False
    assert len(opened.orgs) == len(orgs)


def test_designer_palette_replaces_intermediate_steps():
    assert POPULATION_SCALE.unknown_swatch == "#8B9293"
    assert POPULATION_SCALE.zero_color == "#E6E7E8"
    assert {stop.at: stop.color for stop in POPULATION_SCALE.stops} == PALETTE
