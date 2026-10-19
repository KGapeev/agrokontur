"""ПР-08 и ПР-24. Пустая ячейка не ноль. Конфликт не прячется в B. Площадки одного ИНН не суммируются."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from agrokontur.domain.models import MoneyCell, Org

PART_COUNTED = "учтена"
PART_REPEAT = "повтор того же ИНН"
PART_EMPTY = "нет значения"
PART_CONFLICT = "конфликт"
PART_SIGN = "выручка требует подтверждения"
PART_NO_INN = "принята без ИНН"


def _decimal(amount: float | Decimal) -> Decimal:
    if isinstance(amount, Decimal):
        return amount
    if float(amount).is_integer():
        return Decimal(int(amount))
    return Decimal(str(amount))


def format_millions(amount: float | Decimal | None) -> str:
    """Показ в миллионах, один знак, половина от нуля. Ненулевой ноль на экране — знак неравенства."""

    if amount is None:
        return "не определено"
    dec = _decimal(amount)
    if dec == 0:
        return "0,0"
    millions = dec / Decimal(1_000_000)
    rounded = millions.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if rounded == 0:
        if dec < 0:
            return "> −0,1"
        return "< 0,1"
    sign = "−" if rounded < 0 else ""
    return sign + f"{abs(rounded):.1f}".replace(".", ",")


def format_ratio(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "не определено"
    rounded = (Decimal(numerator) / Decimal(denominator)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{rounded:.2f}".replace(".", ",")


def format_percent(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return "не определено"
    rounded = (Decimal(numerator) / Decimal(denominator) * Decimal(100)).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    return f"{rounded:.1f}".replace(".", ",") + " %"


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    count = len(ordered)
    if count % 2 == 1:
        return ordered[count // 2]
    left = ordered[count // 2 - 1]
    right = ordered[count // 2]
    return (left + right) / Decimal(2)


def _key(org: Org) -> str | None:
    digits = "".join(ch for ch in (org.inn or "") if ch.isdigit())
    if len(digits) in (10, 12):
        return digits
    if org.accepted_without_inn:
        # Принятые без ИНН не склеиваются друг с другом.
        return f"row:{org.row_id}"
    return None


@dataclass
class Result:
    total: Decimal | None
    median: Decimal | None
    n: int
    b: int
    k: int
    u: int
    q: int
    years: dict[int, int]
    total_text: str
    median_text: str
    caption: str
    participation: dict[str, str] = field(default_factory=dict)
    buckets: dict[str, str] = field(default_factory=dict)
    values: dict[str, Decimal] = field(default_factory=dict)
    chosen_year: dict[str, int] = field(default_factory=dict)
    row_key: dict[str, str] = field(default_factory=dict)


def _cells_by_key(financials: list[MoneyCell], indicator: str) -> dict[str, list[MoneyCell]]:
    grouped: dict[str, list[MoneyCell]] = defaultdict(list)
    for cell in financials:
        if cell.indicator != indicator:
            continue
        digits = "".join(ch for ch in cell.inn if ch.isdigit())
        if len(digits) not in (10, 12):
            continue
        grouped[digits].append(cell)
    return grouped


def _resolve_key(
    key: str,
    cells: list[MoneyCell],
    year: int | None,
    indicator: str,
    confirmed: set[str],
) -> tuple[str, Decimal | None, int | None]:
    by_year: dict[int, set[Decimal]] = defaultdict(set)
    for cell in cells:
        by_year[cell.year].add(_decimal(cell.amount))
    if any(len(amounts) > 1 for amounts in by_year.values()):
        # Конфликт хотя бы одного года выводит показатель целиком. Другой год не подставляется.
        return "K", None, None
    singles = {item_year: next(iter(amounts)) for item_year, amounts in by_year.items()}
    if year is not None:
        if year not in singles:
            return "B", None, None
        chosen_year = year
        chosen = singles[year]
    else:
        if not singles:
            return "B", None, None
        chosen_year = max(singles)
        chosen = singles[chosen_year]
    if indicator == "revenue" and chosen < 0 and key not in confirmed:
        return "Q", chosen, chosen_year
    return "N", chosen, chosen_year


def _accept_without_inn(
    key: str,
    cells: list[MoneyCell],
    year: int | None,
    indicator: str,
    confirmed: set[str],
    buckets: dict[str, str],
    values: dict[str, Decimal],
    chosen_year: dict[str, int],
) -> None:
    """Организация без ИНН не входит в сумму N и не склеивается с другими."""

    if not cells:
        buckets[key] = "U"
        return
    by_year: dict[int, set[Decimal]] = defaultdict(set)
    for cell in cells:
        by_year[cell.year].add(_decimal(cell.amount))
    if any(len(amounts) > 1 for amounts in by_year.values()):
        buckets[key] = "K"
        return
    singles = {item_year: next(iter(amounts)) for item_year, amounts in by_year.items()}
    if year is not None:
        if year not in singles:
            buckets[key] = "B"
            return
        item_year = year
        chosen = singles[year]
    else:
        item_year = max(singles)
        chosen = singles[item_year]
    if indicator == "revenue" and chosen < 0 and key not in confirmed:
        buckets[key] = "Q"
    else:
        buckets[key] = "U"
    # Сумма N это значение не читает: в entered попадают только ключи N.
    values[key] = chosen
    chosen_year[key] = item_year


def aggregate(
    orgs: list[Org],
    financials: list[MoneyCell],
    indicator: str,
    year: int | None = None,
    confirmed_negative: set[str] | None = None,
) -> Result:
    confirmed = confirmed_negative or set()
    companies = [org for org in orgs if org.type == "company"]
    cells = _cells_by_key(financials, indicator)
    loose: dict[str, list[MoneyCell]] = defaultdict(list)
    for cell in financials:
        if cell.indicator != indicator:
            continue
        digits = "".join(ch for ch in cell.inn if ch.isdigit())
        if digits == cell.inn and len(digits) in (10, 12):
            continue
        loose[cell.inn].append(cell)
    buckets: dict[str, str] = {}
    values: dict[str, Decimal] = {}
    chosen_year: dict[str, int] = {}
    row_key: dict[str, str] = {}
    groups: dict[str, list[Org]] = defaultdict(list)

    for org in companies:
        key = _key(org)
        if key is None:
            continue
        row_key[org.row_id] = key
        groups[key].append(org)

    for key, sites in groups.items():
        if key.startswith("row:"):
            _accept_without_inn(key, loose.get(key[4:], []), year, indicator, confirmed, buckets, values, chosen_year)
            continue
        bucket, amount, item_year = _resolve_key(key, cells.get(key, []), year, indicator, confirmed)
        buckets[key] = bucket
        if amount is not None and bucket == "N":
            values[key] = amount
        if item_year is not None and bucket == "N":
            chosen_year[key] = item_year
        if bucket == "Q" and amount is not None:
            values[key] = amount
            if item_year is not None:
                chosen_year[key] = item_year

    participation: dict[str, str] = {}
    for key, sites in groups.items():
        ordered = sorted(sites, key=lambda item: (item.name, item.address, item.row_id))
        bucket = buckets[key]
        if bucket == "N":
            participation[ordered[0].row_id] = PART_COUNTED
            for extra in ordered[1:]:
                participation[extra.row_id] = PART_REPEAT
        elif bucket == "B":
            for site in ordered:
                participation[site.row_id] = PART_EMPTY
        elif bucket == "K":
            for site in ordered:
                participation[site.row_id] = PART_CONFLICT
        elif bucket == "Q":
            for site in ordered:
                participation[site.row_id] = PART_SIGN
        elif bucket == "U":
            for site in ordered:
                participation[site.row_id] = PART_NO_INN
        else:
            for site in ordered:
                participation[site.row_id] = PART_EMPTY

    # N — организации с ИНН. U — принятые без ИНН: каждая со своей суммой, между собой не склеиваются.
    entered = [values[key] for key, bucket in buckets.items() if bucket in {"N", "U"} and key in values]
    year_breakdown: dict[int, int] = defaultdict(int)
    for key, bucket in buckets.items():
        if bucket in {"N", "U"} and key in chosen_year:
            year_breakdown[chosen_year[key]] += 1
    total = sum(entered, Decimal(0)) if entered else None
    median = _median(entered)
    n = sum(1 for bucket in buckets.values() if bucket == "N")
    b = sum(1 for bucket in buckets.values() if bucket == "B")
    k = sum(1 for bucket in buckets.values() if bucket == "K")
    u = sum(1 for bucket in buckets.values() if bucket == "U")
    q = sum(1 for bucket in buckets.values() if bucket == "Q")
    in_sum = n + sum(1 for key, bucket in buckets.items() if bucket == "U" and key in values)
    empty_own = sum(1 for key, bucket in buckets.items() if bucket == "U" and key not in values)
    caption = f"по организациям: вошло {in_sum}, без значения {b + empty_own}, конфликт {k}"
    if q:
        caption += f", выручка требует подтверждения {q}"
    if u:
        caption += f", без ИНН {u}"
    return Result(
        total=total,
        median=median,
        n=n,
        b=b,
        k=k,
        u=u,
        q=q,
        years=dict(sorted(year_breakdown.items())),
        total_text=format_millions(total) if total is not None else "не определено",
        median_text=format_millions(median) if median is not None else "не определено",
        caption=caption,
        participation=participation,
        buckets=buckets,
        values=values,
        chosen_year=chosen_year,
        row_key=row_key,
    )


def _bounds_active(low: float | None, high: float | None) -> bool:
    return low is not None or high is not None


def row_passes_indicator(
    org: Org,
    result: Result,
    low: float | None,
    high: float | None,
    only_negative: bool = False,
    filled: bool = False,
) -> bool:
    """Пустое, конфликт и неподтверждённая отрицательная выручка диапазон не проходят.

    Организация без ИНН в сумму N не входит, но её собственная сумма на карте фильтруется.
    Площадки одного ключа проходят вместе.
    """

    if org.type != "company":
        return True
    active = _bounds_active(low, high) or only_negative or filled
    if not active:
        return True
    key = result.row_key.get(org.row_id)
    if key is None:
        return False
    bucket = result.buckets.get(key)
    if bucket not in {"N", "U"}:
        return False
    value = result.values.get(key)
    if value is None:
        return False
    if only_negative and value >= 0:
        return False
    if low is not None and value < _decimal(low):
        return False
    if high is not None and value > _decimal(high):
        return False
    return True
