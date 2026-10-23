"""Таблица и карточка организации: все поля, пустая ячейка не ноль, переход к точке."""

from dataclasses import fields
from pathlib import Path

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.models import CompanyAttr, MoneyCell, Org
from agrokontur.domain.money import format_millions
from agrokontur.ui.view import (
    HIDDEN_ORG_FIELDS,
    ORG_COLUMN_TITLES,
    build_org_card,
    company_column_records,
    org_table_records,
    slice_company_records,
)

ROOT = Path(__file__).resolve().parents[1]


def test_company_table_has_all_org_fields():
    _ordered, records = org_table_records(
        example_orgs(),
        example_financials(),
        [CompanyAttr("co-alpha", 1, "Точка", "да")],
        year=2024,
        company=True,
    )
    columns = set(records[0])
    for item in fields(Org):
        if item.name in HIDDEN_ORG_FIELDS:
            assert item.name not in columns
            continue
        assert ORG_COLUMN_TITLES[item.name] in columns
    assert "Статус" in columns
    assert "Участие" in columns
    by_name = {row["Наименование"]: row for row in records}
    assert by_name["Альфа"]["Выручка, млн руб."] == "100,0"
    assert by_name["Альфа"]["Точка"] == "да"
    assert by_name["Бета"]["Выручка, млн руб."] == ""
    assert by_name["Гамма"]["Выручка, млн руб."] == ""
    assert by_name["Дельта"]["Выручка, млн руб."] == "0,0"
    assert by_name["Эпсилон"]["Выручка, млн руб."] == "конфликт"
    beta = "".join(by_name["Бета"].values())
    assert "None" not in beta
    assert "nan" not in beta.lower()
    names = [row["Наименование"] for row in records if row["Тип"] == "компания"]
    assert names[:4] == ["Альфа", "Альфа-склад", "Зета", "Дельта"]


def test_company_card_shows_all_present_fields_and_hides_empty():
    org = Org(
        row_id="co-empty",
        type="company",
        name="Пустая",
        address="",
        status="no_building",
        phone="",
        website="",
        inn=None,
        founder="",
        lat=None,
        lon=None,
        ogrn="1027700132195",
    )
    card = build_org_card(org, [], [], [])
    labels = {line.label for line in card.lines}
    assert "Телефон" not in labels
    assert "Учредитель" not in labels
    assert "Широта" not in labels
    assert any(line.label == "ИНН" and line.value == "не указано" for line in card.lines)
    assert any(line.label == "Адрес" and line.value == "не указано" for line in card.lines)
    assert any(line.label == "Сайт" and line.value == "не указано" for line in card.lines)
    assert any(line.label == "ОГРН" and line.value == "1027700132195" for line in card.lines)
    blob = card.name + "\n" + "\n".join(f"{line.label}={line.value}" for line in card.lines)
    assert "None" not in blob
    assert "nan" not in blob.lower()
    assert card.grid is None
    college = next(item for item in example_orgs() if item.type == "suz")
    education = build_org_card(college, example_financials(), [], ["Сосед"])
    assert education.grid is None
    assert education.capital == ""
    assert education.neighbors == ["Сосед"]


