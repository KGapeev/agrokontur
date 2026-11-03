"""Лист «Итоги» равен агрегату, примечание против сложения площадок на месте."""

from io import BytesIO

from openpyxl import load_workbook

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.models import Filters, Selection
from agrokontur.domain.populations import populations
from agrokontur.export.book import NOTE, build_workbook


def test_totals_sheet_matches_header_and_warns_about_sites():
    orgs = example_orgs()
    cells = example_financials()
    pops = populations(orgs, Selection(subject_codes={"example-krai"}), Filters(), cells)
    payload = build_workbook(
        pops,
        cells,
        None,
        version_id=7,
        territory="Примерский край",
        login="analyst",
        show_revenue=True,
        show_profit=True,
    )
    book = load_workbook(BytesIO(payload))
    assert set(book.sheetnames) == {"СУЗы", "Вузы", "Школы", "Компании", "Территории", "Качество адресов", "Итоги", "Справка"}
    companies = book["Компании"]
    assert companies["A2"].value == NOTE
    totals = {row[0].value: row[1].value for row in book["Итоги"].iter_rows(max_col=2)}
    assert totals["N"] == 4
    assert totals["B"] == 1
    assert totals["K"] == 1
    assert totals["Сумма выручки, руб."] == 210_000_000
    assert totals["Медиана выручки, руб."] == 55_000_000
    assert totals["Показ суммы"] == "210,0"
    assert totals["Версия"] == 7
    assert totals["Учётная запись"] == "analyst"
