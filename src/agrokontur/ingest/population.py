"""Таблица населения в SQLite. Экран xlsx и csv не открывает: только эту таблицу."""

from __future__ import annotations

import csv
import hashlib
import sqlite3
from pathlib import Path

from agrokontur.ingest.registry_files import raw_dir

_KEEP_TYPES = {
    "муниципальный район",
    "городской округ",
    "муниципальный округ",
    "городское муниципальное образование",
}


def population_candidates() -> list[Path]:
    folder = raw_dir()
    if not folder.is_dir():
        return []
    found: list[Path] = []
    for path in sorted(folder.iterdir()):
        if not path.is_file():
            continue
        name = path.name.casefold()
        if path.suffix.casefold() not in {".csv", ".xlsx", ".db", ".sqlite"}:
            continue
        if any(token in name for token in ("naselen", "population", "bul_mo", "населен")):
            found.append(path)

    def rank(path: Path) -> tuple[int, str]:
        # Бюллетень Росстата важнее заранее нарезанного csv.
        if "bul_mo" in path.name.casefold() and path.suffix.casefold() in {".db", ".sqlite"}:
            return (0, path.name)
        return (1, path.name)

    return sorted(found, key=rank)


def sync_population(conn: sqlite3.Connection) -> int:
    """Кладёт численность в таблицу population. Повтор с тем же файлом строки не переписывает."""

    path = next(iter(population_candidates()), None)
    if path is None:
        return int(conn.execute("SELECT COUNT(*) AS n FROM population").fetchone()["n"])
    stamp = hashlib.sha256(path.read_bytes()).hexdigest()
    saved = conn.execute("SELECT value FROM setting WHERE key='population_file'").fetchone()
    if saved is not None and saved["value"] == stamp:
        return int(conn.execute("SELECT COUNT(*) AS n FROM population").fetchone()["n"])
    rows = read_population_file(path)
    conn.execute("DELETE FROM population")
    conn.executemany(
        "INSERT INTO population (oktmo, name, region, population) VALUES (?,?,?,?)",
        rows,
    )
    conn.execute(
        """
        INSERT INTO setting (key, value) VALUES ('population_file', ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """,
        (stamp,),
    )
    conn.commit()
    return len(rows)


def read_population_file(path: Path) -> list[tuple[str, str, str, int]]:
    suffix = path.suffix.casefold()
    if suffix == ".csv":
        return _from_csv(path)
    if suffix in {".db", ".sqlite"}:
        return _from_sqlite(path)
    if suffix == ".xlsx":
        return _from_xlsx(path)
    return []


def _from_csv(path: Path) -> list[tuple[str, str, str, int]]:
    rows: list[tuple[str, str, str, int]] = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for raw in reader:
            item = _row(raw)
            if item is not None:
                rows.append(item)
    return rows


def _from_xlsx(path: Path) -> list[tuple[str, str, str, int]]:
    import pandas as pd

    frame = pd.read_excel(path, dtype=str)
    rows: list[tuple[str, str, str, int]] = []
    for record in frame.to_dict(orient="records"):
        item = _row({str(key): value for key, value in record.items()})
        if item is not None:
            rows.append(item)
    return rows


def _from_sqlite(path: Path) -> list[tuple[str, str, str, int]]:
    source = sqlite3.connect(path)
    source.row_factory = sqlite3.Row
    tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "territory_population" not in tables:
        source.close()
        return []
    found: list[tuple[str, str, str, int]] = []
    query = """
        SELECT code, name_clean, d_subject_name, pop_total, d_muni_type
        FROM territory_population
        WHERE d_level = 'municipality' AND pop_total IS NOT NULL
    """
    for row in source.execute(query):
        kind = (row["d_muni_type"] or "").strip().casefold()
        name = (row["name_clean"] or "").strip()
        if not _keep_kind(kind, name) or _aggregate_name(name):
            continue
        population = _int(row["pop_total"])
        if population is None or not name or not row["d_subject_name"]:
            continue
        found.append(((row["code"] or "").replace(" ", ""), name, row["d_subject_name"], population))
    source.close()
    return found


def _aggregate_name(name: str) -> bool:
    folded = name.casefold().replace("ё", "е")
    return any(
        phrase in folded
        for phrase in (
            "область",
            "край",
            "республика",
            "автономный округ",
            "автономная область",
            "федерального значения",
            "российская федерация",
        )
    )


def _keep_kind(kind: str, name: str) -> bool:
    if kind in _KEEP_TYPES:
        return True
    if kind:
        return False
    folded = name.casefold()
    return any(token in folded for token in ("округ", "район", "муниципальное образование город", "город "))


def _row(raw: dict) -> tuple[str, str, str, int] | None:
    lowered = {str(key).strip().casefold(): value for key, value in raw.items()}
    oktmo = _text(lowered.get("oktmo") or lowered.get("code") or lowered.get("октмо"))
    name = _text(lowered.get("name") or lowered.get("municipality") or lowered.get("название"))
    region = _text(lowered.get("region") or lowered.get("subject") or lowered.get("регион"))
    population = _int(lowered.get("population") or lowered.get("pop_total") or lowered.get("численность"))
    kind = _text(lowered.get("muni_type") or lowered.get("type") or "")
    if kind and not _keep_kind(kind.casefold(), name):
        return None
    if _aggregate_name(name):
        return None
    if not name or not region or population is None:
        return None
    return oktmo, name, region, population


def _text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none"}:
        return ""
    return text


def _int(value: object) -> int | None:
    text = _text(value).replace(" ", "").replace("\xa0", "").replace(",", ".")
    if not text:
        return None
    try:
        return int(round(float(text)))
    except ValueError:
        return None


def load_population(conn: sqlite3.Connection) -> list[tuple[str, str, str, int]]:
    return [
        (row["oktmo"], row["name"], row["region"], int(row["population"]))
        for row in conn.execute("SELECT oktmo, name, region, population FROM population ORDER BY region, name")
    ]
