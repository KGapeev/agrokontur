"""Синтетические xlsx для приёмки. Сеть не нужна."""

from __future__ import annotations

from openpyxl import Workbook

from agrokontur.geo.contours import catalog
from agrokontur.ingest.spark import load_companies
from agrokontur.ingest.subjects import alias_index

# Имя только для синтетического файла в тесте: в коде поиска выборки оно не зашито.
SAMPLE_FILE = "СПАРК_Выборка_компаний_20261013_2312.xlsx"


def write_sheet(path, rows, *, sheet="Sheet1", preamble=0, extra_headers=()):
    headers: list[str] = []
    seen: set[str] = set()
    for name in extra_headers:
        if name not in seen:
            headers.append(name)
            seen.add(name)
    for row in rows:
        for key in row:
            if key not in seen:
                headers.append(key)
                seen.add(key)
    book = Workbook()
    grid = book.active
    grid.title = sheet
    start = preamble + 1
    for column, name in enumerate(headers, 1):
        grid.cell(start, column, name)
    for offset, row in enumerate(rows, 1):
        for column, name in enumerate(headers, 1):
            if name not in row or row[name] is None:
                continue
            grid.cell(start + offset, column, row[name])
    book.save(path)


def load_pair(directory, primary_rows, sample_rows=None, *, primary_headers=(), sample_headers=()):
    primary = directory / "kompanii.xlsx"
    write_sheet(primary, primary_rows, extra_headers=primary_headers)
    if sample_rows is None:
        # Состав задаёт выборка. Если тест её не передал, в неё входят те же строки, что в прежний файл.
        sample_rows = [
            {
                "Наименование": row.get("Наименование"),
                "Регистрационный номер": row.get("Регистрационный номер"),
                "Адрес (место нахождения)": row.get("Адрес (место нахождения)"),
                "Краткое наименование": row.get("Краткое наименование") or "",
                "Вид деятельности/отрасль": row.get("Вид деятельности/отрасль") or "",
            }
            for row in primary_rows
        ]
    if sample_rows is not None:
        write_sheet(
            directory / SAMPLE_FILE,
            sample_rows,
            sheet="report",
            preamble=3,
            extra_headers=sample_headers,
        )
    book = catalog()
    return load_companies(primary, book, alias_index(book))
