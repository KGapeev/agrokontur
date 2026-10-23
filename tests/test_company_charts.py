"""Пункт 3: сводка и ряд по годам считаются тем же aggregate. Без сети."""

from dataclasses import fields
from decimal import Decimal
from pathlib import Path

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.indicators import series
from agrokontur.domain.metrics import Header, build_header
from agrokontur.domain.models import Filters, Selection
from agrokontur.domain.money import aggregate, format_millions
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


def test_yearly_series_on_real_registry_matches_aggregate(real_company_bundle):
    point = series(real_company_bundle.orgs, real_company_bundle.cells, "revenue", years=[2025])[0]
    result = aggregate(real_company_bundle.orgs, real_company_bundle.cells, "revenue", 2025)
    assert point.total == result.total
