"""Срез экрана без Streamlit: шапка, маска и жетоны карты."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from agrokontur.domain.metrics import Header, build_header
from agrokontur.domain.models import Filters, MoneyCell, Org, Selection
from agrokontur.domain.populations import Populations, company_filter_active, education_filter_active, populations
from agrokontur.geo.contours import Catalog, outline_and_mask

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


def moscow_date(iso: str | None) -> str:
    if not iso:
        return ""
    moment = datetime.fromisoformat(iso)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(MOSCOW).strftime("%d.%m.%Y")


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
        sample_only=bool(values.get("sample_only", False)),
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
) -> tuple[Selection, list, str, str, str]:
    if not district_code:
        return Selection(), [], "russia", "Россия", ""
    district_name = book.districts.get(district_code, district_code)
    subjects = book.subjects_of(district_code)
    if not subject_code:
        geoms = [item.geom for item in subjects if item.geom is not None]
        codes = {item.code for item in subjects}
        title = f"Россия / {district_name}"
        return Selection(subject_codes=codes), geoms, f"district:{district_code}", title, ""
    subject = book.by_code(subject_code)
    subject_name = subject.name if subject else subject_code
    title = f"Россия / {district_name} / {subject_name}"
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
        if geom is None or geom.is_empty:
            continue
        # Упрощение только для заливки. Покрытие точки считается по исходной геометрии.
        prepared.append(geom.simplify(0.02, preserve_topology=True))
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
    grouped = {key: [] for key in ("suz", "vuz", "company")}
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
    layers_changed = filters.types_on != {"suz", "vuz", "company"}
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
