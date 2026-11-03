"""Отдельный реестр школ. Файл xlsx, csv или sqlite кладётся в data/raw.

Без файла слой на карте выключен, импорт ничего не стирает и исключения не поднимает.
Повтор с тем же файлом таблицу не переписывает.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from agrokontur.domain.models import Org
from agrokontur.domain.schools import School
from agrokontur.domain.territory import coordinate_ok
from agrokontur.domain.textnorm import fold
from agrokontur.ingest.registry_files import raw_dir

# Широта Крыма ~44, Калининград ~19° в.д., северные острова ~82, Чукотка бывает западнее 180.
_LAT = (41.0, 82.2)
_LON_EAST = (19.0, 180.0)
_LON_WEST = (-180.0, -168.0)
_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")

_COLUMNS = {
    "row_no": ("№", "n", "номер", "no"),
    "name": ("наименование",),
    "reg_number": ("регистрационный номер",),
    "short_name": ("краткое наименование",),
    "full_name": ("наименование полное", "полное наименование"),
    "address": ("адрес (место нахождения)", "адрес"),
    "coordinates": ("координаты",),
    "address_plain": ("адрес, без индекса", "адрес без индекса"),
    "region": ("регион",),
    "leadership": ("руководство",),
    "website": ("сайт в сети интернет", "сайт"),
    "registered_on": ("дата регистрации",),
    "activity": ("вид деятельности/отрасль", "вид деятельности", "отрасль"),
    "ownership": ("форма собственности",),
}


@dataclass
class ParsedCoord:
    lat: float | None = None
    lon: float | None = None
    note: str = "empty"


@dataclass
class SchoolReport:
    source_name: str
    accepted: int = 0
    rejected: int = 0
    without_coordinates: int = 0
    swapped: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        tail = " ".join(self.notes[:12])
        return (
            f"Школы: принято {self.accepted}, отброшено {self.rejected}, "
            f"без координат {self.without_coordinates}, широта и долгота переставлены {self.swapped}. {tail}"
        ).strip()


def norm_header(value: object) -> str:
    text = fold(value)
    text = text.replace("—", "-").replace("–", "-")
    text = re.sub(r"\s*/\s*", "/", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text


def _in_russia(lat: float, lon: float) -> bool:
    if not (_LAT[0] <= lat <= _LAT[1]) or not coordinate_ok(lat, lon):
        return False
    if _LON_EAST[0] <= lon <= _LON_EAST[1]:
        return True
    return _LON_WEST[0] <= lon <= _LON_WEST[1]


def parse_school_coordinate(value: object) -> ParsedCoord:
    """«Шир, дол». Запятая — и десятичный знак, и разделитель. Перепутанный порядок сверяется с границами РФ."""

    if value is None:
        return ParsedCoord()
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "-", "—"}:
        return ParsedCoord()
    raw = _NUMBER.findall(text)
    if len(raw) != 2:
        return ParsedCoord(note="unparsed")
    try:
        first = float(raw[0].replace(",", "."))
        second = float(raw[1].replace(",", "."))
    except ValueError:
        return ParsedCoord(note="unparsed")
    direct = _in_russia(first, second)
    swapped = _in_russia(second, first)
    if direct:
        return ParsedCoord(first, second, "")
    if swapped:
        return ParsedCoord(second, first, "swapped")
    return ParsedCoord(note="outside")


def school_candidates(folder: Path | None = None) -> list[Path]:
    root = folder or raw_dir()
    if not root.is_dir():
        return []
    found = []
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.suffix.casefold() not in {".xlsx", ".csv", ".sqlite", ".db"}:
            continue
        name = path.name.casefold()
        if any(token in name for token in ("school", "школ", "shkol")):
            found.append(path)
    return found


def read_school_frame(path: Path) -> pd.DataFrame:
    suffix = path.suffix.casefold()
    if suffix == ".csv":
        sample = path.read_text(encoding="utf-8-sig")[:4000]
        sep = ";" if sample.count(";") >= sample.count(",") else ","
        return pd.read_csv(path, dtype=str, sep=sep, encoding="utf-8-sig")
    if suffix == ".xlsx":
        return pd.read_excel(path, dtype=str)
    if suffix in {".sqlite", ".db"}:
        source = sqlite3.connect(path)
        tables = [
            row[0]
            for row in source.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
        ]
        table = "school" if "school" in tables else (tables[0] if tables else "")
        if not table or not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9_]+", table):
            source.close()
            raise ValueError("в sqlite нет таблицы школ")
        frame = pd.read_sql_query(f'SELECT * FROM "{table}"', source)
        source.close()
        return frame
    raise ValueError("школы читаются из xlsx, csv или sqlite")


def _mapped(frame: pd.DataFrame) -> dict[str, str]:
    found: dict[str, str] = {}
    aliases = {norm_header(alias): key for key, names in _COLUMNS.items() for alias in names}
    for column in frame.columns:
        key = aliases.get(norm_header(column))
        if key and key not in found:
            found[key] = str(column)
    return found


def _cell(row: pd.Series, column: str | None) -> str:
    if not column:
        return ""
    value = row.get(column)
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none"}:
        return ""
    return text


def _reg_key(value: str) -> str:
    return re.sub(r"\s+", "", fold(value))


def _row_id(reg: str, ordinal: int, used: set[str]) -> str:
    cleaned = re.sub(r"\s+", "-", reg.strip())
    cleaned = re.sub(r"[^\w\-]+", "", cleaned, flags=re.UNICODE).strip("-")
    base = f"school-{cleaned}" if cleaned else f"school-row-{ordinal}"
    ident = base[:96]
    number = 2
    while ident in used:
        ident = f"{base[:80]}-{number}"
        number += 1
    used.add(ident)
    return ident


def _records(frame: pd.DataFrame) -> tuple[list[School], SchoolReport]:
    columns = _mapped(frame)
    report = SchoolReport(source_name="")
    schools: list[School] = []
    seen_reg: set[str] = set()
    used_ids: set[str] = set()
    for ordinal, (_, row) in enumerate(frame.iterrows(), start=1):
        name = _cell(row, columns.get("name")) or _cell(row, columns.get("full_name")) or _cell(row, columns.get("short_name"))
        reg = _cell(row, columns.get("reg_number"))
        if not name:
            report.rejected += 1
            if len(report.notes) < 30:
                report.notes.append(f"строка {ordinal}: нет наименования")
            continue
        key = _reg_key(reg)
        if key and key in seen_reg:
            report.rejected += 1
            if len(report.notes) < 30:
                report.notes.append(f"строка {ordinal}: повтор регистрационного номера {reg}")
            continue
        if key:
            seen_reg.add(key)
        parsed = parse_school_coordinate(_cell(row, columns.get("coordinates")))
        note = ""
        lat = lon = None
        if parsed.note == "swapped":
            lat, lon = parsed.lat, parsed.lon
            note = "широта и долгота переставлены"
            report.swapped += 1
        elif parsed.note == "":
            lat, lon = parsed.lat, parsed.lon
        else:
            report.without_coordinates += 1
            if parsed.note == "outside":
                note = "координаты вне границ РФ"
            elif parsed.note == "unparsed":
                note = "координаты не разобраны"
        school = School(
            row_id=_row_id(reg, ordinal, used_ids),
            name=name,
            reg_number=reg,
            row_no=_cell(row, columns.get("row_no")),
            short_name=_cell(row, columns.get("short_name")),
            full_name=_cell(row, columns.get("full_name")),
            address=_cell(row, columns.get("address")),
            address_plain=_cell(row, columns.get("address_plain")),
            region=_cell(row, columns.get("region")),
            leadership=_cell(row, columns.get("leadership")),
            website=_cell(row, columns.get("website")),
            registered_on=_cell(row, columns.get("registered_on"))[:10],
            activity=_cell(row, columns.get("activity")),
            ownership=_cell(row, columns.get("ownership")),
            lat=lat,
            lon=lon,
            coord_note=note,
        )
        schools.append(school)
        report.accepted += 1
    return schools, report


def _attach_subjects(schools: list[School]) -> None:
    try:
        from agrokontur.geo.contours import catalog
        from agrokontur.ingest.publish import classify
        from agrokontur.ingest.subjects import alias_index, resolve_subject
    except Exception:
        return
    try:
        book = catalog()
    except Exception:
        return
    aliases = alias_index(book)
    from shapely.geometry import Point

    for school in schools:
        subject = resolve_subject(school.region, book, aliases) or resolve_subject(school.address, book, aliases)
        if subject is None and school.lat is not None and school.lon is not None:
            point = Point(float(school.lon), float(school.lat))
            for item in book.subjects:
                if item.code == "example-krai" or item.geom is None or item.geom.is_empty:
                    continue
                if item.geom.covers(point):
                    subject = item
                    break
        if subject is None:
            school.subject_name = school.region
            continue
        school.subject_code = subject.code
        school.subject_name = subject.name
        if school.lat is None:
            continue
        org = _org(school)
        if subject.geom is None:
            continue
        status = classify(org, subject.geom, None)
        if status != "on_map":
            school.coord_note = (school.coord_note + "; " if school.coord_note else "") + "точка вне полигона субъекта"


def _org(school: School) -> Org:
    has_point = school.lat is not None and school.lon is not None
    status = "on_map" if has_point else "no_building"
    if has_point and school.subject_code and "вне полигона" in school.coord_note:
        status = "contour_conflict"
    return Org(
        row_id=school.row_id,
        type="school",
        name=school.name,
        short_name=school.short_name,
        address=school.address or school.address_plain or school.region or "адрес не указан",
        status=status,
        subject_code=school.subject_code,
        subject_name=school.subject_name or school.region,
        ownership=school.ownership,
        website=school.website,
        kind=school.activity,
        ogrn=school.reg_number,
        lat=school.lat,
        lon=school.lon,
        precision="building" if has_point and status == "on_map" else "",
        coord_source="file" if has_point else "",
    )


def import_schools(conn: sqlite3.Connection, path: Path) -> SchoolReport:
    frame = read_school_frame(path)
    schools, report = _records(frame)
    report.source_name = path.name
    _attach_subjects(schools)
    # Статус «вне полигона» считается уже после привязки, поэтому организацию собираем заново.
    conn.execute("DELETE FROM school")
    conn.executemany(
        """
        INSERT INTO school (
            row_id, reg_number, row_no, name, short_name, full_name, address, address_plain,
            region, subject_code, subject_name, leadership, website, registered_on, activity,
            ownership, lat, lon, coord_note
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (
                item.row_id,
                item.reg_number,
                item.row_no,
                item.name,
                item.short_name,
                item.full_name,
                item.address,
                item.address_plain,
                item.region,
                item.subject_code,
                item.subject_name,
                item.leadership,
                item.website,
                item.registered_on,
                item.activity,
                item.ownership,
                item.lat,
                item.lon,
                item.coord_note,
            )
            for item in schools
        ],
    )
    conn.execute(
        """
        INSERT INTO school_import (imported_at, source_name, accepted, rejected, without_coordinates, note)
        VALUES (?,?,?,?,?,?)
        """,
        (
            datetime.now(timezone.utc).isoformat(),
            path.name,
            report.accepted,
            report.rejected,
            report.without_coordinates,
            report.text,
        ),
    )
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    conn.execute(
        """
        INSERT INTO setting (key, value) VALUES ('school_file', ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """,
        (digest,),
    )
    conn.commit()
    return report


