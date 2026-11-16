"""Состав PDF из уже посчитанного среза. Страницу этот модуль не рисует и не замедляет."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from agrokontur.domain.analysis import (
    format_density,
    format_km2,
    format_people,
    selected_indicators,
)
from agrokontur.domain.analysis import TerritoryFacts
from agrokontur.domain.indicators import BY_CODE, INDICATORS, SNAPSHOT_YEAR, hidden_by_flags, series
from agrokontur.domain.metrics import top_companies
from agrokontur.domain.models import MoneyCell
from agrokontur.domain.money import format_millions
from agrokontur.export.book import MOSCOW
from agrokontur.geo.population_filter import EDGE_LABELS, EDGE_VALUES
from agrokontur.ui.view import Slice, company_chart_bars, territory_table_rows

UNSET = "не задан"
MARKER_LEGEND = (
    ("СУЗ", "#FCBC48"),
    ("вуз", "#9CD83C"),
    ("компания", "#5858F8"),
    ("школа", "#237F99"),
)
_TABLE_HEADERS = ["Субъект", "СУЗы", "Вузы", "Школы", "Компании", "На карте", "Сигнал"]


@dataclass
class SliceScope:
    """Территория и численность так, как они выбраны на странице. Пустое — фильтр не задан."""

    district_name: str = ""
    subject_name: str = ""
    municipal_name: str = ""
    settlement_name: str = ""
    population_available: bool = True
    population_toggle: bool = False
    population_active: bool = False
    population_lo: int = 0
    population_hi: int | None = None
    population_bands: tuple[str, ...] = ()
    population_caption: str = ""
    facts: TerritoryFacts | None = None
    # Нет файла школ: клетка на экране пустая, даже если фильтр по умолчанию считает слой включённым.
    schools_present: bool = True


@dataclass
class PdfDocument:
    formed_at: datetime
    login: str
    territory: str
    version_id: int
    note: str
    disclaimer: str
    filters: list[tuple[str, str]]
    map_image: bytes | None
    map_note: str
    marker_legend: list[tuple[str, str]]
    population_legend_title: str
    population_legend: list[str]
    cards: list[tuple[str, str, str]]
    money: list[tuple[str, str, str]]
    bars_title: str
    bars: list[tuple[str, str]]
    yearly_headers: list[str]
    yearly_rows: list[list[str]]
    calculations: list[tuple[str, str, str]]
    leaders: list[tuple[str, str]]
    signals_note: str
    signals: list[str]
    table_headers: list[str]
    table_rows: list[list[str]]
    table_empty: str
    quality_note: str


def assemble_report(
    view: Slice,
    financials: list[MoneyCell],
    *,
    login: str,
    version_id: int,
    scope: SliceScope,
    formed_at: datetime | None = None,
    map_image: bytes | None = None,
    map_error: str = "",
    disclaimer: str = "",
) -> PdfDocument:
    moment = formed_at or datetime.now(MOSCOW)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=MOSCOW)
    header = view.header
    yearly_headers, yearly_rows = _yearly(view, financials)
    table_rows = [
        [str(record[name]) for name in _TABLE_HEADERS]
        for record in territory_table_rows(view)
    ]
    bars_title, bars = _bars(view)
    legend = [str(item.get("label") or "") for item in (view.population_legend or []) if item.get("label")]
    title = (view.population_style or {}).get("title") or "Население"
    if map_image:
        map_note = "Снимок текущего экрана: тот же охват, слои, заливка и маркеры."
    elif map_error:
        map_note = "Снимок карты не получен. " + map_error
    else:
        map_note = "Снимок карты не получен."
    quality = len(view.pops.quality)
    unmatched = len(view.pops.unmatched)
    quality_note = (
        f"Качество адресов: {quality}. "
        + (f"Без субъекта, видно только по России: {unmatched}." if unmatched else "Без субъекта: нет.")
    )
    return PdfDocument(
        formed_at=moment,
        login=(login or "").strip() or "недоступен",
        territory=view.territory_name,
        version_id=version_id,
        note=view.note or "",
        disclaimer=disclaimer,
        filters=_filters(view, scope),
        map_image=map_image,
        map_note=map_note,
        marker_legend=list(MARKER_LEGEND),
        population_legend_title=str(title),
        population_legend=legend,
        cards=_cards(view),
        money=_money(view),
        bars_title=bars_title,
        bars=bars,
        yearly_headers=yearly_headers,
        yearly_rows=yearly_rows,
        calculations=_calculations(view, scope.facts),
        leaders=[(org.name, how) for org, how in top_companies(view.pops.registry, financials, view.filters.year)],
        signals_note=header.signal_note,
        signals=[item.text for item in header.signal_list],
        table_headers=list(_TABLE_HEADERS),
        table_rows=table_rows,
        table_empty="В контуре нет строк реестра",
        quality_note=quality_note,
    )


def parse_camera(event: dict | None) -> tuple[float, float, float, float, float] | None:
    """Центр и масштаб после сдвига карты. None — это не событие камеры."""

    if not isinstance(event, dict) or event.get("event") not in {"camera", "snapshot"}:
        return None
    if "lng" not in event or "lat" not in event or "zoom" not in event:
        return None
    try:
        return (
            round(float(event["lng"]), 5),
            round(float(event["lat"]), 5),
            round(float(event["zoom"]), 2),
            round(float(event.get("bearing") or 0), 1),
            round(float(event.get("pitch") or 0), 1),
        )
    except (KeyError, TypeError, ValueError):
        return None


def offered_pdf_is_stale(offered_sig: str, current_sig: str) -> bool:
    """Готовый файл нельзя скачать снова, если срез уже другой."""

    return bool(offered_sig) and offered_sig != current_sig


def pdf_ready(
    token: str,
    image_token: str,
    offered_sig: str,
    current_sig: str,
    taken_camera,
    current_camera,
) -> bool:
    """Файл на кнопке — это кадр на момент снимка. Сдвиг или масштаб требуют новый кадр."""

    if not token or image_token != token or offered_sig != current_sig:
        return False
    if taken_camera is not None and current_camera is not None and tuple(taken_camera) != tuple(current_camera):
        return False
    return True


def pdf_control(
    token: str,
    image_token: str,
    offered_sig: str,
    current_sig: str,
    taken_camera,
    current_camera,
) -> str:
    """Что показать вместо кнопки: готовый файл, ожидание снимка или саму кнопку.

    Сдвиг после готового файла не должен оставлять «Снимаем карту…»:
    картинка по старому жетону уже есть, просто она больше не про текущий охват.
    """

    if pdf_ready(token, image_token, offered_sig, current_sig, taken_camera, current_camera):
        return "ready"
    if token and offered_sig == current_sig and image_token != token:
        return "waiting"
    return "ask"


def report_signature(view: Slice, scope: SliceScope, version_id: int) -> str:
    """Меняется вместе со срезом. Положение карты сюда не входит: его сравнивает pdf_ready."""

    filters = view.filters
    payload = {
        "version": int(version_id),
        "territory": view.territory_name,
        "fit": view.fit_token,
        "data": view.data_token,
        "types": sorted(filters.types_on),
        "search": filters.search,
        "hide": filters.hide_others,
        "year": filters.year,
        "revenue": [filters.revenue_min, filters.revenue_max],
        "profit": [filters.profit_min, filters.profit_max, filters.profit_only_negative, filters.profit_filled],
        "head": [filters.headcount_min, filters.headcount_max],
        "kinds": sorted(filters.kinds),
        "founders": sorted(filters.founders),
        "ownerships": sorted(filters.ownerships),
        "statuses": sorted(filters.org_statuses),
        "branch": filters.branch,
        "population_lo": scope.population_lo,
        "population_hi": scope.population_hi,
        "population_active": scope.population_active,
        "population_toggle": scope.population_toggle,
        "bands": list(scope.population_bands),
        "district": scope.district_name,
        "subject": scope.subject_name,
        "municipal": scope.municipal_name,
        "settlement": scope.settlement_name,
        "legend": len(view.population_legend or []),
        "registry": view.header.company_registry,
        "on_map": view.header.company_map,
        "schools_present": scope.schools_present,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def _filters(view: Slice, scope: SliceScope) -> list[tuple[str, str]]:
    filters = view.filters
    rows = [
        ("Территория", view.territory_name or UNSET),
        ("Округ", scope.district_name or UNSET),
        ("Субъект", scope.subject_name or UNSET),
        ("Муниципальное образование", scope.municipal_name or UNSET),
        ("Населённый пункт", scope.settlement_name or UNSET),
        ("Заливка «Население»", "включена" if scope.population_toggle else "выключена"),
        ("Численность населения", _population_range(scope)),
        ("Классы населения", ", ".join(scope.population_bands) if scope.population_active and scope.population_bands else UNSET),
        ("Итог фильтра населения", scope.population_caption or UNSET),
        ("СУЗы", _layer("suz", filters.types_on)),
        ("Вузы", _layer("vuz", filters.types_on)),
        ("Компании", _layer("company", filters.types_on)),
        ("Школы", _school_layer(filters.types_on, scope.schools_present)),
        ("Скрыть чужой тип", "да" if filters.hide_others else UNSET),
        ("Поиск", filters.search.strip() or UNSET),
        ("Вид", _joined(filters.kinds)),
        ("Учредитель", _joined(filters.founders)),
        ("Форма собственности", _joined(filters.ownerships)),
        ("Статус организации", _joined(filters.org_statuses)),
        ("Головная или филиал", _branch(filters.branch)),
        ("Год показателя", "последний год" if filters.year is None else str(filters.year)),
        ("Выручка от", _hidden_or_bound(filters.revenue_min, shown=view.header.show_revenue, millions=True)),
        ("Выручка до", _hidden_or_bound(filters.revenue_max, shown=view.header.show_revenue, millions=True)),
        ("Прибыль от", _hidden_or_bound(filters.profit_min, shown=view.header.show_profit, millions=True)),
        ("Прибыль до", _hidden_or_bound(filters.profit_max, shown=view.header.show_profit, millions=True)),
        ("Только отрицательная прибыль", _flag(filters.profit_only_negative, shown=view.header.show_profit)),
        ("Только заполненная прибыль", _flag(filters.profit_filled, shown=view.header.show_profit)),
        ("Численность сотрудников от", _hidden_or_bound(filters.headcount_min, shown=view.header.show_headcount, millions=False)),
        ("Численность сотрудников до", _hidden_or_bound(filters.headcount_max, shown=view.header.show_headcount, millions=False)),
    ]
    return rows


def _cards(view: Slice) -> list[tuple[str, str, str]]:
    header = view.header
    cards = [
        ("СУЗы", str(header.suz_map), f"на карте · в реестре {header.suz_registry}"),
        ("Вузы", str(header.vuz_map), f"на карте · в реестре {header.vuz_registry}"),
    ]
    if "school" in view.filters.types_on:
        school_rows = view.registry_total or view.pops.registry
        school_registry = sum(1 for org in school_rows if org.type == "school")
        school_map = sum(1 for org in view.pops.on_map if org.type == "school")
        cards.append(("Школы", str(school_map), f"на карте · в реестре {school_registry}"))
    cards.extend(
        [
            ("Компании", str(header.company_map), f"на карте · в реестре {header.company_registry}"),
            ("Площадок на одну образовательную", header.ratio_text, "отношение компаний реестра к СУЗам и вузам"),
            ("Доля на карте", header.share_text, "строки с меткой от строк реестра"),
        ]
    )
    return cards


def _money(view: Slice) -> list[tuple[str, str, str]]:
    header = view.header
    sites = header.company_registry
    rows = []
    if header.show_revenue:
        rows.append(_money_line("Выручка", header.revenue, header.revenue_message, sites, millions=True))
    if header.show_profit:
        rows.append(_money_line("Прибыль", header.profit, header.profit_message, sites, millions=True))
    if header.show_headcount:
        rows.append(_money_line("Численность", header.headcount, "", sites, millions=False))
    return rows


def _money_line(title: str, result, message: str, sites: int, *, millions: bool) -> tuple[str, str, str]:
    if message == "нет компаний в расчёте":
        return title, message, "показатель не заменяется нулём"
    if message:
        return title, message, "сумма не заменяется нулём"
    if millions:
        value = result.total_text
        unit = f"млн руб. · медиана {result.median_text}"
    else:
        value = "не определено" if result.total is None else str(int(result.total))
        median = "не определено" if result.median is None else str(int(result.median))
        unit = f"человек · медиана {median}"
    years = ", ".join(f"{year}: {count}" for year, count in result.years.items())
    note = f"{unit}. {result.caption}"
    if years:
        note += ". " + years
    note += f". площадок в реестре: {sites}"
    return title, value, note


def _bars(view: Slice) -> tuple[str, list[tuple[str, str]]]:
    rows = [org for org in view.pops.registry if org.type == "company"]
    title, head = company_chart_bars(view.pops.registry, view.selection.subject_codes)
    if len(rows) < 2 or len(head) < 2:
        return "", []
    return title, [(name, str(count)) for name, count in head]


def _yearly(view: Slice, financials: list[MoneyCell]) -> tuple[list[str], list[list[str]]]:
    headers = ["Показатель", "Год", "Сумма", "Медиана"]
    orgs = view.pops.registry
    codes = _codes(orgs, financials, view)
    if not codes:
        return headers, []
    years = _years(orgs, financials)
    confirmed = {org.inn for org in orgs if org.revenue_sign_confirmed and org.inn}
    rows: list[list[str]] = []
    for code in codes:
        spec = BY_CODE.get(code)
        points = series(orgs, financials, code, years or None, confirmed or None)
        title = spec.title_ru if spec is not None else code
        for point in points:
            if point.year is None or point.year == SNAPSHOT_YEAR:
                year = "на дату файла"
            else:
                year = str(point.year)
            rows.append([title, year, _figure(spec, point.total), _figure(spec, point.median)])
    return headers, rows


def _calculations(view: Slice, facts: TerritoryFacts | None) -> list[tuple[str, str, str]]:
    header = view.header
    rows: list[tuple[str, str, str]] = []
    area = None if facts is None else facts.area_km2
    residents = None if facts is None else facts.residents
    if facts is not None:
        density_note = facts.residents_note or "чел. на км² по контуру выбранной территории"
        rows.append(("Площадь", format_km2(facts.area_km2), "контур выбранной территории"))
        rows.append(("Население", format_people(facts.residents), facts.residents_note or "Росстат, муниципальные образования"))
        rows.append(("Плотность населения", format_density(facts.density), density_note))
    rows.extend(
        selected_indicators(
            suz=header.suz_registry,
            vuz=header.vuz_registry,
            companies=header.company_registry,
            area_km2=area,
            residents=residents,
            revenue=header.revenue.total,
            profit=header.profit.total,
            headcount=header.headcount.total,
            revenue_hidden=not header.show_revenue,
            profit_hidden=not header.show_profit,
            headcount_hidden=not header.show_headcount,
        )
    )
    return rows


def _codes(orgs, financials, view: Slice) -> list[str]:
    keys = _money_keys(orgs)
    present = {cell.indicator for cell in financials if cell.inn in keys}
    hidden = hidden_by_flags(
        show_revenue=view.header.show_revenue,
        show_profit=view.header.show_profit,
        show_headcount=view.header.show_headcount,
    )
    ordered = [item.code for item in INDICATORS if item.code in present and item.code not in hidden]
    if view.header.show_revenue:
        ordered.extend(sorted(code for code in present if code not in BY_CODE and code not in hidden))
    return ordered


def _years(orgs, financials) -> list[int]:
    keys = _money_keys(orgs)
    found = {cell.year for cell in financials if cell.inn in keys and cell.year and cell.year != SNAPSHOT_YEAR}
    if not found:
        return []
    return list(range(min(found), max(found) + 1))


def _money_keys(orgs) -> set[str]:
    keys = set()
    for org in orgs:
        if org.type != "company":
            continue
        digits = "".join(char for char in (org.inn or "") if char.isdigit())
        if len(digits) in (10, 12):
            keys.add(digits)
        elif org.accepted_without_inn:
            keys.add(org.row_id)
    return keys


def _figure(spec, value) -> str:
    if value is None:
        return "нет значения"
    if spec is not None and spec.display == "count":
        return _grouped(int(value))
    if spec is not None and spec.display == "rub":
        return _grouped(int(value)) + " руб."
    return format_millions(value)


def _population_range(scope: SliceScope) -> str:
    if not scope.population_available or not scope.population_active:
        return UNSET
    right = "и выше" if scope.population_hi is None else _edge(scope.population_hi)
    return f"от {_edge(scope.population_lo)} до {right}"


def _edge(value: int) -> str:
    values = list(EDGE_VALUES)
    if value in values:
        return EDGE_LABELS[values.index(value)]
    return str(value)


def _layer(code: str, types_on: set[str]) -> str:
    return "включён" if code in types_on else "выключен"


def _school_layer(types_on: set[str], schools_present: bool) -> str:
    if not schools_present:
        return "выключен"
    return _layer("school", types_on)


def _joined(values: set[str]) -> str:
    if not values:
        return UNSET
    return ", ".join(sorted(values))


def _branch(value: str) -> str:
    if value == "head":
        return "головная"
    if value == "branch":
        return "филиал"
    return UNSET


def _flag(enabled: bool, *, shown: bool) -> str:
    if not shown:
        return "скрыто в версии"
    return "да" if enabled else UNSET


def _hidden_or_bound(value: float | None, *, shown: bool, millions: bool) -> str:
    if not shown:
        return "скрыто в версии"
    if value is None:
        return UNSET
    if not millions:
        if float(value).is_integer():
            return _grouped(int(value))
        return f"{value:.1f}".replace(".", ",")
    amount = value / 1_000_000
    if float(amount).is_integer():
        shown_amount = _grouped(int(amount))
    else:
        shown_amount = f"{amount:.1f}".replace(".", ",")
    return shown_amount + " млн руб."


def _grouped(value: int) -> str:
    return f"{value:,}".replace(",", "\u00a0")
