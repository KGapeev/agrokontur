"""Боевые файлы вузов, СУЗов и компаний. Фамилии руководителей в версию не читаются."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from agrokontur.config import APP_ROOT
from agrokontur.domain.models import CompanyAttr, MetricDef, MoneyCell, Org
from agrokontur.domain.territory import coordinate_ok
from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog
from agrokontur.ingest.place import attach_contours
from agrokontur.ingest.subjects import alias_index, resolve_subject

EDUCATION_FILE = "agrarnye_vuzy_i_ssuzy.xlsx"
COMPANY_FILE = "spark_kompanii_koordinaty.xlsx"
COMPANY_SQLITE = "spark_kompanii_koordinaty.sqlite"
YEARS = (2021, 2022, 2023, 2024, 2025)
_CITY = re.compile(r"(?i)(?:^|,\s*)г\.\s+(?!о\.)([^,]{2,60})")
_TYPE = {"вуз": "vuz", "ссуз": "suz", "суз": "suz"}


@dataclass
class RegistryLoad:
    orgs: list[Org] = field(default_factory=list)
    financials: list[MoneyCell] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    metrics: list[MetricDef] = field(default_factory=list)
    attrs: list[CompanyAttr] = field(default_factory=list)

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


def company_source() -> Path | None:
    """SQLite-выгрузка — источник компаний. xlsx остаётся, если sqlite ещё нет."""

    folder = raw_dir()
    sqlite_path = folder / COMPANY_SQLITE
    if sqlite_path.is_file():
        return sqlite_path
    xlsx_path = folder / COMPANY_FILE
    if xlsx_path.is_file():
        return xlsx_path
    return None


def xlsx_beside(source: Path) -> Path | None:
    """Тот же каталог, xlsx для сверки. Сам источник сюда не попадает."""

    candidate = source.with_name(COMPANY_FILE)
    if candidate.is_file() and candidate.resolve() != source.resolve():
        return candidate
    return None


def registry_paths() -> tuple[Path, Path] | None:
    education = raw_dir() / EDUCATION_FILE
    company = company_source()
    if education.is_file() and company is not None:
        return education, company
    return None


def _rub_from_millions(value: object) -> float | None:
    """Млн рублей из ячейки → рубли. Пусто и нечисловой текст остаются пустыми, не нулём."""

    from agrokontur.ingest.spark import parse_number, store_amount

    amount = parse_number(value)
    if amount is None:
        return None
    return store_amount(amount, "млн. RUB")


def _companies(companies: Path, book: Catalog, aliases: list[tuple[str, str]]):
    """Компании прежнего файла. Колонка «Руководство» в выборке рядом пропускается и загрузку не роняет."""

    from agrokontur.ingest.spark import load_companies

    return load_companies(companies, book, aliases)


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
    from agrokontur.ingest.spark import load_companies

    loaded = RegistryLoad()
    aliases = alias_index(book)
    loaded.orgs.extend(_education(education, book, aliases, loaded.notes))
    bundle = load_companies(companies, book, aliases)
    loaded.orgs.extend(bundle.orgs)
    loaded.financials.extend(bundle.cells)
    loaded.metrics.extend(bundle.metrics)
    loaded.attrs.extend(bundle.attrs)
    loaded.notes.extend(bundle.notes)
    loaded.notes.extend(attach_contours(loaded.orgs, book))
    from agrokontur.geo.municipal import assign_municipalities

    assign_municipalities(loaded.orgs, book)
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

