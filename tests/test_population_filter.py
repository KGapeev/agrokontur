"""Фильтр численности оставляет на карте, в сводке и в таблице только точки внутри подходящих территорий."""

import logging

from shapely.geometry import box
from streamlit.testing.v1 import AppTest

from agrokontur.domain.metrics import build_header
from agrokontur.domain.models import Filters, Org, Selection
from agrokontur.domain.populations import populations
from agrokontur.export.book import build_workbook
from agrokontur.geo.contours import Territory
from agrokontur.geo.population_filter import (
    BANDS,
    FILL_WHEN_NARROWED,
    apply_population_filter,
    bands_covering,
    edge_pair,
    filter_active,
    show_population_fill,
    span_of,
    values_of,
)
from agrokontur.geo.population_scale import POPULATION_SCALE
from agrokontur.ui.view import build_slice, focus_population, territory_table_rows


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
    assert bands_covering(0, 50_000) == [
        "0 — не живут",
        "до 1 тыс.",
        "1–5 тыс.",
        "5–10 тыс.",
        "10–25 тыс.",
        "25–50 тыс.",
    ]
    assert edge_pair(0, 50_000) == ("0", "50 тыс.")
    assert span_of(["до 1 тыс.", "25–50 тыс."]) == (1, 50_000)
    assert bands_covering(*span_of(["до 1 тыс.", "25–50 тыс."])) == bands_covering(1, 50_000)
    assert span_of(["0 — не живут"]) == (0, 1)
    assert "0 — не живут" not in bands_covering(1, 1_000)
    assert filter_active(0, None) is False
    assert filter_active(0, 50_000) is True
    assert POPULATION_SCALE.zero_label in {band.label for band in BANDS}
    assert {stop.label for stop in POPULATION_SCALE.stops} <= {band.label for band in BANDS}
    assert [band.label for band in BANDS] == [
        "0 — не живут",
        "до 1 тыс.",
        "1–5 тыс.",
        "5–10 тыс.",
        "10–25 тыс.",
        "25–50 тыс.",
        "50–100 тыс.",
        "100–500 тыс.",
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


def test_open_end_and_empty_classes_do_not_silently_drop_everything():
    assert values_of("и выше", "и выше") == (500_000, None)
    assert filter_active(500_000, None) is True
    assert bands_covering(500_000, None) == ["от 500 тыс."]
    assert span_of([]) == (0, None)
    assert filter_active(*span_of([])) is False


def test_narrow_filter_keeps_honest_share_and_names_the_drops():
    areas, matched, orgs = _world()
    bare = Territory("municipal", "mo-bare", "Без числа", "s", "south", box(6, 6, 7, 7))
    areas.append(bare)
    orgs.append(_org("co-bare", "company", 6.2, 6.2))
    orgs.append(_org("co-sev", "company", 8, 8, subject="sevastopol"))
    cut = apply_population_filter(orgs, areas, matched, 0, 50_000, {"sevastopol"})
    assert cut.orgs_no_coordinates == 1
    assert cut.orgs_no_mo_polygons == 1
    assert cut.orgs_mo_no_data == 1
    assert cut.areas_no_data >= 1
    assert "без координат" in cut.caption
    assert "субъект без полигонов МО" in cut.caption
    assert "без данных о населении" in cut.caption
    view = build_slice(
        orgs,
        [],
        Selection(subject_codes={"s", "sevastopol"}),
        Filters(),
        geoms=[areas[0].geom],
        fit_token="district:south",
        territory_name="срез",
        contour_note="",
        show_revenue=False,
        show_profit=False,
        show_headcount=False,
    )
    focus_population(view, {org.row_id for org in cut.orgs}, [])
    assert view.header.company_registry > view.header.company_map
    assert view.header.share_text != "100,0 %"
    assert any(org.row_id == "co-nocoord" for org in view.pops.quality)
    assert [item["properties"]["row_id"] for item in view.points["company"]["features"]] == ["co-small"]


def test_owner_keeps_fill_when_the_population_toggle_is_off():
    assert FILL_WHEN_NARROWED is True
    assert show_population_fill(False, True) is True
    assert show_population_fill(False, False) is False
    assert show_population_fill(True, False) is True


def test_school_is_outside_education_filters_and_the_map_share():
    school = _org("school-1", "school", 0.2, 0.2)
    school.kind = ""
    college = _org("suz-1", "suz", 0.3, 0.3)
    college.kind = "Колледж"
    company = _org("co-1", "company", 0.4, 0.4)
    off = _org("co-2", "company", 0.5, 0.5)
    off.status = "no_building"
    off.lat = None
    selection = Selection(subject_codes={"s"})
    filters = Filters(types_on={"suz", "vuz", "company", "school"}, kinds={"Колледж"})
    pops = populations([school, college, company, off], selection, filters)
    assert {org.row_id for org in pops.registry} == {"school-1", "suz-1", "co-1", "co-2"}
    header = build_header(
        pops.registry,
        [school, college, company],
        [],
        [],
        None,
        show_revenue=False,
        show_profit=False,
        show_headcount=False,
    )
    assert header.share_text == "66,7 %"


def test_workbook_has_a_schools_sheet_and_a_schools_column():
    school = _org("school-1", "school", 0.2, 0.2)
    school.kind = "Общее образование"
    school.reg_number = "ВЫМ-9"
    company = _org("co-1", "company", 0.4, 0.4)
    selection = Selection(subject_codes={"s"})
    pops = populations([school, company], selection, Filters(types_on={"company", "school"}))
    payload = build_workbook(pops, [], None, version_id=1, territory="срез", login="analyst", show_revenue=False, show_profit=False)
    from io import BytesIO

    from openpyxl import load_workbook

    book = load_workbook(BytesIO(payload))
    assert "Школы" in book.sheetnames
    assert book["Школы"]["A2"].value == "school-1"
    school_titles = [cell.value for cell in book["Школы"][1]]
    assert "Регистрационный номер" in school_titles
    assert "Координаты" in school_titles
    reg_at = school_titles.index("Регистрационный номер") + 1
    coord_at = school_titles.index("Координаты") + 1
    assert book["Школы"].cell(2, reg_at).value == "ВЫМ-9"
    assert book["Школы"].cell(2, coord_at).value == "0.200000, 0.200000"
    titles = [cell.value for cell in book["Территории"][1]]
    assert "Школы в реестре" in titles
    assert "Школы на карте" in titles


def _population_page() -> None:
    import streamlit as st

    from agrokontur.ui.screen import _population_range

    lo, hi = _population_range(True)
    st.session_state["applied_population"] = (lo, None if hi is None else int(hi))


def _applied(app: AppTest) -> tuple:
    return tuple(app.session_state["applied_population"])


def _no_slider_warning(caplog: logging.LogRecord | object) -> None:
    assert "Session State API" not in caplog.text


def test_classes_then_slider_apply_on_the_first_move(caplog):
    caplog.set_level(logging.WARNING)
    app = AppTest.from_function(_population_page)
    app.run()
    assert _applied(app) == (0, None)
    app.select_slider[0].set_range("0", "50 тыс.").run()
    assert _applied(app) == (0, 50_000)
    assert tuple(app.select_slider[0].value) == ("0", "50 тыс.")
    narrowed = [item for item in app.multiselect[0].value if item != "25–50 тыс."]
    app.multiselect[0].set_value(narrowed).run()
    assert _applied(app) == (0, 25_000)
    assert tuple(app.select_slider[0].value) == ("0", "25 тыс.")
    app.select_slider[0].set_range("0", "10 тыс.").run()
    assert _applied(app) == (0, 10_000)
    assert tuple(app.select_slider[0].value) == ("0", "10 тыс.")
    _no_slider_warning(caplog)


def test_slider_then_classes_apply_on_the_first_move(caplog):
    caplog.set_level(logging.WARNING)
    app = AppTest.from_function(_population_page)
    app.run()
    app.multiselect[0].set_value(["до 1 тыс.", "1–5 тыс."]).run()
    assert _applied(app) == (1, 5_000)
    assert tuple(app.select_slider[0].value) == ("1 чел.", "5 тыс.")
    app.select_slider[0].set_range("0", "10 тыс.").run()
    assert _applied(app) == (0, 10_000)
    assert tuple(app.select_slider[0].value) == ("0", "10 тыс.")
    app.select_slider[0].set_range("0", "50 тыс.").run()
    assert _applied(app) == (0, 50_000)
    _no_slider_warning(caplog)


def _reset_page() -> None:
    """Тот же порядок, что у экрана: сначала съесть «Сброс», потом нарисовать ползунок и срез."""

    import streamlit as st
    from shapely.geometry import box

    from agrokontur.domain.models import Org
    from agrokontur.geo.contours import Territory
    from agrokontur.geo.population_filter import apply_population_filter
    from agrokontur.ui.screen import _consume_reset, _ensure_defaults, _population_range

    _ensure_defaults()
    _consume_reset()
    if st.button("Сброс", key="reset"):
        st.session_state._reset = True
        st.rerun()
    lo, hi = _population_range(True)
    small = Territory("municipal", "mo-small", "Малый", "s", "south", box(0, 0, 1, 1))
    big = Territory("municipal", "mo-big", "Большой", "s", "south", box(2, 2, 3, 3))
    orgs = [
        Org(
            "co-small",
            "company",
            "co-small",
            "ул. Полевая, д. 1",
            "on_map",
            "s",
            "s",
            lat=0.5,
            lon=0.5,
            precision="building",
        ),
        Org(
            "co-big",
            "company",
            "co-big",
            "ул. Полевая, д. 1",
            "on_map",
            "s",
            "s",
            lat=2.5,
            lon=2.5,
            precision="building",
        ),
        Org(
            "school-small",
            "school",
            "school-small",
            "ул. Полевая, д. 1",
            "on_map",
            "s",
            "s",
            lat=0.2,
            lon=0.2,
            precision="building",
        ),
        Org(
            "co-nocoord",
            "company",
            "без точки",
            "ул. Полевая, д. 2",
            "no_building",
            "s",
            "s",
        ),
    ]
    cut = apply_population_filter(orgs, [small, big], {"mo-small": 800, "mo-big": 80_000}, lo, hi)
    if cut.active:
        st.caption(cut.caption)
    st.session_state["applied_population"] = (lo, None if hi is None else int(hi))
    st.session_state["kept_ids"] = sorted(org.row_id for org in cut.orgs)


def _captions(app: AppTest) -> list[str]:
    return [item.value for item in app.caption]


def _kept(app: AppTest) -> set[str]:
    return set(app.session_state["kept_ids"])


def test_reset_returns_population_slider_caption_and_rows(caplog):
    caplog.set_level(logging.WARNING)
    app = AppTest.from_function(_reset_page)
    app.run()
    assert _applied(app) == (0, None)
    assert _kept(app) == {"co-small", "co-big", "school-small", "co-nocoord"}
    assert _captions(app) == []
    app.select_slider[0].set_range("0", "50 тыс.").run()
    assert _applied(app) == (0, 50_000)
    assert tuple(app.select_slider[0].value) == ("0", "50 тыс.")
    assert _kept(app) == {"co-small", "school-small"}
    assert any(text.startswith("Фильтр населения") for text in _captions(app))
    assert app.select_slider[0].key == "pop_range-0-0"
    assert app.multiselect[0].key == "pop_bands-0"
    app.button(key="reset").click().run()
    assert app.select_slider[0].key == "pop_range-1-0"
    assert app.multiselect[0].key == "pop_bands-1"
    assert "pop_range-0-0" not in app.session_state
    assert "pop_bands-0" not in app.session_state
    assert _applied(app) == (0, None)
    assert tuple(app.select_slider[0].value) == ("0", "и выше")
    assert list(app.multiselect[0].value) == [band.label for band in BANDS]
    assert _kept(app) == {"co-small", "co-big", "school-small", "co-nocoord"}
    assert _captions(app) == []
    app.select_slider[0].set_range("0", "10 тыс.").run()
    assert _applied(app) == (0, 10_000)
    assert tuple(app.select_slider[0].value) == ("0", "10 тыс.")
    _no_slider_warning(caplog)


def test_reset_after_classes_then_first_slider_move(caplog):
    caplog.set_level(logging.WARNING)
    app = AppTest.from_function(_reset_page)
    app.run()
    app.multiselect[0].set_value(["до 1 тыс.", "1–5 тыс."]).run()
    assert _applied(app) == (1, 5_000)
    assert tuple(app.select_slider[0].value) == ("1 чел.", "5 тыс.")
    assert app.select_slider[0].key == "pop_range-0-1"
    app.button(key="reset").click().run()
    assert app.select_slider[0].key == "pop_range-1-0"
    assert app.multiselect[0].key == "pop_bands-1"
    assert _applied(app) == (0, None)
    assert tuple(app.select_slider[0].value) == ("0", "и выше")
    assert _captions(app) == []
    assert _kept(app) == {"co-small", "co-big", "school-small", "co-nocoord"}
    app.multiselect[0].set_value(["до 1 тыс.", "1–5 тыс."]).run()
    assert _applied(app) == (1, 5_000)
    assert tuple(app.select_slider[0].value) == ("1 чел.", "5 тыс.")
    app.select_slider[0].set_range("0", "10 тыс.").run()
    assert _applied(app) == (0, 10_000)
    assert tuple(app.select_slider[0].value) == ("0", "10 тыс.")
    _no_slider_warning(caplog)


def test_designer_palette_replaces_intermediate_steps():
    assert POPULATION_SCALE.unknown_swatch == "#8B9293"
    assert POPULATION_SCALE.zero_color == "#E6E7E8"
    assert {stop.at: stop.color for stop in POPULATION_SCALE.stops} == PALETTE
