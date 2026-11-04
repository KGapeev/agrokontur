"""ФН-14. Лист «Итоги» равен агрегату. Столбец площадок суммировать нельзя."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from openpyxl import Workbook

from agrokontur.domain.metrics import Header, build_header, top_companies
from agrokontur.domain.models import MoneyCell, Org
from agrokontur.domain.money import PART_REPEAT
from agrokontur.domain.populations import Populations, subject_heading
from agrokontur.domain.status import marker_label

NOTE = "Не суммируйте столбец выручки по строкам: площадки одного ИНН повторяют одно значение"
MOSCOW = ZoneInfo("Europe/Moscow")


def moscow_stamp(moment: datetime | None = None) -> str:
    current = moment or datetime.now(MOSCOW)
    if current.tzinfo is None:
        current = current.replace(tzinfo=MOSCOW)
    return current.astimezone(MOSCOW).strftime("%Y%m%d")


def quote_formula(value: object) -> object:
    """Непустая строка с = + - @ остаётся текстом. Пустая строка апостроф не получает."""

    if isinstance(value, str) and value and value[0] in "=+-@":
        return "'" + value
    return value


def _append(sheet, values) -> None:
    """Строка, которая начинается с = + - @, в Excel стала бы формулой. Апостроф оставляет текст."""

    sheet.append([quote_formula(value) for value in values])


def _header_row(sheet, titles: list[str]) -> None:
    _append(sheet, titles)


def build_workbook(
    pops: Populations,
    financials: list[MoneyCell],
    year: int | None,
    *,
    version_id: int,
    territory: str,
    login: str,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = False,
    formed_at: datetime | None = None,
    header: Header | None = None,
) -> bytes:
    if header is None:
        header = build_header(
            pops.registry,
            pops.on_map,
            pops.signal_rows,
            financials,
            year,
            show_revenue=show_revenue,
            show_profit=show_profit,
            show_headcount=show_headcount,
        )
    book = Workbook()
    _education_sheet(book.active, "СУЗы", [org for org in pops.registry if org.type == "suz"])
    _education_sheet(book.create_sheet("Вузы"), "Вузы", [org for org in pops.registry if org.type == "vuz"])
    _school_sheet(book.create_sheet("Школы"), [org for org in pops.registry if org.type == "school"])
    _company_sheet(book.create_sheet("Компании"), pops.registry, header)
    _territory_sheet(book.create_sheet("Территории"), pops, header)
    _quality_sheet(book.create_sheet("Качество адресов"), pops.quality)
    _totals_sheet(book.create_sheet("Итоги"), header, version_id, territory, login, formed_at)
    _brief_sheet(book.create_sheet("Справка"), pops, financials, year, header, version_id, territory, login)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _education_sheet(sheet, title: str, rows: list[Org]) -> None:
    sheet.title = title
    _header_row(sheet, ["Наименование", "Субъект", "Населённый пункт", "Адрес", "Статус метки", "Головная или филиал"])
    for org in rows:
        _append(sheet, 
            [
                org.name,
                org.subject_name,
                org.settlement,
                org.address,
                marker_label(org),
                "филиал" if org.is_branch else "головная",
            ]
        )


def _school_sheet(sheet, rows: list[Org]) -> None:
    sheet.title = "Школы"
    _header_row(
        sheet,
        [
            "Наименование",
            "Регистрационный номер",
            "Краткое наименование",
            "Субъект",
            "Адрес",
            "Координаты",
            "Сайт",
            "Вид деятельности",
            "Форма собственности",
            "Статус метки",
        ],
    )
    for org in rows:
        coordinates = "" if org.lat is None or org.lon is None else f"{org.lat:.6f}, {org.lon:.6f}"
        _append(
            sheet,
            [
                org.name,
                org.reg_number,
                org.short_name,
                org.subject_name,
                org.address,
                coordinates,
                org.website,
                org.kind,
                org.ownership,
                marker_label(org),
            ],
        )


def _company_sheet(sheet, registry: list[Org], header: Header) -> None:
    sheet.title = "Компании"
    titles = [
        "Наименование",
        "ИНН",
        "Сегмент",
        "Субъект",
        "Населённый пункт",
        "Адрес",
        "Статус метки",
        "Выручка, руб.",
        "Участие выручки",
        "Чистая прибыль, руб.",
        "Участие прибыли",
        "Численность",
    ]
    _header_row(sheet, titles)
    _append(sheet, [NOTE])
    for org in registry:
        if org.type != "company":
            continue
        revenue_key = header.revenue.row_key.get(org.row_id)
        profit_key = header.profit.row_key.get(org.row_id)
        revenue_value = header.revenue.values.get(revenue_key) if revenue_key else None
        profit_value = header.profit.values.get(profit_key) if profit_key else None
        if header.revenue.buckets.get(revenue_key) not in {"N", "Q", "U"}:
            revenue_value = None
        if header.profit.buckets.get(profit_key) not in {"N", "U"}:
            profit_value = None
        headcount_key = header.headcount.row_key.get(org.row_id)
        headcount_value = header.headcount.values.get(headcount_key) if headcount_key else None
        _append(sheet, 
            [
                org.name,
                org.inn or "",
                org.segment,
                org.subject_name,
                org.settlement,
                org.address,
                marker_label(org),
                float(revenue_value) if revenue_value is not None else None,
                header.revenue.participation.get(org.row_id, ""),
                float(profit_value) if profit_value is not None else None,
                header.profit.participation.get(org.row_id, ""),
                float(headcount_value) if headcount_value is not None else None,
            ]
        )


def _territory_sheet(sheet, pops: Populations, header: Header) -> None:
    sheet.title = "Территории"
    _header_row(
        sheet,
        [
            "Субъект",
            "СУЗы в реестре",
            "СУЗы на карте",
            "Вузы в реестре",
            "Вузы на карте",
            "Школы в реестре",
            "Школы на карте",
            "Компании в реестре",
            "Компании на карте",
            "Сумма выручки, руб.",
            "Сигнал",
        ],
    )
    grouped: dict[str, list[Org]] = {}
    for org in pops.territorial:
        grouped.setdefault(org.subject_code, []).append(org)
    signal_codes = {item.subject_code for item in header.signal_list}
    for code, rows in sorted(grouped.items(), key=lambda item: subject_heading(item[0], item[1][0].subject_name)):
        _append(sheet, 
            [
                subject_heading(code, rows[0].subject_name),
                sum(1 for org in rows if org.type == "suz"),
                sum(1 for org in rows if org.type == "suz" and org.status == "on_map"),
                sum(1 for org in rows if org.type == "vuz"),
                sum(1 for org in rows if org.type == "vuz" and org.status == "on_map"),
                sum(1 for org in rows if org.type == "school"),
                sum(1 for org in rows if org.type == "school" and org.status == "on_map"),
                sum(1 for org in rows if org.type == "company"),
                sum(1 for org in rows if org.type == "company" and org.status == "on_map"),
                float(header.revenue.total) if header.revenue.total is not None else None,
                "да" if code in signal_codes else "нет",
            ]
        )


def _quality_sheet(sheet, rows: list[Org]) -> None:
    sheet.title = "Качество адресов"
    _header_row(sheet, ["Тип", "Наименование", "Адрес", "Статус", "Причина"])
    for org in rows:
        _append(sheet, [org.type, org.name, org.address, marker_label(org), org.exclude_reason])


def _totals_sheet(sheet, header: Header, version_id: int, territory: str, login: str, formed_at: datetime | None) -> None:
    sheet.title = "Итоги"
    moment = formed_at or datetime.now(MOSCOW)
    _append(sheet, ["Версия", version_id])
    _append(sheet, ["Территория", territory])
    _append(sheet, ["Дата формирования", moment.astimezone(MOSCOW).strftime("%d.%m.%Y")])
    _append(sheet, ["Учётная запись", login])
    _append(sheet, ["Сумма выручки, руб.", float(header.revenue.total) if header.revenue.total is not None else None])
    _append(sheet, ["Медиана выручки, руб.", float(header.revenue.median) if header.revenue.median is not None else None])
    _append(sheet, ["N", header.revenue.n])
    _append(sheet, ["B", header.revenue.b])
    _append(sheet, ["K", header.revenue.k])
    _append(sheet, ["Подпись", header.revenue.caption])
    _append(sheet, ["Показ суммы", header.revenue.total_text])
    _append(sheet, ["Показ медианы", header.revenue.median_text])
    _append(sheet, ["Площадок на одну образовательную организацию", header.ratio_text])
    _append(sheet, ["Доля на карте", header.share_text])


def _brief_sheet(sheet, pops, financials, year, header: Header, version_id: int, territory: str, login: str) -> None:
    sheet.title = "Справка"
    _append(sheet, [f"Территория: {territory}"])
    _append(sheet, [f"Версия: {version_id}"])
    _append(sheet, [f"Справку сформировал: {login}"])
    _append(sheet, [header.revenue.caption])
    _append(sheet, ["Соседство в одном контуре не означает договора."])
    for signal in header.signal_list:
        _append(sheet, [signal.text])
    for org, how in top_companies(pops.registry, financials, year):
        _append(sheet, [org.name, how])
    if any(value == PART_REPEAT for value in header.revenue.participation.values()):
        _append(sheet, [NOTE])
