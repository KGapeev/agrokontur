"""Графики показателей по годам. Сумму считает series, то есть существующий aggregate."""

from __future__ import annotations

import html
from decimal import Decimal

import plotly.graph_objects as go
import streamlit as st

from agrokontur.domain.forecast import YearForecast
from agrokontur.domain.indicators import BY_CODE, SNAPSHOT_YEAR, hidden_by_flags, series
from agrokontur.domain.models import MoneyCell, Org
from agrokontur.domain.money import format_millions

EMPTY_SLICE = "В срезе нет организаций"
NO_DATA = "нет данных"
GAP = "нет значения"

_INDIGO = "#5858F8"
_LIME = "#9CD83C"
_LIME_NEG = "#FCBC48"
_CYAN = "#5FC9E5"
_CYAN_LINE = "#4D5759"
_INK = "#4D5759"
_GRID = "rgba(77,87,89,.12)"
_BAR = {
    "revenue": _INDIGO,
    "profit": _LIME,
    "sales_profit": _LIME,
    "gross": _LIME,
    "headcount": _CYAN,
}
_SIGNED = frozenset({"profit", "sales_profit", "gross"})


def _money_key(org: Org) -> str:
    digits = "".join(ch for ch in (org.inn or "") if ch.isdigit())
    if len(digits) in (10, 12):
        return digits
    if org.accepted_without_inn:
        return org.row_id
    return ""


def chart_years(orgs: list[Org], financials: list[MoneyCell]) -> list[int]:
    keys = {key for org in orgs if org.type == "company" and (key := _money_key(org))}
    found = {cell.year for cell in financials if cell.inn in keys and cell.year and cell.year != SNAPSHOT_YEAR}
    if not found:
        return []
    return list(range(min(found), max(found) + 1))


def chart_codes(
    orgs: list[Org],
    financials: list[MoneyCell],
    *,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = True,
) -> list[str]:
    keys = {key for org in orgs if org.type == "company" and (key := _money_key(org))}
    present = {cell.indicator for cell in financials if cell.inn in keys}
    hidden = hidden_by_flags(
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
    )
    ordered = [item.code for item in BY_CODE.values() if item.code in present and item.code not in hidden]
    ordered.sort(key=lambda code: BY_CODE[code].ord)
    unknown = [] if not show_revenue else sorted(code for code in present if code not in BY_CODE and code not in hidden)
    return ordered + unknown


def chart_cache_key(
    version_id: int,
    orgs: list[Org],
    financials: list[MoneyCell],
    *,
    show_revenue: bool,
    show_profit: bool,
    show_headcount: bool,
    codes: tuple[str, ...],
    years: tuple[int, ...],
) -> tuple:
    """Ключ кэша: версия, состав среза и флаги. Суммы ячеек в ключ не входят."""

    return (
        int(version_id),
        tuple(org.row_id for org in orgs),
        int(bool(show_revenue)),
        int(bool(show_profit)),
        int(bool(show_headcount)),
        codes,
        years,
        len(financials),
    )


_PAYLOADS: dict[tuple, tuple] = {}


@st.cache_data(show_spinner=False)
def _cached_points(key: tuple) -> dict[str, tuple]:
    orgs, cells, codes, years = _PAYLOADS[key]
    confirmed = {org.inn for org in orgs if org.revenue_sign_confirmed and org.inn}
    packed: dict[str, tuple] = {}
    for code in codes:
        points = series(orgs, cells, code, years or None, confirmed or None)
        packed[code] = tuple(
            (
                point.year,
                None if point.total is None else str(point.total),
                None if point.median is None else str(point.median),
                point.n,
            )
            for point in points
        )
    return packed


def _display(code: str) -> str:
    spec = BY_CODE.get(code)
    return spec.display if spec else "million"


def _additive(code: str) -> bool:
    spec = BY_CODE.get(code)
    return True if spec is None else spec.additive


def _unit(code: str) -> str:
    display = _display(code)
    if display == "count":
        return "чел."
    if display == "rub":
        return "руб."
    return "млн руб."


def _title(code: str) -> str:
    spec = BY_CODE.get(code)
    if spec is None:
        return code
    return spec.title_ru.split(",")[0]


def bar_height(amount: Decimal | None, display: str) -> float | None:
    """Высота столбца. Пустое значение остаётся пустым, настоящий ноль остаётся нулём."""

    if amount is None:
        return None
    if display == "million":
        return float(amount / Decimal(1_000_000))
    return float(amount)


def _label(amount: Decimal | None, display: str, n: int, *, median: bool) -> str:
    if amount is None:
        return GAP
    if display == "count":
        text = str(int(amount)) if amount == amount.to_integral_value() else format(amount, "f")
    elif display == "rub":
        sign = "−" if amount < 0 else ""
        text = sign + f"{int(abs(amount)):,}".replace(",", " ")
    else:
        text = format_millions(amount)
    kind = "медиана" if median else "сумма"
    return f"{text} · {kind} · вошло {n}"