def sync_schools(conn: sqlite3.Connection, folder: Path | None = None, *, force: bool = False) -> SchoolReport | None:
    """Кладёт школы в таблицу, если файл нашёлся. Без файла таблица не трогается."""

    path = next(iter(school_candidates(folder)), None)
    if path is None:
        return None
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    saved = conn.execute("SELECT value FROM setting WHERE key='school_file'").fetchone()
    if not force and saved is not None and saved["value"] == digest:
        return None
    return import_schools(conn, path)


def school_count(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM school").fetchone()
    return int(row["n"] if isinstance(row, sqlite3.Row) else row[0])


def load_schools(conn: sqlite3.Connection) -> list[School]:
    rows = conn.execute(
        """
        SELECT row_id, reg_number, row_no, name, short_name, full_name, address, address_plain,
               region, subject_code, subject_name, leadership, website, registered_on, activity,
               ownership, lat, lon, coord_note
        FROM school
        ORDER BY name
        """
    ).fetchall()
    return _schools_from_rows(rows)


def _schools_from_rows(rows) -> list[School]:
    schools = []
    for row in rows:
        lat = row["lat"]
        lon = row["lon"]
        schools.append(
            School(
                row_id=row["row_id"],
                name=row["name"] or "",
                reg_number=row["reg_number"] or "",
                row_no=row["row_no"] or "",
                short_name=row["short_name"] or "",
                full_name=row["full_name"] or "",
                address=row["address"] or "",
                address_plain=row["address_plain"] or "",
                region=row["region"] or "",
                subject_code=row["subject_code"] or "",
                subject_name=row["subject_name"] or "",
                leadership=row["leadership"] or "",
                website=row["website"] or "",
                registered_on=row["registered_on"] or "",
                activity=row["activity"] or "",
                ownership=row["ownership"] or "",
                lat=None if lat is None else float(lat),
                lon=None if lon is None else float(lon),
                coord_note=row["coord_note"] or "",
            )
        )
    return schools


def load_school_bundle(conn: sqlite3.Connection) -> tuple[list[Org], dict[str, School]]:
    try:
        schools = load_schools(conn)
    except sqlite3.OperationalError:
        return [], {}
    return [_org(item) for item in schools], {item.row_id: item for item in schools}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Импорт реестра школ в SQLite")
    parser.add_argument("path", nargs="?", help="xlsx, csv или sqlite. Без пути берётся файл из data/raw")
    args = parser.parse_args(argv)
    from agrokontur.storage.db import connect, init_db

    conn = connect()
    init_db(conn)
    if args.path:
        report = import_schools(conn, Path(args.path))
    else:
        report = sync_schools(conn, force=True)
    if report is None:
        raise SystemExit(
            "Файл школ не найден. Положите xlsx, csv или sqlite в data/raw: в имени должно быть «schools» или «школ»."
        )
    print(report.text)


if __name__ == "__main__":
    main()
