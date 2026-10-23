"""Прежний файл СПАРК — источник строк. Новый файл — выборка по ОГРН.

Столбец «Руководство» в выборке пропускается и файл из-за него не отклоняется.
Координаты и ИНН из выборки не выдумываются: у компании без пары их нет.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd

from agrokontur.domain.indicators import BY_COLUMN, INDICATORS, SNAPSHOT_YEAR, IndicatorSpec
from agrokontur.domain.models import CompanyAttr, MetricDef, MoneyCell, Org
from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog
from agrokontur.ingest.registry_files import parse_coordinate_pair
from agrokontur.ingest.subjects import resolve_subject

MILLION = Decimal(1_000_000)
THOUSAND = Decimal(1000)
SAMPLE_ATTR = "Выборка"
POINT_ATTR = "Точка"
SOURCE_ATTR = "Источник данных"
_WIDE = re.compile(r"^(?P<year>\d{4}),\s*(?P<title>.+?)(?:,\s*(?P<unit>млн\. RUB|тыс\. RUB|RUB|%))?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[ T]00:00:00)?$")
_SCI = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+$")
_TAIL = re.compile(r"^(\d+)[.,]0+$")
_OGRN_LEN = (13, 15)
_EMPTY_WORDS = {"н/д", "н.д.", "н.д", "nd", "n/a", "na", "—", "-", "–", "нет данных"}
# «личн» не ловит «различные»: перед корнем нужна граница слова. «ё» уже стала «е».
_BLOCK_RE = re.compile(r"руковод|директор|паспорт|(?<![а-яе])личн")


@dataclass
class CompanyBundle:
    orgs: list[Org] = field(default_factory=list)
    cells: list[MoneyCell] = field(default_factory=list)
    metrics: list[MetricDef] = field(default_factory=list)
    attrs: list[CompanyAttr] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # Строки выборки: сопоставлены, только из выборки, либо учтены в notes.
    sample_matched: int = 0
    sample_only: int = 0
    sample_skipped: int = 0


def parse_wide_column(name: object) -> tuple[int, str, str] | None:
    """«2024, Выручка, млн. RUB» → год, название показателя, единица. Без года — не колонка ряда."""

    match = _WIDE.match(str(name or "").strip())
    if match is None:
        return None
    title = match.group("title").strip().rstrip(",")
    unit = (match.group("unit") or "").strip()
    return int(match.group("year")), title, unit


def parse_number(value: object) -> Decimal | None:
    text = (
        _text(value)
        .replace("\xa0", "")
        .replace(" ", "")
        .replace("\u2212", "-")
        .replace("\u2013", "-")
    )
    if not text or text.lower() in _EMPTY_WORDS:
        return None
    if "," in text and "." in text:
        if text.rfind(".") > text.rfind(","):
            text = text.replace(",", "")
        else:
            text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", ".")
    try:
        return Decimal(text)
    except Exception:
        return None


def store_amount(amount: Decimal, unit: str) -> float | None:
    """Млн и тыс. становятся рублями. Пустую единицу сюда не передают: численность хранится как есть."""

    if unit == "млн. RUB":
        return float((amount * MILLION).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if unit == "тыс. RUB":
        return float((amount * THOUSAND).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if unit in {"RUB", "%"}:
        return float(amount)
    return None


def blocked_column(name: object) -> bool:
    return _BLOCK_RE.search(fold(name)) is not None


def identifier_digits(value: object) -> str:
    """Цифры ИНН или ОГРН. Хвост «.0» от pandas не становится лишней цифрой.

    Ведущие нули в текстовой ячейке сохраняются. Длина здесь не проверяется.
    """

    if value is None or isinstance(value, bool):
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = format(Decimal(str(value)), "f")
    else:
        text = str(value).strip().replace("\xa0", "").replace(" ", "")
        if not text or text.lower() in {"nan", "none"}:
            return ""
        if _SCI.fullmatch(text):
            try:
                number = Decimal(text)
            except Exception:
                number = None
            if number is not None and number == number.to_integral_value():
                text = format(number, "f")
    match = _TAIL.fullmatch(text)
    if match:
        return match.group(1)
    return "".join(ch for ch in text if ch.isdigit())


def ogrn_key(value: object) -> str:
    """Ключ сопоставления. Пустая строка, если цифр не 13 и не 15: такой ОГРН не склеивается молча."""

    digits = identifier_digits(value)
    if len(digits) not in _OGRN_LEN:
        return ""
    return digits


def sample_path_near(companies: Path) -> Path | None:
    """Файл выборки рядом с основным. Имя не зашито: годится соседний xlsx со словом «выборк».

    AGRO_SAMPLE_FILE задаёт имя или путь явно и не подменяет основной файл.
    """

    parent = companies.parent
    override = os.environ.get("AGRO_SAMPLE_FILE", "").strip()
    if override:
        candidate = Path(override)
        if not candidate.is_absolute():
            candidate = parent / override
        if candidate.is_file() and candidate.resolve() != companies.resolve():
            return candidate
        return None
    matches = [
        path
        for path in sorted(parent.glob("*.xlsx"))
        if path.resolve() != companies.resolve() and "выборк" in path.name.casefold()
    ]
    if not matches:
        return None
    return matches[0]


def load_companies(companies: Path, book: Catalog, aliases: list[tuple[str, str]]) -> CompanyBundle:
    frame = _read_primary(companies)
    sample_path = sample_path_near(companies)
    sample, dropped = _read_sample(sample_path) if sample_path is not None else (None, [])
    bundle = CompanyBundle()
    if dropped:
        bundle.notes.append("Столбец «Руководство» в выборке не прочитан: фамилии в версию не входят.")
    discovered: dict[str, IndicatorSpec] = {item.code: item for item in INDICATORS}
    unknown_notes: set[str] = set()
    used_ids: set[str] = set()
    seen: set[tuple[str, str, str]] = set()
    values: dict[tuple[str, str, int], set[Decimal]] = {}
    old_ogrns: set[str] = set()

    for index, row in frame.iterrows():
        name = _text(row.get("Наименование"))
        address = _text(row.get("Адрес (место нахождения)"))
        ogrn = identifier_digits(row.get("Регистрационный номер"))
        join = ogrn if len(ogrn) in _OGRN_LEN else ""
        row_label = f"co-{index + 1}"
        if not name or not address:
            bundle.notes.append(f"{row_label}: нет наименования или адреса")
            continue
        if ogrn and not join:
            bundle.notes.append(f"{name}: ОГРН из {len(ogrn)} цифр не сопоставляется")
        key = (join, fold(address), "company")
        if join and key in seen:
            bundle.notes.append(f"{name}: дубликат ОГРН, адреса и типа, в версию не вошла")
            continue
        if join:
            seen.add(key)
            old_ogrns.add(join)
        inn = _inn(row.get("Код налогоплательщика"))
        row_id = _row_id(join or ogrn, used_ids)
        org = Org(
            row_id=row_id,
            type="company",
            name=name,
            short_name=_text(row.get("Краткое наименование")),
            address=address,
            status="no_building",
            subject_name="",
            inn=inn,
            ogrn=ogrn,
            phone=_text(row.get("Телефон")),
            website=_text(row.get("Сайт в сети Интернет")),
            okved=_text(row.get("Вид деятельности/отрасль")),
            segment="не классифицировано",
            accepted_without_inn=not inn,
        )
        _place(org, row.get("Координаты"), book, aliases)
        money_key = inn or row_id
        _take_numbers(row, money_key, org.name, bundle, discovered, unknown_notes, values, join)
        _take_capital(row, money_key, bundle, values, join)
        bundle.orgs.append(org)
        _attrs_from_row(bundle, org, row, source="прежний файл компаний")

    sample_ogrns: set[str] = set()
    seen_sample: set[str] = set()
    if sample is not None:
        for index, row in sample.iterrows():
            name = _text(row.get("Наименование"))
            ogrn = identifier_digits(row.get("Регистрационный номер"))
            if not name and not ogrn:
                continue
            label = name or f"строка выборки {int(index) + 1}"
            if not ogrn:
                bundle.notes.append(f"{label}: нет ОГРН, строка не сопоставлена")
                bundle.sample_skipped += 1
                continue
            if len(ogrn) not in _OGRN_LEN:
                bundle.notes.append(f"{label}: ОГРН из {len(ogrn)} цифр не сопоставляется")
                bundle.sample_skipped += 1
                continue
            if ogrn in seen_sample:
                bundle.notes.append(f"{label}: повтор ОГРН в выборке, учтён один раз")
                bundle.sample_skipped += 1
                continue
            seen_sample.add(ogrn)
            sample_ogrns.add(ogrn)
            if ogrn in old_ogrns:
                bundle.sample_matched += 1
                _compare_2025(label, ogrn, row, values, bundle.notes)
                continue
            before = len(bundle.orgs)
            _orphan(row, name, ogrn, book, aliases, used_ids, bundle, discovered, unknown_notes)
            if len(bundle.orgs) > before:
                bundle.sample_only += 1
            else:
                bundle.sample_skipped += 1
    from agrokontur.ingest.registry_files import _city

    for org in bundle.orgs:
        org.in_sample = bool(sample_ogrns) and org.ogrn in sample_ogrns
        if not org.settlement:
            org.settlement = _city(org.address)
        _flag(bundle, org)
    if sample is None:
        bundle.notes.append("Файла выборки рядом нет: метка выборки ни у кого не стоит.")
    bundle.metrics = _metric_defs(discovered, {cell.indicator for cell in bundle.cells})
    return bundle


def _read_primary(path: Path) -> pd.DataFrame:
    frame = pd.read_excel(path, dtype=str)
    frame.columns = [str(column).strip() for column in frame.columns]
    blocked = [name for name in frame.columns if blocked_column(name)]
    if blocked:
        raise ValueError("в файле компаний остался столбец с фамилией: " + ", ".join(blocked))
    return frame


def _read_sample(path: Path) -> tuple[pd.DataFrame, list[str]]:
    frame = pd.read_excel(path, sheet_name="report", header=3, dtype=str)
    frame.columns = [str(column).strip() for column in frame.columns]
    blocked = [name for name in frame.columns if blocked_column(name)]
    if blocked:
        frame = frame.drop(columns=blocked)
    return frame, blocked


def _orphan(
    row: pd.Series,
    name: str,
    ogrn: str,
    book: Catalog,
    aliases: list[tuple[str, str]],
    used_ids: set[str],
    bundle: CompanyBundle,
    discovered: dict[str, IndicatorSpec],
    unknown_notes: set[str],
) -> None:
    address = _text(row.get("Адрес (место нахождения)"))
    if not address:
        bundle.notes.append(f"{name}: нет в прежнем файле и нет адреса, в версию не вошла")
        return
    row_id = _row_id(ogrn, used_ids)
    org = Org(
        row_id=row_id,
        type="company",
        name=name,
        short_name=_text(row.get("Краткое наименование")),
        address=address,
        status="no_building",
        ogrn=ogrn,
        okved=_text(row.get("Вид деятельности/отрасль")),
        segment="не классифицировано",
        accepted_without_inn=True,
        in_sample=True,
    )
    subject = resolve_subject(address, book, aliases)
    if subject is not None:
        org.subject_name = subject.name
        org.subject_code = subject.code
    bundle.notes.append(
        f"{name}: ОГРН {ogrn} нет в прежнем файле, взяты только показатели 2025 года, без ИНН и без координат"
    )
    _take_numbers(row, row_id, name, bundle, discovered, unknown_notes, {}, ogrn)
    _take_capital(row, row_id, bundle, {}, ogrn)
    bundle.orgs.append(org)
    _attrs_from_row(bundle, org, row, source="выборка 2025, пары в прежнем файле нет")


def _compare_2025(name: str, ogrn: str, row: pd.Series, values: dict, notes: list[str]) -> None:
    found = 0
    missing = 0
    for column in row.index:
        parsed = parse_wide_column(column)
        if parsed is None or parsed[0] != 2025:
            continue
        year, title, unit = parsed
        spec = BY_COLUMN.get(title)
        if spec is None:
            continue
        amount = parse_number(row.get(column))
        if amount is None:
            continue
        stored = _stored(spec, amount, unit)
        if stored is None:
            continue
        known = values.get((ogrn, spec.code, year))
        fresh = Decimal(int(stored)) if float(stored).is_integer() else Decimal(str(stored))
        if known and fresh in known:
            continue
        if known:
            found += 1
            if found <= 3:
                notes.append(
                    f"{name}: {year}, {title} в выборке отличается от прежнего файла, оставлено значение прежнего файла"
                )
            continue
        missing += 1
        if missing <= 3:
            notes.append(
                f"{name}: {year}, {title} есть только в выборке, значение выборки не используется, ячейка остаётся пустой"
            )
    if found > 3:
        notes.append(f"{name}: ещё {found - 3} расхождений 2025 года, оставлено значение прежнего файла")
    if missing > 3:
        notes.append(
            f"{name}: ещё {missing - 3} показателей 2025 года есть только в выборке, "
            "значение выборки не используется, ячейка остаётся пустой"
        )


def _take_numbers(
    row: pd.Series,
    money_key: str,
    name: str,
    bundle: CompanyBundle,
    discovered: dict[str, IndicatorSpec],
    unknown_notes: set[str],
    values: dict[tuple[str, str, int], set[Decimal]],
    ogrn: str,
) -> None:
    for column in row.index:
        parsed = parse_wide_column(column)
        if parsed is None:
            continue
        year, title, unit = parsed
        spec = BY_COLUMN.get(title)
        if spec is None:
            spec = _unknown(title, unit)
            discovered.setdefault(spec.code, spec)
            if spec.code not in unknown_notes:
                unknown_notes.add(spec.code)
                bundle.notes.append(f"неизвестный показатель «{title}» записан как {spec.code}")
        amount = parse_number(row.get(column))
        if amount is None:
            continue
        stored = _stored(spec, amount, unit)
        if stored is None:
            bundle.notes.append(f"{name}: не разобрали единицу «{unit or 'пусто'}» у «{title}»")
            continue
        bundle.cells.append(MoneyCell(money_key, spec.code, year, stored))
        if ogrn:
            marker = Decimal(int(stored)) if float(stored).is_integer() else Decimal(str(stored))
            values.setdefault((ogrn, spec.code, year), set()).add(marker)
        if spec.code == "revenue" and stored < 0:
            bundle.notes.append(f"{name}: выручка {year} отрицательна и требует подтверждения")


def _take_capital(row: pd.Series, money_key: str, bundle: CompanyBundle, values: dict, ogrn: str) -> None:
    column = next((name for name in row.index if str(name).startswith("Уставный капитал")), None)
    if column is None:
        return
    amount = parse_number(row.get(column))
    if amount is None:
        return
    # Капитал уже в рублях и на миллион не умножается. Год 0 отделяет его от ряда 2021–2025.
    stored = float(amount)
    bundle.cells.append(MoneyCell(money_key, "capital", SNAPSHOT_YEAR, stored))
    if ogrn:
        marker = Decimal(int(stored)) if float(stored).is_integer() else Decimal(str(stored))
        values.setdefault((ogrn, "capital", SNAPSHOT_YEAR), set()).add(marker)


def _stored(spec: IndicatorSpec, amount: Decimal, unit: str) -> float | None:
    if spec.code == "headcount" or spec.display == "count":
        return float(amount)
    if spec.code == "capital":
        return float(amount)
    if not unit:
        unit = "млн. RUB" if spec.display == "million" else "RUB"
    return store_amount(amount, unit)


def _unknown(title: str, unit: str) -> IndicatorSpec:
    digest = hashlib.sha1(fold(title).encode()).hexdigest()[:8]
    if unit == "%":
        db_unit, additive, display = "pct", False, "pct"
    elif unit in {"млн. RUB", "тыс. RUB", "RUB"}:
        db_unit, additive, display = "rub", True, "million" if unit == "млн. RUB" else "rub"
    else:
        db_unit, additive, display = "count", True, "count"
    return IndicatorSpec(f"x{digest}", title, title, db_unit, additive, True, display, 500)


def _metric_defs(discovered: dict[str, IndicatorSpec], used: set[str]) -> list[MetricDef]:
    specs = [item for item in discovered.values() if item.code in used]
    specs.sort(key=lambda item: (item.ord, item.title_ru))
    return [
        MetricDef(item.code, item.title_ru, item.unit, item.additive, item.ord)
        for item in specs
    ]


def _attrs_from_row(bundle: CompanyBundle, org: Org, row: pd.Series, source: str) -> None:
    order = 0
    seen: set[str] = set()
    for column in row.index:
        title = str(column).strip()
        if not title or title in seen or parse_wide_column(title) is not None or blocked_column(title):
            continue
        seen.add(title)
        text = _attr_text(row.get(column))
        if not text:
            continue
        order += 1
        bundle.attrs.append(CompanyAttr(org.row_id, order, title, text))
    order += 1
    bundle.attrs.append(CompanyAttr(org.row_id, order, SOURCE_ATTR, source))


def _flag(bundle: CompanyBundle, org: Org) -> None:
    order = 1000
    bundle.attrs.append(CompanyAttr(org.row_id, order, SAMPLE_ATTR, "да" if org.in_sample else "нет"))
    point = "есть координаты" if org.lat is not None and org.lon is not None else "нет координат"
    bundle.attrs.append(CompanyAttr(org.row_id, order + 1, POINT_ATTR, point))


def _place(org: Org, raw: object, book: Catalog, aliases: list[tuple[str, str]]) -> None:
    subject = resolve_subject(org.address, book, aliases)
    if subject is not None:
        org.subject_name = subject.name
        org.subject_code = subject.code
    elif not org.subject_name:
        org.subject_name = _region_hint(org.address)
    pair = parse_coordinate_pair(raw)
    if pair is None:
        return
    org.lat, org.lon = pair
    org.precision = "building"
    org.coord_source = "file_verified"


def _region_hint(address: str) -> str:
    parts = [part.strip() for part in address.split(",") if part.strip()]
    if len(parts) > 1:
        return parts[1][:80]
    return ""


def _row_id(ogrn: str, used: set[str]) -> str:
    base = f"co-{ogrn}" if ogrn else "co-row"
    if base not in used:
        used.add(base)
        return base
    number = 2
    while f"{base}-{number}" in used:
        number += 1
    ident = f"{base}-{number}"
    used.add(ident)
    return ident


def _attr_text(value: object) -> str:
    text = _text(value)
    if _DATE.match(text):
        return text[:10]
    return text


def _text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() == "nan":
        return ""
    return text


def _inn(value: object) -> str | None:
    digits = identifier_digits(value)
    if len(digits) in (10, 12):
        return digits
    return None
