"""Боевые файлы вузов, СУЗов и компаний. Фамилии руководителей в версию не читаются."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd

from agrokontur.config import APP_ROOT
from agrokontur.domain.models import MoneyCell, Org
from agrokontur.domain.territory import coordinate_ok
from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog
from agrokontur.ingest.place import attach_contours
from agrokontur.ingest.subjects import alias_index, resolve_subject

EDUCATION_FILE = "agrarnye_vuzy_i_ssuzy.xlsx"
COMPANY_FILE = "spark_kompanii_koordinaty.xlsx"
MILLION = Decimal(1_000_000)
YEARS = (2021, 2022, 2023, 2024, 2025)
_CITY = re.compile(r"(?i)(?:^|,\s*)г\.\s+(?!о\.)([^,]{2,60})")
_TYPE = {"вуз": "vuz", "ссуз": "suz", "суз": "suz"}


@dataclass
class RegistryLoad:
    orgs: list[Org] = field(default_factory=list)
    financials: list[MoneyCell] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        result = {"rows": len(self.orgs), "on_map": 0, "no_house_number": 0, "contour_conflict": 0, "no_building": 0, "unmatched": 0}
        for org in self.orgs:
            if org.status in result:
                result[org.status] += 1
            if not org.subject_code:
                result["unmatched"] += 1
        for type_code in ("suz", "vuz", "company"):
            result[type_code] = sum(1 for org in self.orgs if org.type == type_code and org.status == "on_map")
        return result


def raw_dir() -> Path:
    return APP_ROOT / "data" / "raw"


def registry_paths() -> tuple[Path, Path] | None:
    education = raw_dir() / EDUCATION_FILE
    company = raw_dir() / COMPANY_FILE
    if education.is_file() and company.is_file():
        return education, company
    return None


def parse_coordinate_pair(value: object) -> tuple[float, float] | None:
    """Широта и долгота в одной ячейке, через пробел. Запятая — десятичный знак или разделитель пары."""

    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    numbers = re.findall(r"-?\d+(?:[.,]\d+)?", text)
    if len(numbers) != 2:
        return None
    try:
        lat = float(numbers[0].replace(",", "."))
        lon = float(numbers[1].replace(",", "."))
    except ValueError:
        return None
    if not coordinate_ok(lat, lon):
        return None
    return lat, lon


def _text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() == "nan":
        return ""
    return text


def _rub_from_millions(value: object) -> float | None:
    text = _text(value).replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        amount = Decimal(text)
    except Exception:
        return None
    rub = (amount * MILLION).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return float(rub)


def _count(value: object) -> float | None:
    text = _text(value).replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _region_hint(address: str) -> str:
    parts = [part.strip() for part in address.split(",") if part.strip()]
    if len(parts) > 1:
        return parts[1][:80]
    return ""


def _city(address: str) -> str:
    found = _CITY.search(address)
    if not found:
        return ""
    return found.group(1).strip()


def _point(org: Org, raw: object) -> None:
    pair = parse_coordinate_pair(raw)
    if pair is None:
        return
    org.lat, org.lon = pair
    org.precision = "building"
    org.coord_source = "file_verified"


def load_registry(education: Path, companies: Path, book: Catalog) -> RegistryLoad:
    loaded = RegistryLoad()
    aliases = alias_index(book)
    loaded.orgs.extend(_education(education, book, aliases, loaded.notes))
    company_orgs, cells = _companies(companies, book, aliases, loaded.notes)
    loaded.orgs.extend(company_orgs)
    loaded.financials.extend(cells)
    loaded.notes.extend(attach_contours(loaded.orgs, book))
    return loaded


def _education(path: Path, book: Catalog, aliases: list[tuple[str, str]], notes: list[str]) -> list[Org]:
    frame = pd.read_excel(path, dtype=str)
    blocked = [name for name in frame.columns if fold(name) in {"руководитель", "руководство"}]
    if blocked:
        raise ValueError("в файле образования остался столбец с фамилией: " + ", ".join(blocked))
    orgs: list[Org] = []
    for index, row in frame.iterrows():
        type_code = _TYPE.get(fold(_text(row.get("Тип организации"))))
        name = _text(row.get("Название организации"))
        address = _text(row.get("Адрес"))
        region = _text(row.get("Название региона"))
        row_id = f"edu-{index + 1}"
        if type_code is None or not name or not address or not region:
            notes.append(f"{row_id}: нет типа, названия, адреса или региона")
            continue
        subject = resolve_subject(region, book, aliases)
        org = Org(
            row_id=row_id,
            type=type_code,
            name=name,
            address=address,
            status="no_building",
            subject_name=subject.name if subject else region,
            subject_code=subject.code if subject else "",
            settlement=_city(address),
            website=_text(row.get("Сайт")),
            segment="не классифицировано",
            accepted_without_inn=True,
        )
        _point(org, row.get("Координаты"))
        orgs.append(org)
    return orgs


def _companies(
    path: Path,
    book: Catalog,
    aliases: list[tuple[str, str]],
    notes: list[str],
) -> tuple[list[Org], list[MoneyCell]]:
    frame = pd.read_excel(path, dtype=str)
    blocked = [name for name in frame.columns if "руковод" in fold(name) or "директор" in fold(name)]
    if blocked:
        raise ValueError("в файле компаний остался столбец с фамилией: " + ", ".join(blocked))
    orgs: list[Org] = []
    cells: list[MoneyCell] = []
    seen: set[tuple[str, str, str]] = set()
    for index, row in frame.iterrows():
        name = _text(row.get("Наименование"))
        address = _text(row.get("Адрес (место нахождения)"))
        ogrn = "".join(ch for ch in _text(row.get("Регистрационный номер")) if ch.isdigit())
        row_id = f"co-{index + 1}"
        if not name or not address:
            notes.append(f"{row_id}: нет наименования или адреса")
            continue
        key = (ogrn, fold(address), "company")
        if ogrn and key in seen:
            notes.append(f"{name}: дубликат ОГРН, адреса и типа, в версию не вошла")
            continue
        if ogrn:
            seen.add(key)
        subject = resolve_subject(address, book, aliases)
        inn = _inn(row.get("Код налогоплательщика"))
        org = Org(
            row_id=row_id,
            type="company",
            name=name,
            short_name=_text(row.get("Краткое наименование")),
            address=address,
            status="no_building",
            subject_name=subject.name if subject else _region_hint(address),
            subject_code=subject.code if subject else "",
            settlement=_city(address),
            inn=inn,
            ogrn=ogrn,
            phone=_text(row.get("Телефон")),
            website=_text(row.get("Сайт в сети Интернет")),
            okved=_text(row.get("Вид деятельности/отрасль")),
            segment="не классифицировано",
            accepted_without_inn=not inn,
        )
        _point(org, row.get("Координаты"))
        orgs.append(org)
        # С ИНН суммы склеиваются по организации. Без ИНН ключ — строка, в сумму N она не входит.
        money_key = inn or row_id
        for year in YEARS:
            for indicator, column in (
                ("revenue", f"{year}, Выручка, млн. RUB"),
                ("profit", f"{year}, Чистая прибыль (убыток), млн. RUB"),
            ):
                amount = _rub_from_millions(row.get(column))
                if amount is None:
                    continue
                cells.append(MoneyCell(money_key, indicator, year, amount))
                if indicator == "revenue" and amount < 0:
                    notes.append(f"{name}: выручка {year} отрицательна и требует подтверждения")
            headcount = _count(row.get(f"{year}, Среднесписочная численность работников"))
            if headcount is not None:
                cells.append(MoneyCell(money_key, "headcount", year, headcount))
    return orgs, cells


def _inn(value: object) -> str | None:
    digits = "".join(ch for ch in _text(value) if ch.isdigit())
    if len(digits) in (10, 12):
        return digits
    return None
