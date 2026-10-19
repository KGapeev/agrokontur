"""ПР-08, ПР-24, ПМ-07. Расхождение с приложением В — дефект модуля, не повод править эталон."""

from agrokontur.domain.fixture import example_financials, example_orgs, negative_revenue_org
from agrokontur.domain.metrics import build_header
from agrokontur.domain.models import Filters, Selection
from agrokontur.domain.money import aggregate, format_millions
from agrokontur.domain.populations import populations


def test_rounding_half_away_from_zero():
    assert format_millions(1_150_000) == "1,2"
    assert format_millions(-1_150_000) == "−1,2"
    assert format_millions(100) == "< 0,1"
    assert format_millions(-100) == "> −0,1"
    assert format_millions(0) == "0,0"


def test_revenue_latest_year_matches_fixture():
    result = aggregate(example_orgs(), example_financials(), "revenue", None)
    assert (result.n, result.b, result.k, result.u, result.q) == (4, 1, 1, 0, 0)
    assert result.n + result.b + result.k + result.u + result.q == 6
    assert result.total == 210_000_000
    assert result.median == 55_000_000
    assert result.total_text == "210,0"
    assert result.median_text == "55,0"
    assert result.years == {2023: 1, 2024: 3}
    assert result.participation["co-alpha"] == "учтена"
    assert result.participation["co-warehouse"] == "повтор того же ИНН"
    assert result.participation["co-beta"] == "нет значения"
    assert result.participation["co-epsilon"] == "конфликт"
    assert result.participation["co-delta"] == "учтена"
    assert result.participation["co-zeta"] == "учтена"


def test_profit_keeps_negative_and_ignores_revenue_conflict():
    result = aggregate(example_orgs(), example_financials(), "profit", None)
    assert (result.n, result.b, result.k) == (5, 1, 0)
    assert result.total == 3_300_000
    assert result.median == 500_000
    assert result.total_text == "3,3"
    assert result.median_text == "0,5"


def test_revenue_for_selected_year_does_not_borrow_another_year():
    result = aggregate(example_orgs(), example_financials(), "revenue", 2024)
    assert (result.n, result.b, result.k) == (3, 2, 1)
    assert result.total == 170_000_000
    assert result.median == 70_000_000
    assert result.total_text == "170,0"
    assert result.median_text == "70,0"


def test_header_counts_ratio_and_share():
    pops = populations(example_orgs(), Selection(subject_codes={"example-krai"}), Filters(), example_financials())
    header = build_header(pops.registry, pops.on_map, pops.signal_rows, example_financials(), None)
    assert (header.suz_registry, header.suz_map) == (2, 2)
    assert (header.vuz_registry, header.vuz_map) == (1, 0)
    assert (header.company_registry, header.company_map) == (7, 6)
    assert header.ratio_text == "2,33"
    assert header.share_text == "80,0 %"
    assert header.signal_list == []


def test_revenue_range_keeps_zero_and_drops_empty_conflict_and_pair():
    filters = Filters(revenue_min=0, revenue_max=50_000_000)
    pops = populations(example_orgs(), Selection(subject_codes={"example-krai"}), filters, example_financials())
    names = {org.name for org in pops.registry if org.type == "company"}
    assert names == {"Гамма", "Дельта"}
    assert len([org for org in pops.registry if org.type != "company"]) == 3
    result = aggregate(pops.registry, example_financials(), "revenue", None)
    assert result.total == 40_000_000
    assert (result.n, result.b, result.k) == (2, 0, 0)


def test_unconfirmed_negative_revenue_is_q_not_nbk():
    org, cell = negative_revenue_org()
    rows = example_orgs() + [org]
    cells = example_financials() + [cell]
    result = aggregate(rows, cells, "revenue", None)
    assert result.q == 1
    assert (result.n, result.b, result.k) == (4, 1, 1)
    assert result.total == 210_000_000
    assert "выручка требует подтверждения 1" in result.caption
    org.revenue_sign_confirmed = True
    confirmed = aggregate(rows, cells, "revenue", None, {"7700000070"})
    assert confirmed.q == 0
    assert confirmed.n == 5
    assert confirmed.total == 209_999_000
