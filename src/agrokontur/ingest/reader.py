"""ФН-15. Запрещённый столбец отклоняет файл целиком, строка в версию не попадает."""

from __future__ import annotations

import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from agrokontur.domain.models import MoneyCell, Org
from agrokontur.domain.textnorm import fold

FORBIDDEN = ("руковод", "директор", "паспорт", "личная почта", "личный телефон")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_UNCOMPRESSED = 200 * 1024 * 1024
MAX_ROWS = 100_000
TYPE_ALIASES = {
    "суз": "suz",
    "ссуз": "suz",
    "вуз": "vuz",
    "компания": "company",
    "suz": "suz",
    "vuz": "vuz",
    "company": "company",
}


@dataclass
class LoadOptions:
    columns: dict[str, str]
    constant_type: str | None = None
    constant_year: int | None = None
    unit: str = "rub"
    coordinates_verified: bool = False


@dataclass
class LoadResult:
    ok: bool
    reason: str = ""
    orgs: list[Org] = field(default_factory=list)
    financials: list[MoneyCell] = field(default_factory=list)
    protocol: list[str] = field(default_factory=list)
    show_revenue: bool = False
    show_profit: bool = False
    show_headcount: bool = False
    factor: int = 1


def _forbidden(columns: list[str]) -> list[str]:
    found = []
    for name in columns:
        folded = fold(name)
        if any(token in folded for token in FORBIDDEN):
            found.append(name)
    return found


def _cell(row: pd.Series, column: str | None):
    if not column or column not in row.index:
        return None
    value = row[column]
    if pd.isna(value):
        return None
    return value


def _text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _number(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _digits(value: str) -> str:
    from agrokontur.ingest.spark import identifier_digits

    return identifier_digits(value)


def declared_size(path: Path) -> int:
    """Для xlsx — сумма размеров в zip, чтобы отсечь архив с раздутым содержимым."""

    if path.suffix.lower() == ".xlsx" and zipfile.is_zipfile(path):
        total = 0
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                total += info.file_size
        return total
    return path.stat().st_size


def save_upload(directory: Path, suffix: str, payload: bytes) -> Path:
    if len(payload) > MAX_UPLOAD_BYTES:
        raise ValueError("файл больше 50 МБ")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{uuid.uuid4().hex}{suffix}"
    target.write_bytes(payload)
    return target


def read_frame(path: Path, *, nrows: int | None = None) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, encoding="utf-8", on_bad_lines="error", nrows=nrows)
    return pd.read_excel(path, dtype=str, nrows=nrows)


def read_table(path: Path, options: LoadOptions) -> LoadResult:
    if options.unit not in {"rub", "thousand"}:
        return LoadResult(False, reason="иная валюта или единица не принимается")
    if declared_size(path) > MAX_UNCOMPRESSED:
        return LoadResult(False, reason="файл больше 200 МБ в распакованном виде")
    try:
        frame = read_frame(path)
    except UnicodeDecodeError:
        return LoadResult(False, reason="csv принимается только в UTF-8")
    except pd.errors.ParserError:
        return LoadResult(False, reason="csv не разобран: лишние или недостающие поля")
    if len(frame) > MAX_ROWS:
        return LoadResult(False, reason=f"в файле больше {MAX_ROWS} строк")
    frame.columns = [str(column).strip() for column in frame.columns]
    blocked = _forbidden(list(frame.columns))
    if blocked:
        return LoadResult(False, reason="файл отклонён: столбец с данными физического лица: " + ", ".join(blocked))
    factor = 1 if options.unit == "rub" else 1000
    mapped = options.columns
    show_revenue = bool(mapped.get("revenue"))
    show_profit = bool(mapped.get("profit"))
    show_headcount = bool(mapped.get("headcount"))
    if not mapped.get("name") or not mapped.get("address") or not mapped.get("subject"):
        return LoadResult(False, reason="не сопоставлены обязательные столбцы: наименование, адрес, субъект")
    if not mapped.get("type") and not options.constant_type:
        return LoadResult(False, reason="не сопоставлен тип организации")
    orgs: list[Org] = []
    financials: list[MoneyCell] = []
    protocol: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for index, row in frame.iterrows():
        type_raw = _text(_cell(row, mapped.get("type"))) or (options.constant_type or "")
        type_code = TYPE_ALIASES.get(fold(type_raw))
        name = _text(_cell(row, mapped.get("name")))
        address = _text(_cell(row, mapped.get("address")))
        subject = _text(_cell(row, mapped.get("subject")))
        row_id = f"r{index + 1}"
        if type_code is None or not name or not address or not subject:
            protocol.append(f"{row_id}: не вошла в версию, нет типа, наименования, адреса или субъекта")
            continue
        inn_raw = _digits(_text(_cell(row, mapped.get("inn"))))
        inn = inn_raw if len(inn_raw) in {10, 12} else None
        if inn_raw and inn is None:
            protocol.append(f"{name}: ИНН не 10 и не 12 цифр, в сумму не войдёт без решения")
        key = (inn or "", fold(address), type_code)
        if inn and key in seen:
            protocol.append(f"{name}: дубликат ИНН, адреса и типа, в версию не вошла")
            continue
        if inn:
            seen.add(key)
        lat = _number(_cell(row, mapped.get("lat"))) if options.coordinates_verified else None
        lon = _number(_cell(row, mapped.get("lon"))) if options.coordinates_verified else None
        precision = "building" if lat is not None and lon is not None else ""
        source = "file_verified" if precision else ""
        org = Org(
            row_id=row_id,
            type=type_code,
            name=name,
            address=address,
            status="no_building",
            subject_name=subject,
            inn=inn,
            short_name=_text(_cell(row, mapped.get("short_name"))),
            settlement=_text(_cell(row, mapped.get("settlement"))),
            kind=_text(_cell(row, mapped.get("kind"))),
            founder=_text(_cell(row, mapped.get("founder"))),
            ownership=_text(_cell(row, mapped.get("ownership"))),
            org_status=_text(_cell(row, mapped.get("org_status"))),
            website=_text(_cell(row, mapped.get("website"))),
            phone=_text(_cell(row, mapped.get("phone"))),
            segment=_text(_cell(row, mapped.get("segment"))) or "не классифицировано",
            okved=_text(_cell(row, mapped.get("okved"))),
            ogrn=_digits(_text(_cell(row, mapped.get("ogrn")))),
            lat=lat,
            lon=lon,
            precision=precision,
            coord_source=source,
        )
        orgs.append(org)
        if not inn:
            continue
        year_value = _number(_cell(row, mapped.get("year")))
        year = int(year_value) if year_value is not None else options.constant_year
        if year is None:
            continue
        for indicator, flag in (("revenue", show_revenue), ("profit", show_profit), ("headcount", show_headcount)):
            if not flag:
                continue
            amount = _number(_cell(row, mapped.get(indicator)))
            if amount is None:
                # Пустая ячейка не становится нулём.
                continue
            stored = amount * factor if indicator != "headcount" else amount
            financials.append(MoneyCell(inn, indicator, year, stored))
            if indicator == "revenue" and stored < 0:
                protocol.append(f"{name}: выручка отрицательна и требует подтверждения")
    return LoadResult(
        True,
        orgs=orgs,
        financials=financials,
        protocol=protocol,
        show_revenue=show_revenue,
        show_profit=show_profit,
        show_headcount=show_headcount,
        factor=factor,
    )