def _figure(code: str, points: tuple) -> go.Figure:
    display = _display(code)
    additive = _additive(code)
    yearly = BY_CODE[code].yearly if code in BY_CODE else True
    xs = []
    ys = []
    labels = []
    for year, total_text, median_text, n in points:
        total = None if total_text is None else Decimal(total_text)
        median = None if median_text is None else Decimal(median_text)
        amount = total if additive else median
        xs.append(str(year) if yearly and year is not None else "на дату файла")
        ys.append(bar_height(amount, display))
        labels.append(_label(amount, display, n, median=not additive))
    base = _BAR.get(code, _INDIGO if display != "count" else _CYAN)
    if code in _SIGNED:
        marker = [_LIME_NEG if value is not None and value < 0 else base for value in ys]
    else:
        marker = base
    figure = go.Figure(
        go.Bar(
            x=xs,
            y=ys,
            marker_color=marker,
            customdata=labels,
            hovertemplate="%{x}<br>%{customdata}<extra></extra>",
            cliponaxis=False,
        )
    )
    if code == "headcount":
        figure.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines+markers",
                line={"color": _CYAN_LINE, "width": 2},
                marker={"size": 8, "color": _CYAN_LINE},
                hoverinfo="skip",
            )
        )
    figure.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Manrope, sans-serif", "color": _INK, "size": 13},
        margin={"l": 48, "r": 16, "t": 8, "b": 32},
        height=240,
        showlegend=False,
        bargap=0.35,
        separators=", ",
        hoverlabel={"bgcolor": _INK, "font": {"color": "#FFFFFF", "family": "Manrope, sans-serif", "size": 13}},
        xaxis={"type": "category", "showgrid": False, "title": ""},
        yaxis={
            "title": _unit(code),
            "gridcolor": _GRID,
            "zeroline": True,
            "zerolinecolor": _INK,
            "tickformat": ",.0f" if display == "count" else ",.1f",
        },
    )
    return figure


def yearly_chart_figures(
    orgs: list[Org],
    financials: list[MoneyCell],
    *,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = True,
    version_id: int = 0,
) -> str | list[tuple[str, str, go.Figure]]:
    """Фигуры по показателям среза. Пустой реестр — текст, а не исключение."""

    if not orgs:
        return EMPTY_SLICE
    codes = chart_codes(
        orgs,
        financials,
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
    )
    years = chart_years(orgs, financials)
    if not codes:
        return NO_DATA
    key = chart_cache_key(
        version_id,
        orgs,
        financials,
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
        codes=tuple(codes),
        years=tuple(years),
    )
    _PAYLOADS[key] = (orgs, financials, tuple(codes), tuple(years))
    try:
        packed = _cached_points(key)
    finally:
        _PAYLOADS.pop(key, None)
    figures = []
    for code in codes:
        unit = _unit(code)
        if not _additive(code):
            unit = f"{unit}, медиана"
        figures.append((_title(code), unit, _figure(code, packed[code])))
    return figures


def forecast_figure(path: YearForecast, *, money: bool) -> go.Figure:
    """Факт сплошной линией, прогноз пунктиром. Полоса — разброс вошедших методов."""

    def scale(value: float | None) -> float | None:
        if value is None:
            return None
        return value / 1_000_000 if money else value

    observed_x = [str(year) for year, value in zip(path.years, path.actual, strict=True) if value is not None]
    observed_y = [scale(value) for value in path.actual if value is not None]
    future = [
        (year, point, low, high)
        for year, point, low, high in zip(path.years, path.point, path.low, path.high, strict=True)
        if point is not None
    ]
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=observed_x,
            y=observed_y,
            mode="lines+markers",
            name="факт",
            line={"color": _CYAN_LINE, "width": 2},
            marker={"size": 7, "color": _CYAN_LINE},
        )
    )
    if future and observed_y:
        anchor_year = observed_x[-1]
        anchor = observed_y[-1]
        forecast_x = [anchor_year] + [str(year) for year, _point, _low, _high in future]
        forecast_y = [anchor] + [scale(point) for _year, point, _low, _high in future]
        lows = [anchor] + [scale(low) for _year, _point, low, _high in future]
        highs = [anchor] + [scale(high) for _year, _point, _low, high in future]
        if any(high is not None and low is not None and high > low for low, high in zip(lows, highs, strict=True)):
            figure.add_trace(
                go.Scatter(
                    x=forecast_x + forecast_x[::-1],
                    y=highs + lows[::-1],
                    fill="toself",
                    fillcolor="rgba(88, 88, 248, 0.35)",
                    line={"width": 0},
                    hoverinfo="skip",
                    name="разброс методов",
                )
            )
        figure.add_trace(
            go.Scatter(
                x=forecast_x,
                y=forecast_y,
                mode="lines+markers",
                name="прогноз",
                line={"color": _INDIGO, "width": 2, "dash": "dash"},
                marker={"size": 7, "color": _INDIGO},
            )
        )
    figure.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Manrope, sans-serif", "color": _INK, "size": 13},
        margin={"l": 48, "r": 16, "t": 8, "b": 32},
        height=280,
        legend={"orientation": "h", "y": -0.2},
        hoverlabel={"bgcolor": _INK, "font": {"color": "#FFFFFF", "family": "Manrope, sans-serif", "size": 13}},
        xaxis={"type": "category", "showgrid": False, "title": ""},
        yaxis={"gridcolor": _GRID, "zeroline": True, "zerolinecolor": _INK},
    )
    return figure


def render_yearly_charts(
    orgs: list[Org],
    financials: list[MoneyCell],
    *,
    show_revenue: bool = True,
    show_profit: bool = True,
    show_headcount: bool = True,
    version_id: int = 0,
) -> None:
    st.markdown("**Показатели по годам**")
    built = yearly_chart_figures(
        orgs,
        financials,
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
        version_id=version_id,
    )
    if isinstance(built, str):
        st.markdown(
            f'<div class="ak-empty"><h3>{html.escape(built)}</h3>'
            "<p>Пропуск столбца — нет значения, не ноль.</p></div>",
            unsafe_allow_html=True,
        )
        return
    st.caption("Пропуск столбца — нет значения, не ноль. Настоящий ноль остаётся нулём.")
    for start in range(0, len(built), 3):
        row = built[start : start + 3]
        columns = st.columns(3)
        for column, (title, unit, figure) in zip(columns, row):
            with column:
                st.markdown(f"**{title}**")
                st.caption(unit)
                st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})
