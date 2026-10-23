"""Пункт 2: год раньше границ, сброс, поиск. Учебный эталон, без сети."""

from pathlib import Path

import pytest

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.models import Filters, MoneyCell, Org, Selection
from agrokontur.domain.populations import company_filter_active, populations
from agrokontur.domain.textnorm import search
from agrokontur.ui.state import DEFAULTS
from agrokontur.ui.view import filters_from, money_bound

ROOT = Path(__file__).resolve().parents[1]


def _names(filters):
    pops = populations(
        example_orgs(),
        Selection(subject_codes={"example-krai"}),
        filters,
        example_financials(),
    )
    return {org.name for org in pops.registry if org.type == "company"}


def test_year_filter_selects_year_before_ranges():
    names = _names(Filters(year=2024, revenue_min=50_000_000))
    assert "Альфа" in names
    assert "Альфа-склад" in names
    assert "Зета" in names
    assert "Гамма" not in names


def test_year_without_data_drops_only_with_active_bounds():
    assert _names(Filters(year=2019)) == {org.name for org in example_orgs() if org.type == "company"}
    assert _names(Filters(year=2019, revenue_min=0)) == set()


def test_year_does_not_borrow_other_year():
    assert "Гамма" not in _names(Filters(year=2024, revenue_min=0))
    profit = _names(Filters(year=2024, profit_min=-10_000_000))
    assert "Гамма" in profit
    org = Org(
        row_id="co-staff",
        type="company",
        name="Штат",
        address="Примерск, ул. Полевая, д. 2",
        status="on_map",
        subject_code="example-krai",
        inn="7700000080",
    )
    cells = example_financials() + [MoneyCell("7700000080", "headcount", 2023, 4)]
    kept = populations(
        example_orgs() + [org],
        Selection(subject_codes={"example-krai"}),
        Filters(year=2024, headcount_min=0),
        cells,
    )
    assert "Штат" not in {item.name for item in kept.registry}


def test_headcount_range_is_inclusive():
    low = Org(
        row_id="co-low",
        type="company",
        name="Мало",
        address="Примерск, ул. Полевая, д. 2",
        status="on_map",
        subject_code="example-krai",
        inn="7700000081",
    )
    high = Org(
        row_id="co-high",
        type="company",
        name="Много",
        address="Примерск, ул. Полевая, д. 3",
        status="on_map",
        subject_code="example-krai",
        inn="7700000082",
    )
    empty = Org(
        row_id="co-empty",
        type="company",
        name="Пусто",
        address="Примерск, ул. Полевая, д. 4",
        status="on_map",
        subject_code="example-krai",
        inn="7700000083",
    )
    cells = [
        MoneyCell("7700000081", "headcount", 2024, 10),
        MoneyCell("7700000082", "headcount", 2024, 11),
    ]
    pops = populations(
        [low, high, empty],
        Selection(subject_codes={"example-krai"}),
        Filters(year=2024, headcount_min=10, headcount_max=10),
        cells,
    )
    assert {org.name for org in pops.registry} == {"Мало"}


def test_profit_negative_only_excludes_zero():
    names = _names(Filters(year=2024, profit_only_negative=True))
    assert "Гамма" in names
    assert "Бета" not in names


def test_profit_filled_keeps_zero():
    names = _names(Filters(year=2024, profit_filled=True))
    assert "Бета" in names
    assert "Дельта" not in names


def test_money_bound_parsing():
    assert money_bound("1,5") == 1_500_000
    assert money_bound("1 500") == 1_500_000_000
    assert money_bound("") is None
    with pytest.raises(Exception):
        money_bound("abc")


def test_filters_from_defaults_equals_empty_filters():
    # Сброс не включает выборку: её включает только версия с меткой «Выборка».
    assert filters_from(DEFAULTS, None) == Filters()


def test_company_filter_active_detects_year_only():
    assert company_filter_active(Filters(year=2024))


def test_sample_only_does_not_hide_education():
    assert company_filter_active(Filters(sample_only=True)) is False
    pops = populations(
        example_orgs(),
        Selection(subject_codes={"example-krai"}),
        Filters(hide_others=True, sample_only=True),
        example_financials(),
    )
    kinds = {org.type for org in pops.registry}
    assert "suz" in kinds
    assert "vuz" in kinds


def test_hide_others_with_company_filters():
    pops = populations(
        example_orgs(),
        Selection(subject_codes={"example-krai"}),
        Filters(hide_others=True, revenue_min=0),
        example_financials(),
    )
    assert pops.registry
    assert all(org.type == "company" for org in pops.registry)


def test_filter_widgets_year_is_first():
    source = (ROOT / "src" / "agrokontur" / "ui" / "screen.py").read_text(encoding="utf-8")
    assert source.index("Год показателя") < source.index('st.text_input("Выручка от, млн руб."')


def test_search_by_inn_and_name():
    alpha = next(org for org in example_orgs() if org.name == "Альфа")
    assert search("Альфа", alpha)
    assert not search("770", alpha)
    assert search("7700000010", alpha)
    assert not search("7700000099", alpha)
