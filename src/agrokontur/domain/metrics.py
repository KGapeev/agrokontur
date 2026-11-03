"""Полоса показателей раздела 3.10. Сумма берётся из агрегата, не из сложения площадок."""

from __future__ import annotations

from dataclasses import dataclass

from agrokontur.domain.models import MoneyCell, Org
from agrokontur.domain.money import Result, aggregate, format_percent, format_ratio
from agrokontur.domain.signals import Signal, signals


@dataclass
class Header:
    suz_registry: int
    suz_map: int
    vuz_registry: int
    vuz_map: int
    company_registry: int
    company_map: int
    revenue: Result
    profit: Result
    headcount: Result
    show_revenue: bool
    show_profit: bool
    show_headcount: bool
    ratio_text: str
    share_text: str
    revenue_message: str
    profit_message: str
    signal_list: list[Signal]
    signal_note: str


def _count(rows: list[Org], type_: str) -> int:
    return sum(1 for row in rows if row.type == type_)


def _money_message(company_rows: list[Org], result: Result, shown: bool) -> str:
    if not shown:
        return ""
    if not company_rows:
        return "нет компаний в расчёте"
    if result.total is None:
        return result.caption
    return ""


def build_header(
    registry: list[Org],
    on_map: list[Org],
    signal_rows: list[Org],
    financials: list[MoneyCell],
    year: int | None,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = True,
    attribute_filters_on: bool = False,
) -> Header:
    confirmed = {org.inn or "" for org in registry if org.revenue_sign_confirmed and org.inn}
    companies = [org for org in registry if org.type == "company"]
    revenue = aggregate(registry, financials, "revenue", year, confirmed) if show_revenue else aggregate([], [], "revenue")
    profit = aggregate(registry, financials, "profit", year, confirmed) if show_profit else aggregate([], [], "profit")
    headcount = (
        aggregate(registry, financials, "headcount", year, confirmed) if show_headcount else aggregate([], [], "headcount")
    )
    education = _count(registry, "suz") + _count(registry, "vuz")
    note = ""
    if attribute_filters_on:
        note = "по меткам территориальной части, без слоёв и атрибутивных фильтров"
    return Header(
        suz_registry=_count(registry, "suz"),
        suz_map=_count(on_map, "suz"),
        vuz_registry=_count(registry, "vuz"),
        vuz_map=_count(on_map, "vuz"),
        company_registry=_count(registry, "company"),
        company_map=_count(on_map, "company"),
        revenue=revenue,
        profit=profit,
        headcount=headcount,
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
        ratio_text=format_ratio(_count(registry, "company"), education),
        share_text=format_percent(
            sum(1 for org in on_map if org.type != "school"),
            sum(1 for org in registry if org.type != "school"),
        ),
        revenue_message=_money_message(companies, revenue, show_revenue),
        profit_message=_money_message(companies, profit, show_profit),
        signal_list=signals(signal_rows),
        signal_note=note,
    )


def top_companies(registry: list[Org], financials: list[MoneyCell], year: int | None, limit: int = 10) -> list[tuple[Org, str]]:
    """Десять компаний справки. Конфликт в десятку по выручке не входит."""

    confirmed = {org.inn or "" for org in registry if org.revenue_sign_confirmed and org.inn}
    result = aggregate(registry, financials, "revenue", year, confirmed)
    ranked: list[tuple[Org, str]] = []
    seen: set[str] = set()
    companies = [org for org in registry if org.type == "company"]
    valued: list[tuple[object, str, Org]] = []
    rest: list[Org] = []
    for org in companies:
        key = result.row_key.get(org.row_id)
        if key is None or result.buckets.get(key) != "N":
            rest.append(org)
            continue
        if key in seen or result.participation.get(org.row_id) == "повтор того же ИНН":
            continue
        seen.add(key)
        valued.append((result.values[key], org.name, org))
    valued.sort(key=lambda item: (-item[0], item[1]))
    for _amount, _name, org in valued[:limit]:
        ranked.append((org, "по выручке"))
    if len(ranked) < limit:
        rest.sort(key=lambda item: item.name)
        for org in rest:
            if len(ranked) >= limit:
                break
            ranked.append((org, "по алфавиту, выручки для порядка нет"))
    return ranked
