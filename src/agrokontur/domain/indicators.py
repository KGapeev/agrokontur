"""Справочник показателей и ряд по годам. Сумму считает существующий aggregate, не этот модуль."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from agrokontur.domain.models import MoneyCell, Org
from agrokontur.domain.money import aggregate

# column_title — текст показателя в шапке «ГГГГ, …», без года и без единицы.
# display: million — на экране млн руб., rub — рубли как в файле, count — человек.


@dataclass(frozen=True)
class IndicatorSpec:
    code: str
    title_ru: str
    column_title: str
    unit: str
    additive: bool
    yearly: bool
    display: str
    ord: int


INDICATORS: tuple[IndicatorSpec, ...] = (
    IndicatorSpec("headcount", "Среднесписочная численность, чел.", "Среднесписочная численность работников", "count", True, True, "count", 10),
    IndicatorSpec("income", "Доходы, млн руб.", "Доходы", "rub", True, True, "million", 20),
    IndicatorSpec("expense", "Расходы, млн руб.", "Расходы", "rub", True, True, "million", 30),
    IndicatorSpec("tax", "Налоги, млн руб.", "Налоги", "rub", True, True, "million", 40),
    IndicatorSpec("revenue", "Выручка, млн руб.", "Выручка", "rub", True, True, "million", 50),
    IndicatorSpec("cost", "Себестоимость продаж, млн руб.", "Себестоимость продаж", "rub", True, True, "million", 60),
    IndicatorSpec("gross", "Валовая прибыль (убыток), млн руб.", "Валовая прибыль (убыток)", "rub", True, True, "million", 70),
    IndicatorSpec("commercial", "Коммерческие расходы, млн руб.", "Коммерческие расходы", "rub", True, True, "million", 80),
    IndicatorSpec("admin", "Управленческие расходы, млн руб.", "Управленческие расходы", "rub", True, True, "million", 90),
    IndicatorSpec("sales_profit", "Прибыль (убыток) от продажи, млн руб.", "Прибыль (убыток) от продажи", "rub", True, True, "million", 100),
    IndicatorSpec("profit", "Чистая прибыль (убыток), млн руб.", "Чистая прибыль (убыток)", "rub", True, True, "million", 110),
    IndicatorSpec("ebit", "EBIT, млн руб.", "EBIT", "rub", True, True, "million", 120),
    IndicatorSpec("labor", "Оплата труда, млн руб.", "Оплата труда", "rub", True, True, "million", 130),
    IndicatorSpec("capital", "Уставный капитал, руб.", "Уставный капитал", "rub", True, False, "rub", 140),
)

BY_CODE = {item.code: item for item in INDICATORS}
BY_COLUMN = {item.column_title: item for item in INDICATORS}


def hidden_by_flags(*, show_revenue: bool, show_profit: bool, show_headcount: bool) -> set[str]:
    """Выручка закрывает себя и денежные показатели без своего флага.

    Прибыль и численность закрываются только своими флагами версии.
    """

    hidden: set[str] = set()
    if not show_revenue:
        hidden.update(item.code for item in INDICATORS if item.code not in {"profit", "headcount"})
    if not show_profit:
        hidden.add("profit")
    if not show_headcount:
        hidden.add("headcount")
    return hidden
# Год 0 у уставного капитала означает «не ряд», а значение на дату файла.
SNAPSHOT_YEAR = 0


@dataclass(frozen=True)
class YearPoint:
    year: int | None
    total: Decimal | None
    median: Decimal | None
    n: int
    b: int
    k: int
    u: int
    q: int
    caption: str


def series(
    orgs: list[Org],
    financials: list[MoneyCell],
    code: str,
    years: list[int] | tuple[int, ...] | None = None,
    confirmed: set[str] | None = None,
) -> list[YearPoint]:
    """Точка на каждый год. Пустой год остаётся пустым: соседний год не подставляется и не становится нулём."""

    spec = BY_CODE.get(code)
    chosen = None if spec is None or not spec.yearly else tuple(years or ())
    if spec is not None and not spec.yearly:
        chosen = (None,)
    elif not chosen:
        chosen = tuple(sorted({cell.year for cell in financials if cell.indicator == code and cell.year != SNAPSHOT_YEAR}))
    points: list[YearPoint] = []
    for year in chosen:
        result = aggregate(orgs, financials, code, year, confirmed)
        points.append(
            YearPoint(
                year=year,
                total=result.total,
                median=result.median,
                n=result.n,
                b=result.b,
                k=result.k,
                u=result.u,
                q=result.q,
                caption=result.caption,
            )
        )
    return points
