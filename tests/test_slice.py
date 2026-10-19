"""Срез экрана на учебном эталоне: фильтр выручки не двигает маску и не гасит сигнал территории."""

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.models import Filters, Selection
from agrokontur.ui.state import apply_marker
from agrokontur.ui.view import build_slice, filters_from


def _slice(filters: Filters):
    return build_slice(
        example_orgs(),
        example_financials(),
        Selection(subject_codes={"example-krai"}),
        filters,
        geoms=[],
        fit_token="subject:example-krai",
        territory_name="Россия / Учебный округ / Примерский край",
        contour_note="",
        show_revenue=True,
        show_profit=True,
        show_headcount=False,
    )


def test_example_header_matches_postanovka():
    view = _slice(Filters())
    assert view.header.revenue.total_text == "210,0"
    assert view.header.revenue.median_text == "55,0"
    assert view.header.revenue.n == 4
    assert view.header.revenue.years == {2023: 1, 2024: 3}
    assert view.header.profit.total_text == "3,3"
    assert view.header.profit.median_text == "0,5"
    assert view.header.ratio_text == "2,33"
    assert view.header.share_text == "80,0 %"
    assert view.header.suz_map == 2 and view.header.suz_registry == 2
    assert view.header.vuz_map == 0 and view.header.vuz_registry == 1
    assert view.header.company_map == 6 and view.header.company_registry == 7
    assert view.header.signal_list == []


def test_revenue_filter_keeps_contour_and_education():
    narrow = filters_from(
        {
            "type_suz": True,
            "type_vuz": True,
            "type_company": True,
            "revenue_min": 0,
            "revenue_max": 50_000_000,
        },
        None,
    )
    base = _slice(Filters())
    view = _slice(narrow)
    assert view.fit_token == base.fit_token
    assert view.mask_token == base.mask_token
    assert view.data_token != base.data_token
    assert view.header.suz_registry == 2
    assert view.header.vuz_registry == 1
    assert view.header.revenue.n == 2
    assert view.header.revenue.total_text == "40,0"
    assert view.header.signal_list == []
    assert "партн" not in view.header.signal_note


def test_marker_click_does_not_change_territory():
    state = {"map_nonce": None, "selected": "", "dist": "Россия"}
    assert apply_marker(state, {"event": "marker", "row_id": "co-alpha", "nonce": 1})
    assert state["selected"] == "co-alpha"
    assert state["dist"] == "Россия"
    assert not apply_marker(state, {"event": "marker", "row_id": "co-beta", "nonce": 1})
    assert state["selected"] == "co-alpha"
