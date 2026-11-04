"""Страница «Анализ» читает тот же срез и не подставляет ноль вместо пустого населения."""

from pathlib import Path

from shapely.geometry import box

from agrokontur.domain.analysis import (
    TerritoryFacts,
    area_km2,
    describe_filters,
    filters_are_plain,
    format_density,
    format_people,
    selected_indicators,
    territory_facts,
)
from agrokontur.domain.models import Filters, Selection
from agrokontur.geo.contours import Catalog, Territory


def test_plain_filters_list_layers_and_the_latest_year():
    filters = Filters()
    lines = describe_filters(filters)
    assert filters_are_plain(filters)
    assert lines[0] == "Слои: СУЗы, вузы, компании"
    assert "Год показателя: последний" in lines
    assert not any(line.startswith("Поиск") for line in lines)


def test_hidden_layer_search_and_money_bounds_are_named():
    filters = Filters(
        types_on={"company"},
        search="поле",
        year=2024,
        revenue_min=10_000_000,
        profit_only_negative=True,
        branch="head",
        kinds={"техникум"},
    )
    lines = describe_filters(filters)
    assert not filters_are_plain(filters)
    assert "Слои: компании" in lines
    assert "Скрыто: СУЗы, вузы" in lines
    assert "Поиск: поле" in lines
    assert "Вид: техникум" in lines
    assert "Образование: только головные" in lines
    assert "Год показателя: 2024" in lines
    assert "Выручка: от 10 млн руб." in lines
    assert "Прибыль: только отрицательная" in lines


def test_box_has_a_positive_geodesic_area():
    km2 = area_km2([box(37, 55, 38, 56)])
    assert km2 is not None
    assert 6_000 < km2 < 9_000


def test_missing_population_stays_empty_and_zero_is_zero():
    assert format_people(None) == "нет данных"
    assert format_people(0) == "0 чел."
    assert format_density(None) == "нет данных"
    empty = TerritoryFacts(100.0, None, 2, 0, "нет данных о населении")
    assert empty.density is None
    full = TerritoryFacts(10.0, 250, 1, 1, "")
    assert full.density == 25


def test_settlement_does_not_borrow_the_subject_population():
    subject = Territory("subject", "s", "Белгородская область", "s", "d", box(30, 50, 31, 51))
    municipal = Territory("municipality", "mo", "Алексеевский район", "s", "d", box(30, 50, 30.5, 50.5))
    book = Catalog([subject], [], {"d": "Округ"}, [municipal])
    rows = [("1", "Алексеевский район", "Белгородская область", 1000)]
    settlement = territory_facts(
        book,
        Selection(subject_codes={"s"}, settlement_code="selo", settlement_name="Село"),
        [box(30, 50, 30.2, 50.2)],
        rows,
    )
    assert settlement.residents is None
    assert "населённого пункта" in settlement.residents_note

    one = territory_facts(
        book,
        Selection(subject_codes={"s"}, municipal_code="mo", municipal_name="Округ"),
        [municipal.geom],
        rows,
    )
    assert one.residents == 1000
    assert one.areas_known == 1
    assert one.density is not None


def test_selected_indicators_use_residents_and_do_not_invent_zero():
    rows = selected_indicators(
        suz=10,
        vuz=2,
        companies=40,
        area_km2=2_000,
        residents=200_000,
        revenue=20_000_000_000,
        profit=-4_000_000_000,
        headcount=8_000,
    )
    by_title = {title: value for title, value, _note in rows}
    assert by_title["СУЗ на 100 тыс. жителей"] == "5,00 СУЗ"
    assert by_title["Вузы на 100 тыс. жителей"] == "1,00 вуза"
    assert by_title["Компании на 100 тыс. жителей"] == "20,00 компаний"
    assert by_title["На 1 000 км²"] == "5,00 · 1,00 · 20,00"
    assert by_title["Выручка на жителя"] == "100\u00a0000 руб."
    assert by_title["Выручка на компанию"] == "500,0 млн руб."
    assert by_title["Прибыль на компанию"].startswith("−")
    assert by_title["Сотрудники на 1 000 жителей"] == "40,00 чел."
    assert by_title["СУЗ : вузы : компании"] == "10 : 2 : 40"

    empty = selected_indicators(
        suz=1,
        vuz=0,
        companies=0,
        area_km2=None,
        residents=None,
        revenue=None,
        profit=None,
        headcount=None,
        revenue_hidden=True,
    )
    empty_by_title = {title: value for title, value, _note in empty}
    assert empty_by_title["СУЗ на 100 тыс. жителей"] == "нет данных"
    assert empty_by_title["На 1 000 км²"] == "нет данных"
    assert empty_by_title["Выручка на жителя"] == "скрыто в версии"
    assert empty_by_title["Выручка на компанию"] == "скрыто в версии"
    assert empty_by_title["Прибыль на компанию"] == "нет данных"
    assert empty_by_title["СУЗ : вузы : компании"] == "1 : 0 : 0"


def test_analysis_page_is_a_section_next_to_the_map():
    screen = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    assert '["Карта", "Анализ"]' in screen
    assert "def _analysis_page" in screen
