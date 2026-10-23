"""Пункт 3: сводка и ряд по годам считаются тем же aggregate. Без сети."""

from dataclasses import fields
from decimal import Decimal
from pathlib import Path

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.indicators import series
from agrokontur.domain.metrics import Header, build_header
from agrokontur.domain.models import Filters, MoneyCell, Selection
from agrokontur.domain.money import aggregate, format_millions
from agrokontur.ui.charts import EMPTY_SLICE, bar_height, chart_cache_key, chart_codes, yearly_chart_figures
from agrokontur.ui.view import build_slice, company_chart_bars


def _slice(filters):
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
        show_headcount=True,
    )


def test_summary_blocks_unchanged():
    view = _slice(Filters())
    assert view.header.revenue.total_text == "210,0"
    assert view.header.revenue.median_text == "55,0"
    assert view.header.revenue.n == 4
    assert view.header.revenue.years == {2023: 1, 2024: 3}


def test_header_fields_unchanged():
    names = {item.name for item in fields(Header)}
    assert {
        "suz_registry",
        "suz_map",
        "vuz_registry",
        "vuz_map",
        "company_registry",
        "company_map",
        "revenue",
        "profit",
        "headcount",
        "ratio_text",
        "share_text",
    } <= names


def test_yearly_series_matches_aggregate_per_year():
    orgs = example_orgs()
    cells = example_financials()
    for code in ("revenue", "profit"):
        for year in (2023, 2024):
            point = series(orgs, cells, code, years=[year])[0]
            result = aggregate(orgs, cells, code, year)
            assert point.total == result.total
            assert point.n == result.n


def test_yearly_series_covers_all_numeric_indicators():
    cells = example_financials()
    codes = {cell.indicator for cell in cells}
    covered = set()
    for code in codes:
        points = series(example_orgs(), cells, code)
        assert points
        covered.add(code)
    assert covered == codes


def test_yearly_series_gap_not_zero():
    points = {item.year: item for item in series(example_orgs(), example_financials(), "revenue", years=[2019, 2024])}
    assert points[2019].total is None
    assert points[2024].total == Decimal(170_000_000)
    delta = next(cell for cell in example_financials() if cell.inn == "7700000040" and cell.year == 2024)
    assert delta.amount == 0


def test_yearly_series_counts_inn_once():
    orgs = [org for org in example_orgs() if org.name in {"Альфа", "Альфа-склад"}]
    point = series(orgs, example_financials(), "revenue", years=[2024])[0]
    assert point.total == Decimal(100_000_000)


def test_yearly_series_follows_slice():
    filters = Filters(year=2024, revenue_min=50_000_000)
    view = _slice(filters)
    point = series(view.pops.registry, example_financials(), "revenue", years=[2024])[0]
    assert point.total == view.header.revenue.total


def test_yearly_series_conflict_year_is_gap():
    point = series(example_orgs(), example_financials(), "revenue", years=[2024])[0]
    assert point.k >= 1
    assert point.total == Decimal(170_000_000)


def test_chart_traces_use_palette():
    source = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    assert 'marker_color="#5858F8"' in source


def test_charts_hidden_when_indicator_disabled():
    header = build_header(
        example_orgs(),
        [org for org in example_orgs() if org.status == "on_map"],
        example_orgs(),
        example_financials(),
        2024,
        show_profit=False,
    )
    assert header.show_profit is False
    assert header.profit.total is None
    screen = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    assert "скрыты, ноль вместо них не ставится" in screen


def test_chart_units_in_millions():
    point = series(example_orgs(), example_financials(), "revenue", years=[2024])[0]
    assert format_millions(point.total) == "170,0"
    assert format_millions(Decimal(100_000_000)) == "100,0"


def test_company_chart_by_subject_sum_equals_registry():
    _title, bars = company_chart_bars(example_orgs(), None)
    companies = [org for org in example_orgs() if org.type == "company"]
    assert sum(count for _name, count in bars) == len(companies)