def test_card_money_by_year_match_aggregate():
    orgs = example_orgs()
    cells = example_financials()
    alpha = next(item for item in orgs if item.row_id == "co-alpha")
    card = build_org_card(alpha, cells, [], registry=orgs, year=2024)
    assert card.grid is not None
    grid = {title: dict(zip(card.grid.years, values)) for title, values in card.grid.rows}
    assert grid["Выручка, млн руб."][2023] == format_millions(80_000_000)
    assert grid["Выручка, млн руб."][2024] == format_millions(100_000_000)
    assert grid["Чистая прибыль (убыток), млн руб."][2023] == "—"
    assert grid["Чистая прибыль (убыток), млн руб."][2024] == format_millions(5_000_000)
    delta = next(item for item in orgs if item.row_id == "co-delta")
    delta_card = build_org_card(delta, cells, [], year=2024)
    delta_grid = {title: dict(zip(delta_card.grid.years, values)) for title, values in delta_card.grid.rows}
    assert delta_grid["Выручка, млн руб."][2024] == "0,0"
    epsilon = next(item for item in orgs if item.row_id == "co-epsilon")
    epsilon_card = build_org_card(epsilon, cells, [], year=2024)
    epsilon_grid = {title: values[0] for title, values in epsilon_card.grid.rows}
    assert epsilon_grid["Выручка, млн руб."] == "конфликт"
    gamma = next(item for item in orgs if item.row_id == "co-gamma")
    gamma_card = build_org_card(gamma, cells, [], year=2024)
    gamma_grid = {title: dict(zip(gamma_card.grid.years, values)) for title, values in gamma_card.grid.rows}
    assert gamma_grid["Выручка, млн руб."][2024] == "—"
    assert gamma_grid["Выручка, млн руб."][2023] == format_millions(40_000_000)


def test_sample_only_row_keeps_its_own_figure_and_empty_inn():
    org = Org(
        row_id="co-only",
        type="company",
        name="Только выборка",
        address="Примерск, ул. Новая, д. 1",
        status="no_building",
        accepted_without_inn=True,
    )
    _ordered, records = org_table_records([org], [MoneyCell("co-only", "revenue", 2025, 5_000_000)], year=2025, company=True)
    assert records[0]["ИНН"] == ""
    assert records[0]["Выручка, млн руб."] == "5,0"
    assert records[0]["Участие"] == "принята без ИНН"
    assert records[0]["Статус"].startswith("метки нет")


def test_last_year_follows_each_company_like_the_header():
    companies = [org for org in example_orgs() if org.type == "company"]
    _ordered, records = org_table_records(companies, example_financials(), company=True)
    by_name = {row["Наименование"]: row for row in records}
    assert by_name["Гамма"]["Выручка, млн руб."] == format_millions(40_000_000)
    assert by_name["Гамма"]["Год выручки"] == "2023"
    assert by_name["Гамма"]["Участие"] == "учтена"
    assert by_name["Альфа"]["Год выручки"] == "2024"
    hidden, hidden_rows = org_table_records(
        companies,
        example_financials(),
        year=2024,
        company=True,
        show_revenue=False,
    )
    assert hidden
    assert "Выручка, млн руб." not in hidden_rows[0]
    assert "Участие" not in hidden_rows[0]
    assert "Чистая прибыль (убыток), млн руб." in hidden_rows[0]
    card = build_org_card(companies[0], example_financials(), show_revenue=False)
    assert all("Выручка" not in line.label for line in card.lines)
    if card.grid is not None:
        assert all("Выручка" not in title for title, _values in card.grid.rows)


def test_dialog_and_flyto_are_wired():
    screen = (ROOT / "src" / "agrokontur" / "ui" / "screen.py").read_text(encoding="utf-8")
    html = (ROOT / "src" / "agrokontur" / "ui" / "map_component" / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "@st.dialog" in screen
    assert "on_dismiss=_dismiss_card" in screen
    assert "flyTo(" in html
    assert "Photon" not in screen


def test_slice_participation_is_not_taken_from_the_full_version():
    pair = [org for org in example_orgs() if org.inn == "7700000010"]
    base = company_column_records(pair, example_financials(), show_revenue=True)
    assert base
    assert all("Участие" not in row for row in base.values())
    ordered, records = slice_company_records(pair, example_financials(), base, year=None, show_revenue=True)
    by_id = {org.row_id: record for org, record in zip(ordered, records)}
    assert by_id["co-alpha"]["Участие"] == "учтена"
    assert by_id["co-warehouse"]["Участие"] == "повтор того же ИНН"
    warehouse = [org for org in pair if org.row_id == "co-warehouse"]
    _ordered, alone = slice_company_records(warehouse, example_financials(), base, year=None, show_revenue=True)
    assert alone[0]["Участие"] == "учтена"
