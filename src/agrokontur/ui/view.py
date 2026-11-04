"""Срез экрана без Streamlit: шапка, маска и жетоны карты."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from agrokontur.domain.indicators import BY_CODE, INDICATORS, SNAPSHOT_YEAR, hidden_by_flags
from agrokontur.domain.metrics import Header, build_header
from agrokontur.domain.models import CompanyAttr, Filters, MoneyCell, Org, Selection
from agrokontur.domain.money import PART_CONFLICT, aggregate, format_millions
from agrokontur.domain.populations import (
    Populations,
    company_filter_active,
    education_filter_active,
    populations,
    subject_heading,
)
from agrokontur.domain.status import marker_label
from agrokontur.geo.contours import Catalog, outline_and_mask, polygonal

MOSCOW = ZoneInfo("Europe/Moscow")
EMPTY = {"type": "FeatureCollection", "features": []}


@dataclass
class Slice:
    selection: Selection
    filters: Filters
    pops: Populations
    header: Header
    territory_name: str
    note: str
    fit_token: str
    mask_token: str
    data_token: str
    bounds: list[list[float]] | None
    outline: dict | None
    mask: dict | None
    points: dict[str, dict]
    areas: dict = field(default_factory=lambda: {"type": "FeatureCollection", "features": []})
    area_lines: dict = field(default_factory=lambda: {"type": "FeatureCollection", "features": []})
    population_legend: list = field(default_factory=list)
    population_style: dict = field(default_factory=dict)
    registry_total: list = field(default_factory=list)


def _moscow(iso: str | None) -> datetime | None:
    if not iso:
        return None
    moment = datetime.fromisoformat(iso)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(MOSCOW)


def moscow_date(iso: str | None) -> str:
    moment = _moscow(iso)
    if moment is None:
        return ""
    return moment.strftime("%d.%m.%Y")


def moscow_clock(iso: str | None) -> str:
    """Часы журнала: в базе UTC, на экране московское время."""

    moment = _moscow(iso)
    if moment is None:
        return ""
    return moment.strftime("%d.%m.%Y %H:%M")


@dataclass
class AttrIndex:
    """Атрибуты версии один раз: строка → название → значение. Без списка из сотен тысяч объектов на щелчок."""

    by_row: dict[str, dict[str, str]]
    titles: list[str]
    sample_ids: frozenset[str]


def unit_label(factor: int) -> str:
    if factor == 1000:
        return "тыс. рублей"
    return "рубли"


def parse_bound(text: str) -> float | None:
    raw = (text or "").strip().replace(" ", "").replace("\u00a0", "").replace(",", ".")
    if not raw:
        return None
    return float(raw)


def money_bound(text: str) -> float | None:
    """Поле на экране — миллионы рублей, как в карточке. В срез уходят рубли."""

    raw = (text or "").strip().replace(" ", "").replace("\u00a0", "").replace(",", ".")
    if not raw:
        return None
    rubles = (Decimal(raw) * Decimal(1_000_000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return float(rubles)


def _optional_number(value):
    if value is None or value == "":
        return None
    return value


def filters_from(values: dict, year: int | None) -> Filters:
    types = set()
    if values.get("type_suz", True):
        types.add("suz")
    if values.get("type_vuz", True):
        types.add("vuz")
    if values.get("type_company", True):
        types.add("company")
    if values.get("type_school"):
        types.add("school")
    branch = values.get("branch") or "все"
    if branch in {"головная", "head"}:
        branch_code = "head"
    elif branch in {"филиал", "branch"}:
        branch_code = "branch"
    else:
        branch_code = ""
    return Filters(
        types_on=types,
        search=values.get("search") or "",
        hide_others=bool(values.get("hide_others")),
        year=year,
        revenue_min=_optional_number(values.get("revenue_min")),
        revenue_max=_optional_number(values.get("revenue_max")),
        profit_min=_optional_number(values.get("profit_min")),
        profit_max=_optional_number(values.get("profit_max")),
        profit_only_negative=bool(values.get("profit_only_negative")),
        profit_filled=bool(values.get("profit_filled")),
        headcount_min=_optional_number(values.get("headcount_min")),
        headcount_max=_optional_number(values.get("headcount_max")),
        kinds=set(values.get("kinds") or []),
        founders=set(values.get("founders") or []),
        ownerships=set(values.get("ownerships") or []),
        org_statuses=set(values.get("org_statuses") or []),
        branch=branch_code,
    )


def resolve_territory(
    book: Catalog,
    district_code: str | None,
    subject_code: str | None,
    settlement_code: str | None,
    municipal_code: str | None = None,
) -> tuple[Selection, list, str, str, str]:
    if not district_code:
        return Selection(), [], "russia", "Россия", ""
    district_name = book.districts.get(district_code, district_code)
    subjects = book.subjects_of(district_code)
    if not subject_code:
        union = book.district_geom(district_code)
        geoms = [union] if union is not None else [item.geom for item in subjects if item.geom is not None]
        codes = {item.code for item in subjects}
        title = f"Россия / {district_name}"
        return Selection(subject_codes=codes), geoms, f"district:{district_code}", title, ""
    subject = book.by_code(subject_code)
    subject_name = subject.name if subject else subject_code
    title = f"Россия / {district_name} / {subject_name}"
    if municipal_code:
        municipal = book.by_code(municipal_code)
        municipal_name = municipal.name if municipal else municipal_code
        title = f"{title} / {municipal_name}"
        note = ""
        if municipal is None or municipal.geom is None:
            note = "у муниципального округа нет полигона"
            geoms = [subject.geom] if subject and subject.geom is not None else []
        else:
            geoms = [municipal.geom]
        return (
            Selection(
                subject_codes={subject_code},
                municipal_code=municipal_code,
                municipal_name=municipal_name,
            ),
            geoms,
            f"municipal:{municipal_code}",
            title,
            note,
        )
    if not settlement_code:
        geoms = [subject.geom] if subject and subject.geom is not None else []
        return Selection(subject_codes={subject_code}), geoms, f"subject:{subject_code}", title, ""
    settlement = book.by_code(settlement_code)
    settlement_name = settlement.name if settlement else settlement_code
    title = f"{title} / {settlement_name}"
    note = ""
    if settlement is None or settlement.geom is None:
        note = "у населённого пункта нет полигона"
        geoms = [subject.geom] if subject and subject.geom is not None else []
    else:
        geoms = [settlement.geom]
    parent = settlement.subject_code if settlement else subject_code
    return (
        Selection(subject_codes={parent} if parent else set(), settlement_code=settlement_code, settlement_name=settlement_name),
        geoms,
        f"settlement:{settlement_code}",
        title,
        note,
    )


def _visual(geoms: list):
    prepared = []
    for geom in geoms:
        fixed = polygonal(geom)
        if fixed is None or fixed.is_empty:
            continue
        # Упрощение только для заливки. Покрытие точки считается по исходной геометрии.
        prepared.append(fixed.simplify(0.02, preserve_topology=True))
    return prepared


def company_chart_bars(rows: list[Org], subject_codes: set[str] | None) -> tuple[str, list[tuple[str, int]]]:
    """Столбцы диаграммы компаний. Сумма чисел равна числу компаний реестра, хвост собран в «остальные»."""

    companies = [org for org in rows if org.type == "company"]
    by_place = subject_codes is not None and len(subject_codes) == 1
    grouped: dict[str, int] = {}
    for org in companies:
        if by_place:
            label = org.settlement or "населённый пункт не указан"
        else:
            label = org.subject_name or "субъект не сопоставлен"
        grouped[label] = grouped.get(label, 0) + 1
    ordered = sorted(grouped.items(), key=lambda item: (-item[1], item[0]))
    head = ordered[:12]
    rest = sum(count for _name, count in ordered[12:])
    if rest:
        head.append(("остальные", rest))
    title = "Компании реестра по населённым пунктам" if by_place else "Компании реестра по субъектам"
    return title, head


def _points(rows: list[Org]) -> dict[str, dict]:
    grouped = {key: [] for key in ("suz", "vuz", "company", "school")}
    for org in rows:
        if org.type not in grouped or org.lat is None or org.lon is None:
            continue
        grouped[org.type].append(
            {
                "type": "Feature",
                "properties": {"row_id": org.row_id, "name": org.name},
                "geometry": {"type": "Point", "coordinates": [org.lon, org.lat]},
            }
        )
    return {
        key: {"type": "FeatureCollection", "features": features}
        for key, features in grouped.items()
    }


def _digest(rows: list[Org]) -> str:
    body = "|".join(f"{org.row_id}:{org.lat}:{org.lon}" for org in rows)
    return hashlib.sha1(body.encode()).hexdigest()[:12]


# Служебные поля Org в таблицу не выходят. Статус показывается ярлыком, не кодом.
HIDDEN_ORG_FIELDS = frozenset(
    {
        "row_id",
        "status",
        "exclude_reason",
        "revenue_sign_confirmed",
        "parent_row_id",
        "settlement_code",
        "subject_code",
        "municipal_code",
        "in_sample",
        "reg_number",
    }
)

ORG_COLUMN_TITLES = {
    "name": "Наименование",
    "short_name": "Краткое наименование",
    "type": "Тип",
    "inn": "ИНН",
    "ogrn": "ОГРН",
    "address": "Адрес",
    "subject_name": "Субъект",
    "municipal_name": "Муниципальный округ",
    "settlement": "Населённый пункт",
    "phone": "Телефон",
    "website": "Сайт",
    "okved": "ОКВЭД",
    "segment": "Сегмент",
    "kind": "Вид",
    "founder": "Учредитель",
    "ownership": "Форма собственности",
    "org_status": "Статус организации",
    "is_branch": "Филиал",
    "lat": "Широта",
    "lon": "Долгота",
    "precision": "Точность координат",
    "coord_source": "Источник координат",
    "accepted_without_inn": "Принята без ИНН",
    "in_sample": "В выборке",
}

FIELD_ORDER = (
    "name",
    "short_name",
    "type",
    "inn",
    "ogrn",
    "address",
    "subject_name",
    "municipal_name",
    "settlement",
    "phone",
    "website",
    "okved",
    "segment",
    "kind",
    "founder",
    "ownership",
    "org_status",
    "is_branch",
    "lat",
    "lon",
    "precision",
    "coord_source",
    "accepted_without_inn",
    "in_sample",
)

TYPE_LABEL = {"suz": "СУЗ", "vuz": "вуз", "company": "компания", "school": "школа"}
STATUS_COLUMN = "Статус"
PARTICIPATION_COLUMN = "Участие"
MISSING_YEAR = "—"
NOT_STATED = "не указано"
ALWAYS_ON_CARD = frozenset({"inn", "address", "website"})


@dataclass
class CardLine:
    label: str
    value: str


@dataclass
class YearGrid:
    years: list[int]
    rows: list[tuple[str, list[str]]]


@dataclass
class OrgCard:
    name: str
    lines: list[CardLine] = field(default_factory=list)
    grid: YearGrid | None = None
    neighbors: list[str] = field(default_factory=list)
    capital: str = ""


def visible_org_fields() -> list[str]:
    present = {item.name for item in fields(Org)}
    return [name for name in FIELD_ORDER if name in present and name not in HIDDEN_ORG_FIELDS]


def table_year(financials: list[MoneyCell], year: int | None) -> int | None:
    """Явный год фильтра. None — последний год каждой организации, как в aggregate."""

    del financials
    return year


def _decimal(amount: float | Decimal) -> Decimal:
    if isinstance(amount, Decimal):
        return amount
    if float(amount).is_integer():
        return Decimal(int(amount))
    return Decimal(str(amount))


def _money_key(org: Org) -> str | None:
    digits = "".join(ch for ch in (org.inn or "") if ch.isdigit())
    if len(digits) in (10, 12):
        return digits
    if org.accepted_without_inn:
        return org.row_id
    return None


def _cell_index(financials: list[MoneyCell]) -> dict[tuple[str, str, int], set[Decimal]]:
    grouped: dict[tuple[str, str, int], set[Decimal]] = {}
    for cell in financials:
        grouped.setdefault((cell.inn, cell.indicator, cell.year), set()).add(_decimal(cell.amount))
    return grouped


def _amounts(
    index: dict[tuple[str, str, int], set[Decimal]],
    org: Org,
    code: str,
    year: int | None,
) -> set[Decimal] | None:
    key = _money_key(org)
    if key is None or year is None:
        return None
    return index.get((key, code, year))


def _format_count(amount: Decimal) -> str:
    if amount == amount.to_integral_value():
        return str(int(amount))
    return format(amount, "f").replace(".", ",")


def _format_rub(amount: Decimal) -> str:
    sign = "−" if amount < 0 else ""
    whole = abs(amount).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return sign + f"{int(whole):,}".replace(",", " ")


def _format_indicator(code: str, amount: Decimal) -> str:
    spec = BY_CODE.get(code)
    display = spec.display if spec else "million"
    if display == "count":
        return _format_count(amount)
    if display == "rub":
        return _format_rub(amount)
    return format_millions(amount)


def _indicator_text(
    index: dict[tuple[str, str, int], set[Decimal]],
    org: Org,
    code: str,
    year: int | None,
    *,
    missing: str,
) -> str:
    amounts = _amounts(index, org, code, year)
    if not amounts:
        return missing
    if len(amounts) > 1:
        return PART_CONFLICT
    return _format_indicator(code, next(iter(amounts)))


def _status_text(org: Org) -> str:
    if org.status == "on_map":
        return "На карте"
    return f"метки нет: {marker_label(org)}"


def _org_text(org: Org, name: str) -> str:
    value = getattr(org, name)
    if name == "type":
        return TYPE_LABEL.get(str(value), str(value or ""))
    if name == "is_branch":
        return "филиал" if value else "головная"
    if name in {"accepted_without_inn", "in_sample"}:
        return "да" if value else ""
    if name in {"lat", "lon"}:
        if value is None:
            return ""
        try:
            number = float(value)
        except (TypeError, ValueError):
            return ""
        if number != number:
            return ""
        return str(number)
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"none", "nan"}:
        return ""
    return text


def _attr_columns(attrs: list[CompanyAttr], row_ids: set[str], used: set[str]) -> tuple[dict[str, dict[str, str]], list[str]]:
    by_row: dict[str, dict[str, str]] = {}
    titles: list[str] = []
    rename: dict[str, str] = {}
    for attr in sorted(attrs, key=lambda item: (item.ord, item.title)):
        if attr.row_id not in row_ids or not attr.title:
            continue
        value = (attr.value or "").strip()
        if value.lower() in {"none", "nan"}:
            value = ""
        if attr.title not in rename:
            title = attr.title
            step = 2
            while title in used or title in rename.values():
                title = f"{attr.title} (файл)" if step == 2 else f"{attr.title} (файл {step})"
                step += 1
            rename[attr.title] = title
            titles.append(title)
        by_row.setdefault(attr.row_id, {})[rename[attr.title]] = value
    return by_row, titles


def _indicator_columns(financials: list[MoneyCell]) -> list[str]:
    present = {cell.indicator for cell in financials}
    ordered = [item.code for item in INDICATORS if item.yearly or item.code in present or item.code == "capital"]
    unknown = sorted(code for code in present if code not in BY_CODE)
    return ordered + unknown


def _visible_codes(
    financials: list[MoneyCell],
    *,
    show_revenue: bool,
    show_profit: bool,
    show_headcount: bool,
) -> list[str]:
    hidden = hidden_by_flags(
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
    )
    codes = []
    for code in _indicator_columns(financials):
        if code in hidden:
            continue
        if code not in BY_CODE and not show_revenue:
            continue
        codes.append(code)
    return codes


def _grouped_years(
    index: dict[tuple[str, str, int], set[Decimal]],
) -> dict[tuple[str, str], dict[int, set[Decimal]]]:
    grouped: dict[tuple[str, str], dict[int, set[Decimal]]] = {}
    for (key, code, item_year), amounts in index.items():
        grouped.setdefault((key, code), {})[item_year] = amounts
    return grouped


def _resolve_display(
    grouped: dict[tuple[str, str], dict[int, set[Decimal]]],
    org: Org,
    code: str,
    year: int | None,
) -> tuple[int | None, set[Decimal] | None]:
    """Явный год или последний год ключа. Конфликт любого года не подменяет другой год."""

    key = _money_key(org)
    if key is None:
        return None, None
    by_year = grouped.get((key, code), {})
    if year is not None:
        return year, by_year.get(year)
    yearly = {item_year: amounts for item_year, amounts in by_year.items() if item_year != SNAPSHOT_YEAR}
    if not yearly:
        return None, None
    if any(len(amounts) > 1 for amounts in yearly.values()):
        return None, {Decimal(0), Decimal(1)}
    chosen = max(yearly)
    return chosen, yearly[chosen]


def _format_amounts(code: str, amounts: set[Decimal] | None) -> str:
    if not amounts:
        return ""
    if len(amounts) > 1:
        return PART_CONFLICT
    return _format_indicator(code, next(iter(amounts)))


def _index_from_attrs(attrs: list[CompanyAttr]) -> tuple[dict[str, dict[str, str]], list[str]]:
    by_row: dict[str, dict[str, str]] = {}
    titles: list[str] = []
    seen: set[str] = set()
    for attr in sorted(attrs, key=lambda item: (item.ord, item.title)):
        if not attr.title:
            continue
        value = (attr.value or "").strip()
        if value.lower() in {"none", "nan"}:
            value = ""
        by_row.setdefault(attr.row_id, {})[attr.title] = value
        if attr.title not in seen:
            seen.add(attr.title)
            titles.append(attr.title)
    return by_row, titles


def _project_attrs(
    attr_by_row: dict[str, dict[str, str]],
    titles: list[str],
    row_ids: set[str],
    used: set[str],
) -> tuple[dict[str, dict[str, str]], list[str]]:
    present: set[str] = set()
    for row_id in row_ids:
        present.update(attr_by_row.get(row_id, {}))
    rename: dict[str, str] = {}
    shown_titles: list[str] = []
    for title in titles:
        if title not in present:
            continue
        shown = title
        step = 2
        while shown in used or shown in rename.values():
            shown = f"{title} (файл)" if step == 2 else f"{title} (файл {step})"
            step += 1
        rename[title] = shown
        shown_titles.append(shown)
    projected: dict[str, dict[str, str]] = {}
    for row_id in row_ids:
        raw = attr_by_row.get(row_id)
        if not raw:
            continue
        projected[row_id] = {rename[title]: raw[title] for title in titles if title in raw and title in rename}
    return projected, shown_titles


def attrs_for_rows(index: AttrIndex, row_ids: set[str]) -> list[CompanyAttr]:
    """Атрибуты только видимых строк. Полный индекс версии при этом не копируется."""

    out: list[CompanyAttr] = []
    for row_id in row_ids:
        raw = index.by_row.get(row_id)
        if not raw:
            continue
        for ord_, title in enumerate(index.titles):
            if title in raw:
                out.append(CompanyAttr(row_id, ord_, title, raw[title]))
    return out


def company_column_records(
    rows: list[Org],
    financials: list[MoneyCell] | None = None,
    attrs: list[CompanyAttr] | None = None,
    *,
    year: int | None = None,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = True,
    attr_by_row: dict[str, dict[str, str]] | None = None,
    attr_titles: list[str] | None = None,
) -> dict[str, dict[str, str]]:
    """Колонки компаний без «Участия»: его считают по срезу, а не по всей версии."""

    cells = list(financials or [])
    index = _cell_index(cells)
    grouped = _grouped_years(index)
    shown_year = table_year(cells, year)
    ordered = list(rows)
    row_ids = {org.row_id for org in ordered}
    codes = _visible_codes(
        cells,
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
    )
    indicator_titles = [(BY_CODE[code].title_ru if code in BY_CODE else code) for code in codes]
    year_column = "Год выручки" if show_revenue and shown_year is None else ""
    used = set(ORG_COLUMN_TITLES.values()) | {STATUS_COLUMN, PARTICIPATION_COLUMN, year_column, *indicator_titles}
    if attr_by_row is None:
        attr_by_row, attr_titles = _index_from_attrs(list(attrs or []))
    built, titles = _project_attrs(attr_by_row, list(attr_titles or []), row_ids, used)
    records: dict[str, dict[str, str]] = {}
    for org in ordered:
        record: dict[str, str] = {}
        for name in visible_org_fields():
            record[ORG_COLUMN_TITLES[name]] = _org_text(org, name)
        record[STATUS_COLUMN] = _status_text(org)
        extra = built.get(org.row_id, {})
        for title in titles:
            record[title] = extra.get(title, "")
        revenue_year = None
        for code in codes:
            spec = BY_CODE.get(code)
            title = spec.title_ru if spec else code
            if spec is not None and not spec.yearly:
                record[title] = _format_amounts(code, _amounts(index, org, code, SNAPSHOT_YEAR))
                continue
            item_year, amounts = _resolve_display(grouped, org, code, shown_year)
            record[title] = _format_amounts(code, amounts)
            if code == "revenue":
                revenue_year = item_year
        if year_column:
            record[year_column] = "" if revenue_year is None else str(revenue_year)
        records[org.row_id] = record
    return records


def slice_company_records(
    rows: list[Org],
    financials: list[MoneyCell] | None,
    base: dict[str, dict[str, str]],
    *,
    year: int | None,
    show_revenue: bool,
) -> tuple[list[Org], list[dict[str, str]]]:
    """Порядок и участие считаются по видимым строкам. Кэш версии их не подставляет."""

    cells = list(financials or [])
    shown_year = table_year(cells, year)
    ordered = list(rows)
    grouped = _grouped_years(_cell_index(cells))
    ordered.sort(key=lambda org: _revenue_sort_key(org, grouped, shown_year))
    participation = aggregate(ordered, cells, "revenue", shown_year).participation if show_revenue else {}
    records: list[dict[str, str]] = []
    for org in ordered:
        source = base.get(org.row_id)
        record = dict(source) if source else {}
        if show_revenue:
            record[PARTICIPATION_COLUMN] = participation.get(org.row_id, "")
        records.append(record)
    return ordered, records


def org_table_records(
    rows: list[Org],
    financials: list[MoneyCell] | None = None,
    attrs: list[CompanyAttr] | None = None,
    *,
    year: int | None = None,
    company: bool = False,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = True,
) -> tuple[list[Org], list[dict[str, str]]]:
    """Строки таблицы и словари колонок. Пустая ячейка показателя — пустая строка, не ноль."""

    if company:
        base = company_column_records(
            rows,
            financials,
            attrs,
            year=year,
            show_revenue=show_revenue,
            show_profit=show_profit,
            show_headcount=show_headcount,
        )
        return slice_company_records(rows, financials, base, year=year, show_revenue=show_revenue)
    cells = list(financials or [])
    ordered = list(rows)
    row_ids = {org.row_id for org in ordered}
    used = set(ORG_COLUMN_TITLES.values()) | {STATUS_COLUMN, PARTICIPATION_COLUMN}
    attr_by_row, attr_titles = _attr_columns(list(attrs or []), row_ids, used)
    records: list[dict[str, str]] = []
    for org in ordered:
        record: dict[str, str] = {}
        for name in visible_org_fields():
            record[ORG_COLUMN_TITLES[name]] = _org_text(org, name)
        record[STATUS_COLUMN] = _status_text(org)
        extra = attr_by_row.get(org.row_id, {})
        for title in attr_titles:
            record[title] = extra.get(title, "")
        records.append(record)
    return ordered, records


def _revenue_sort_key(
    org: Org,
    grouped: dict[tuple[str, str], dict[int, set[Decimal]]],
    year: int | None,
) -> tuple:
    _item_year, amounts = _resolve_display(grouped, org, "revenue", year)
    if not amounts or len(amounts) != 1:
        return (1, Decimal(0), org.name, org.row_id)
    return (0, -next(iter(amounts)), org.name, org.row_id)


def _org_years(index: dict[tuple[str, str, int], set[Decimal]], org: Org) -> list[int]:
    key = _money_key(org)
    if key is None:
        return []
    years = {
        item_year
        for (cell_key, _code, item_year) in index
        if cell_key == key and item_year and item_year != SNAPSHOT_YEAR
    }
    return sorted(years)


def build_org_card(
    org: Org,
    financials: list[MoneyCell] | None = None,
    attrs: list[CompanyAttr] | None = None,
    neighbors: list[str] | None = None,
    *,
    registry: list[Org] | None = None,
    year: int | None = None,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = True,
) -> OrgCard:
    """Карточка: непустые поля и сетка лет. Пустой год — «—», не ноль. У образования сетки нет."""

    cells = list(financials or [])
    index = _cell_index(cells)
    lines: list[CardLine] = []
    for name in visible_org_fields():
        if name == "name":
            continue
        text = _org_text(org, name)
        if name in ALWAYS_ON_CARD and not text:
            text = NOT_STATED
        if not text:
            continue
        lines.append(CardLine(ORG_COLUMN_TITLES[name], text))
    lines.append(CardLine(STATUS_COLUMN, _status_text(org)))
    if org.exclude_reason.strip():
        lines.append(CardLine("Причина исключения", org.exclude_reason.strip()))
    if org.parent_row_id.strip():
        lines.append(CardLine("Головная организация", org.parent_row_id.strip()))
    used = {ORG_COLUMN_TITLES[name] for name in visible_org_fields()} | {STATUS_COLUMN}
    attr_by_row, attr_titles = _attr_columns(list(attrs or []), {org.row_id}, used)
    for title in attr_titles:
        value = attr_by_row.get(org.row_id, {}).get(title, "")
        if value:
            lines.append(CardLine(title, value))
    grid = None
    capital = ""
    if org.type == "company":
        years = _org_years(index, org)
        codes = [
            code
            for code in _visible_codes(
                cells,
                show_revenue=show_revenue,
                show_profit=show_profit,
                show_headcount=show_headcount,
            )
            if BY_CODE.get(code) is None or BY_CODE[code].yearly
        ]
        rows = [
            (BY_CODE[code].title_ru if code in BY_CODE else code, [
                _indicator_text(index, org, code, item_year, missing=MISSING_YEAR) for item_year in years
            ])
            for code in codes
            if any(_amounts(index, org, code, item_year) for item_year in years)
        ]
        if years and rows:
            grid = YearGrid(years, rows)
        if show_revenue and BY_CODE.get("capital") is not None:
            capital = _indicator_text(index, org, "capital", SNAPSHOT_YEAR, missing="")
        shown_year = table_year(cells, year)
        if show_revenue:
            part = aggregate(registry or [org], cells, "revenue", shown_year).participation.get(org.row_id, "")
            if part:
                lines.append(CardLine(PARTICIPATION_COLUMN, part))
    return OrgCard(
        name=org.name,
        lines=lines,
        grid=grid,
        neighbors=list(neighbors or [])[:12],
        capital=capital,
    )


def territory_table_rows(view: Slice) -> list[dict[str, object]]:
    """Сводная таблица внизу страницы. Считает тот же территориальный срез, что шапка и карта."""

    grouped: dict[str, list[Org]] = {}
    for org in view.pops.territorial:
        grouped.setdefault(org.subject_code, []).append(org)
    signal_codes = {item.subject_code for item in view.header.signal_list}
    records = []
    ordered = sorted(grouped.items(), key=lambda item: subject_heading(item[0], item[1][0].subject_name))
    for code, rows in ordered:
        records.append(
            {
                "Субъект": subject_heading(code, rows[0].subject_name),
                "СУЗы": sum(1 for org in rows if org.type == "suz"),
                "Вузы": sum(1 for org in rows if org.type == "vuz"),
                "Школы": sum(1 for org in rows if org.type == "school"),
                "Компании": sum(1 for org in rows if org.type == "company"),
                "На карте": sum(1 for org in rows if org.status == "on_map"),
                "Сигнал": "да" if code in signal_codes else "нет",
            }
        )
    return records


def build_slice(
    orgs: list[Org],
    financials: list[MoneyCell],
    selection: Selection,
    filters: Filters,
    *,
    geoms: list,
    fit_token: str,
    territory_name: str,
    contour_note: str,
    show_revenue: bool,
    show_profit: bool,
    show_headcount: bool,
) -> Slice:
    pops = populations(orgs, selection, filters, financials)
    layers_changed = (set(filters.types_on) - {"school"}) != {"suz", "vuz", "company"}
    attribute_on = (
        layers_changed
        or bool(filters.search.strip())
        or filters.hide_others
        or education_filter_active(filters)
        or company_filter_active(filters)
    )
    header = build_header(
        pops.registry,
        pops.on_map,
        pops.signal_rows,
        financials,
        filters.year,
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
        attribute_filters_on=attribute_on,
    )
    bounds = None
    outline = None
    mask = None
    if fit_token != "russia" and geoms:
        try:
            outline, mask, bounds = outline_and_mask(_visual(geoms))
        except Exception:
            outline, mask, bounds = None, None, None
    return Slice(
        selection=selection,
        filters=filters,
        pops=pops,
        header=header,
        territory_name=territory_name,
        note=contour_note,
        fit_token=fit_token,
        mask_token=fit_token,
        data_token=_digest(pops.on_map),
        bounds=bounds,
        outline=outline,
        mask=mask,
        points=_points(pops.on_map),
    )


def focus_population(view: Slice, inside_ids: set[str], financials: list) -> None:
    """Карта и таблицы — только точки внутри фильтра. «В реестре», качество и доля считаются по всему срезу."""

    full_registry = list(view.pops.registry)
    focused_on_map = [org for org in view.pops.on_map if org.row_id in inside_ids]
    view.registry_total = full_registry
    view.header = build_header(
        full_registry,
        focused_on_map,
        view.pops.signal_rows,
        financials,
        view.filters.year,
        show_revenue=view.header.show_revenue,
        show_profit=view.header.show_profit,
        show_headcount=view.header.show_headcount,
        attribute_filters_on=bool(view.header.signal_note),
    )
    view.pops.registry = [org for org in full_registry if org.row_id in inside_ids]
    view.pops.on_map = focused_on_map
    view.pops.territorial = [org for org in view.pops.territorial if org.row_id in inside_ids]
    view.points = _points(focused_on_map)
    view.data_token = _digest(focused_on_map)
