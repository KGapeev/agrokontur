"""Страница «Анализ»: текст среза и числа территории. Прогноз сюда не входит."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from pyproj import Geod
from shapely.geometry.base import BaseGeometry

from agrokontur.domain.money import format_millions

from agrokontur.domain.models import Filters
from agrokontur.geo.contours import Catalog, safe_union
from agrokontur.geo.municipal import match_population

_GEOD = Geod(ellps="WGS84")
_LAYER = (("suz", "СУЗы"), ("vuz", "вузы"), ("company", "компании"))


@dataclass(frozen=True)
class TerritoryFacts:
    """Площадь и население выбранной территории. Нет сведения — None, не ноль."""

    area_km2: float | None
    residents: int | None
    areas_total: int
    areas_known: int
    residents_note: str

    @property
    def density(self) -> float | None:
        if self.residents is None or self.area_km2 is None or self.area_km2 <= 0:
            return None
        return self.residents / self.area_km2


def describe_filters(filters: Filters) -> list[str]:
    """Какие ограничения сейчас режут срез. Пустые границы в список не попадают."""

    lines: list[str] = []
    layers = list(_LAYER)
    if "school" in filters.types_on:
        layers.append(("school", "школы"))
    shown = [title for key, title in layers if key in filters.types_on]
    hidden = [title for key, title in _LAYER if key not in filters.types_on]
    lines.append("Слои: " + ", ".join(shown) if shown else "Слои: все скрыты")
    if hidden and shown:
        lines.append("Скрыто: " + ", ".join(hidden))
    if filters.hide_others:
        lines.append("Скрыт чужой тип, если заполнен только свой фильтр")
    if filters.search.strip():
        lines.append("Поиск: " + filters.search.strip())
    _names(lines, "Вид", filters.kinds)
    _names(lines, "Учредитель", filters.founders)
    _names(lines, "Форма собственности", filters.ownerships)
    _names(lines, "Статус организации", filters.org_statuses)
    if filters.branch == "head":
        lines.append("Образование: только головные")
    elif filters.branch == "branch":
        lines.append("Образование: только филиалы")
    lines.append("Год показателя: " + ("последний" if filters.year is None else str(filters.year)))
    _span(lines, "Выручка", filters.revenue_min, filters.revenue_max, millions=True)
    _span(lines, "Прибыль", filters.profit_min, filters.profit_max, millions=True)
    if filters.profit_only_negative:
        lines.append("Прибыль: только отрицательная")
    if filters.profit_filled:
        lines.append("Прибыль: только заполненная")
    _span(lines, "Численность", filters.headcount_min, filters.headcount_max, millions=False)
    return lines


def filters_are_plain(filters: Filters) -> bool:
    """Срез без поиска, границ и скрытых слоёв. Год остаётся «последний»."""

    return (
        {"suz", "vuz", "company"} <= filters.types_on <= {"suz", "vuz", "company", "school"}
        and not filters.hide_others
        and not filters.search.strip()
        and filters.year is None
        and filters.revenue_min is None
        and filters.revenue_max is None
        and filters.profit_min is None
        and filters.profit_max is None
        and not filters.profit_only_negative
        and not filters.profit_filled
        and filters.headcount_min is None
        and filters.headcount_max is None
        and not filters.kinds
        and not filters.founders
        and not filters.ownerships
        and not filters.org_statuses
        and not filters.branch
    )


def territory_facts(
    book: Catalog,
    selection,
    geoms: list,
    rows: list[tuple[str, str, str, int]],
) -> TerritoryFacts:
    """Площадь контура и сумма населения МО. Населённый пункт в бюллетене МО не ищется."""

    area = area_km2(_scope_geoms(book, selection, geoms))
    areas = _population_areas(book, selection)
    if selection.settlement_code or selection.settlement_name:
        return TerritoryFacts(
            area,
            None,
            0,
            0,
            "численность Росстата есть у муниципальных образований, не у населённого пункта",
        )
    if not areas or not rows:
        return TerritoryFacts(area, None, len(areas), 0, "нет данных о населении")
    matched = match_population(areas, rows, book)
    known = len(matched)
    if known == 0:
        return TerritoryFacts(area, None, len(areas), 0, "нет данных о населении")
    note = "" if known == len(areas) else f"известно для {known} из {len(areas)} МО, остальные в сумму не входят"
    return TerritoryFacts(area, sum(matched.values()), len(areas), known, note)


def area_km2(geoms: list[BaseGeometry | None]) -> float | None:
    union = safe_union(geoms)
    if union is None or union.is_empty:
        return None
    square_m, _perimeter = _GEOD.geometry_area_perimeter(union)
    return abs(square_m) / 1_000_000


def format_km2(value: float | None) -> str:
    if value is None:
        return "нет данных"
    return _grouped(int(round(value))) + " км²"


def format_people(value: int | None) -> str:
    if value is None:
        return "нет данных"
    return _grouped(value) + " чел."


def format_density(value: float | None) -> str:
    if value is None:
        return "нет данных"
    if value >= 100:
        return _grouped(int(round(value))) + " чел./км²"
    text = f"{value:.1f}".replace(".", ",")
    return text + " чел./км²"


def selected_indicators(
    *,
    suz: int,
    vuz: int,
    companies: int,
    area_km2: float | None,
    residents: int | None,
    revenue: Decimal | float | None,
    profit: Decimal | float | None,
    headcount: Decimal | float | None,
    revenue_hidden: bool = False,
    profit_hidden: bool = False,
    headcount_hidden: bool = False,
) -> list[tuple[str, str, str]]:
    """Показатели, выбранные для страницы. Пустое население и пустая сумма не становятся нулём."""

    per_resident = "на 100 тыс. жителей выбранной территории"
    per_area = "на 1 000 км² контура"
    return [
        ("СУЗ на 100 тыс. жителей", _rate(_per(suz, residents, 100_000), "СУЗ"), per_resident),
        ("Вузы на 100 тыс. жителей", _rate(_per(vuz, residents, 100_000), "вуза"), per_resident),
        ("Компании на 100 тыс. жителей", _rate(_per(companies, residents, 100_000), "компаний"), per_resident),
        (
            "На 1 000 км²",
            _triple(
                _per(suz, area_km2, 1_000),
                _per(vuz, area_km2, 1_000),
                _per(companies, area_km2, 1_000),
            ),
            "СУЗ · вузы · компании, " + per_area,
        ),
        ("Выручка на жителя", _rubles_each(revenue, residents, revenue_hidden), "выручка среза на одного жителя"),
        ("Выручка на компанию", _millions_each(revenue, companies, revenue_hidden), "на одну компанию среза"),
        ("Прибыль на компанию", _millions_each(profit, companies, profit_hidden), "на одну компанию среза"),
        (
            "Сотрудники на 1 000 жителей",
            "скрыто в версии" if headcount_hidden else _rate(_per(_number(headcount), residents, 1_000), "чел."),
            "численность компаний среза",
        ),
        ("СУЗ : вузы : компании", f"{suz} : {vuz} : {companies}", "организации среза"),
    ]


def _scope_geoms(book: Catalog, selection, geoms: list) -> list:
    if selection.is_russia:
        return [item.geom for item in book.subjects if item.geom is not None]
    return list(geoms)


def _population_areas(book: Catalog, selection) -> list:
    if selection.settlement_code or selection.settlement_name:
        return []
    if selection.municipal_code:
        area = book.by_code(selection.municipal_code)
        return [area] if area is not None else []
    if selection.subject_codes is None:
        return list(book.municipalities)
    found = []
    for code in selection.subject_codes:
        found.extend(book.municipalities_of(code))
    return found


def _names(lines: list[str], title: str, values: set[str]) -> None:
    if values:
        lines.append(title + ": " + ", ".join(sorted(values)))


def _span(lines: list[str], title: str, low: float | None, high: float | None, *, millions: bool) -> None:
    if low is None and high is None:
        return
    unit = "млн руб." if millions else "чел."
    parts = []
    if low is not None:
        parts.append("от " + _amount(low, millions))
    if high is not None:
        parts.append("до " + _amount(high, millions))
    lines.append(f"{title}: " + " ".join(parts) + " " + unit)


def _amount(value: float, millions: bool) -> str:
    number = value / 1_000_000 if millions else value
    if float(number).is_integer():
        return _grouped(int(number))
    return f"{number:.1f}".replace(".", ",")


def _grouped(value: int) -> str:
    return f"{value:,}".replace(",", "\u00a0")


def _per(count: float | None, base: float | None, scale: int) -> float | None:
    if count is None or base is None or base <= 0:
        return None
    return float(count) / float(base) * scale


def _number(value: Decimal | float | None) -> float | None:
    if value is None:
        return None
    return float(value)


def _rate(value: float | None, unit: str) -> str:
    if value is None:
        return "нет данных"
    if abs(value) >= 100:
        return _grouped(int(round(value))) + " " + unit
    return f"{value:.2f}".replace(".", ",") + " " + unit


def _triple(suz: float | None, vuz: float | None, companies: float | None) -> str:
    if suz is None or vuz is None or companies is None:
        return "нет данных"
    return " · ".join(_rate(item, "").strip() for item in (suz, vuz, companies))


def _rubles_each(amount: Decimal | float | None, residents: int | None, hidden: bool) -> str:
    if hidden:
        return "скрыто в версии"
    if amount is None or residents is None or residents <= 0:
        return "нет данных"
    rubles = (Decimal(str(amount)) / Decimal(residents)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    sign = "−" if rubles < 0 else ""
    return sign + _grouped(int(abs(rubles))) + " руб."


def _millions_each(amount: Decimal | float | None, companies: int, hidden: bool) -> str:
    if hidden:
        return "скрыто в версии"
    if amount is None or companies <= 0:
        return "нет данных"
    each = Decimal(str(amount)) / Decimal(companies)
    return format_millions(each) + " млн руб."