def test_yearly_chart_follows_series_and_leaves_gaps_empty():
    orgs = example_orgs()
    built = yearly_chart_figures(orgs, example_financials())
    assert isinstance(built, list)
    titles = [title for title, _unit, _figure in built]
    assert "Выручка" in titles
    assert "Чистая прибыль (убыток)" in titles
    revenue = next(figure for title, _unit, figure in built if title == "Выручка")
    assert revenue.data[0].marker.color == "#5858F8"
    assert list(revenue.data[0].y)[-1] == 170.0
    lone = next(org for org in orgs if org.row_id == "co-alpha")
    gap_cells = [
        MoneyCell(lone.inn, "revenue", 2023, 10_000_000),
        MoneyCell(lone.inn, "revenue", 2025, 20_000_000),
    ]
    gap = yearly_chart_figures([lone], gap_cells)[0][2]
    assert list(gap.data[0].x) == ["2023", "2024", "2025"]
    assert list(gap.data[0].y)[1] is None
    assert bar_height(None, "million") is None
    assert bar_height(Decimal(0), "million") == 0.0
    delta = next(org for org in orgs if org.row_id == "co-delta")
    zero = yearly_chart_figures([delta], example_financials())
    zero_bar = next(figure for title, _unit, figure in zero if title == "Выручка")
    assert list(zero_bar.data[0].y) == [0.0]


def test_yearly_chart_skips_hidden_profit_and_empty_slice():
    codes = chart_codes(example_orgs(), example_financials(), show_profit=False)
    assert "profit" not in codes
    assert "revenue" in codes
    hidden = yearly_chart_figures(example_orgs(), example_financials(), show_profit=False)
    assert all(title != "Чистая прибыль (убыток)" for title, _unit, _figure in hidden)
    assert yearly_chart_figures([], []) == EMPTY_SLICE
    screen = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    assert "render_yearly_charts" in screen


def test_chart_cache_key_is_slice_not_cells(monkeypatch):
    from agrokontur.domain.indicators import series as real_series

    calls = {"n": 0}

    def wrapped(*args, **kwargs):
        calls["n"] += 1
        return real_series(*args, **kwargs)

    monkeypatch.setattr("agrokontur.ui.charts.series", wrapped)
    from agrokontur.ui.charts import _cached_points

    _cached_points.clear()
    orgs = example_orgs()
    cells = example_financials()
    yearly_chart_figures(orgs, cells, version_id=4242)
    first = calls["n"]
    assert first > 0
    yearly_chart_figures(orgs, cells, version_id=4242)
    assert calls["n"] == first
    key = chart_cache_key(
        4242,
        orgs,
        cells,
        show_revenue=True,
        show_profit=True,
        show_headcount=True,
        codes=("revenue",),
        years=(2024,),
    )
    assert key[0] == 4242
    assert cells[0].amount not in key


def test_yearly_chart_colors_stay_in_palette():
    allowed = {"#5858F8", "#9CD83C", "#B1EC52", "#FCBC48", "#5FC9E5", "#4D5759", "#FFFFFF"}
    built = yearly_chart_figures(example_orgs(), example_financials())
    for _title, _unit, figure in built:
        color = figure.data[0].marker.color
        colors = color if isinstance(color, (list, tuple)) else [color]
        assert set(colors) <= allowed
        assert figure.layout.font.color in allowed
        assert figure.layout.yaxis.gridcolor.replace(" ", "") == "rgba(77,87,89,.12)"
        assert figure.layout.paper_bgcolor in {"rgba(0,0,0,0)", "rgba(0, 0, 0, 0)"}


def test_yearly_series_on_real_registry_matches_aggregate(real_company_bundle):
    point = series(real_company_bundle.orgs, real_company_bundle.cells, "revenue", years=[2025])[0]
    result = aggregate(real_company_bundle.orgs, real_company_bundle.cells, "revenue", 2025)
    assert point.total == result.total
