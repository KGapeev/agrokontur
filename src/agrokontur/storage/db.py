"""SQLite, журнал WAL. Черновик и опубликованная версия — одна схема."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from agrokontur.config import db_path
from agrokontur.domain.models import CompanyAttr, MetricDef, MoneyCell, Org

SCHEMA = """
CREATE TABLE IF NOT EXISTS version (
    id INTEGER PRIMARY KEY,
    published_at TEXT,
    state TEXT NOT NULL,
    is_current INTEGER NOT NULL DEFAULT 0,
    money_unit_factor INTEGER NOT NULL,
    source_note TEXT,
    show_revenue INTEGER NOT NULL DEFAULT 0,
    show_profit INTEGER NOT NULL DEFAULT 0,
    show_headcount INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS org (
    version_id INTEGER NOT NULL,
    row_id TEXT NOT NULL,
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    short_name TEXT,
    inn TEXT,
    ogrn TEXT,
    address TEXT NOT NULL,
    subject_code TEXT,
    subject_name TEXT,
    municipal_code TEXT,
    municipal_name TEXT,
    settlement TEXT,
    settlement_code TEXT,
    status TEXT NOT NULL,
    kind TEXT,
    is_branch INTEGER NOT NULL DEFAULT 0,
    parent_row_id TEXT,
    founder TEXT,
    ownership TEXT,
    org_status TEXT,
    website TEXT,
    phone TEXT,
    segment TEXT,
    okved TEXT,
    accepted_without_inn INTEGER NOT NULL DEFAULT 0,
    revenue_sign_confirmed INTEGER NOT NULL DEFAULT 0,
    lat REAL,
    lon REAL,
    precision TEXT,
    coord_source TEXT,
    exclude_reason TEXT,
    PRIMARY KEY (version_id, row_id)
);
CREATE TABLE IF NOT EXISTS org_issue (
    version_id INTEGER NOT NULL,
    row_id TEXT NOT NULL,
    issue TEXT NOT NULL,
    PRIMARY KEY (version_id, row_id, issue)
);
CREATE TABLE IF NOT EXISTS financial (
    id INTEGER PRIMARY KEY,
    version_id INTEGER NOT NULL,
    inn TEXT NOT NULL,
    indicator TEXT NOT NULL,
    year INTEGER NOT NULL,
    amount_rub REAL NOT NULL,
    conflict INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS coordinate (
    version_id INTEGER NOT NULL,
    row_id TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    precision TEXT NOT NULL,
    source TEXT NOT NULL,
    recorded_at TEXT,
    login TEXT,
    PRIMARY KEY (version_id, row_id)
);
CREATE TABLE IF NOT EXISTS queue_decision (
    version_id INTEGER NOT NULL,
    row_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT,
    login TEXT,
    decided_at TEXT,
    PRIMARY KEY (version_id, row_id)
);
CREATE TABLE IF NOT EXISTS app_user (
    login TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    disabled_at TEXT
);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY,
    at_utc TEXT NOT NULL,
    login TEXT,
    event_type TEXT NOT NULL,
    version_id INTEGER,
    row_id TEXT,
    result TEXT
);
CREATE TABLE IF NOT EXISTS auth_guard (
    login TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    window_start TEXT
);
CREATE TABLE IF NOT EXISTS setting (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS metric_def (
    version_id INTEGER NOT NULL,
    code TEXT NOT NULL,
    title_ru TEXT NOT NULL,
    unit TEXT NOT NULL,
    additive INTEGER NOT NULL,
    ord INTEGER NOT NULL,
    PRIMARY KEY (version_id, code)
);
CREATE TABLE IF NOT EXISTS company_attr (
    version_id INTEGER NOT NULL,
    row_id TEXT NOT NULL,
    ord INTEGER NOT NULL,
    title TEXT NOT NULL,
    value TEXT,
    PRIMARY KEY (version_id, row_id, title)
);
CREATE INDEX IF NOT EXISTS ix_financial_vi ON financial(version_id, indicator, year);
CREATE TABLE IF NOT EXISTS population (
    oktmo TEXT NOT NULL,
    name TEXT NOT NULL,
    region TEXT NOT NULL,
    population INTEGER NOT NULL,
    PRIMARY KEY (oktmo, name, region)
);
CREATE TABLE IF NOT EXISTS school (
    row_id TEXT PRIMARY KEY,
    reg_number TEXT,
    row_no TEXT,
    name TEXT NOT NULL,
    short_name TEXT,
    full_name TEXT,
    address TEXT,
    address_plain TEXT,
    region TEXT,
    subject_code TEXT,
    subject_name TEXT,
    leadership TEXT,
    website TEXT,
    registered_on TEXT,
    activity TEXT,
    ownership TEXT,
    lat REAL,
    lon REAL,
    coord_note TEXT
);
CREATE TABLE IF NOT EXISTS school_import (
    id INTEGER PRIMARY KEY,
    imported_at TEXT NOT NULL,
    source_name TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    without_coordinates INTEGER NOT NULL,
    note TEXT NOT NULL
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(auth_guard)")}
    if "window_start" not in columns:
        conn.execute("ALTER TABLE auth_guard ADD COLUMN window_start TEXT")
    org_columns = {row[1] for row in conn.execute("PRAGMA table_info(org)")}
    if "municipal_code" not in org_columns:
        conn.execute("ALTER TABLE org ADD COLUMN municipal_code TEXT")
    if "municipal_name" not in org_columns:
        conn.execute("ALTER TABLE org ADD COLUMN municipal_name TEXT")
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS journal_no_rewrite
        BEFORE UPDATE ON journal
        BEGIN
            SELECT RAISE(ABORT, 'журнал только для добавления');
        END
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS journal_no_remove
        BEFORE DELETE ON journal
        BEGIN
            SELECT RAISE(ABORT, 'журнал только для добавления');
        END
        """
    )
    conn.commit()


def _org_from_row(row: sqlite3.Row) -> Org:
    return Org(
        row_id=row["row_id"],
        type=row["type"],
        name=row["name"],
        address=row["address"],
        status=row["status"],
        subject_code=row["subject_code"] or "",
        subject_name=row["subject_name"] or "",
        municipal_code=row["municipal_code"] or "",
        municipal_name=row["municipal_name"] or "",
        inn=row["inn"],
        short_name=row["short_name"] or "",
        settlement=row["settlement"] or "",
        settlement_code=row["settlement_code"] or "",
        kind=row["kind"] or "",
        is_branch=bool(row["is_branch"]),
        parent_row_id=row["parent_row_id"] or "",
        founder=row["founder"] or "",
        ownership=row["ownership"] or "",
        org_status=row["org_status"] or "",
        website=row["website"] or "",
        phone=row["phone"] or "",
        segment=row["segment"] or "",
        okved=row["okved"] or "",
        ogrn=row["ogrn"] or "",
        accepted_without_inn=bool(row["accepted_without_inn"]),
        revenue_sign_confirmed=bool(row["revenue_sign_confirmed"]),
        lat=row["lat"],
        lon=row["lon"],
        precision=row["precision"] or "",
        coord_source=row["coord_source"] or "",
        exclude_reason=row["exclude_reason"] or "",
    )


def load_orgs(conn: sqlite3.Connection, version_id: int) -> tuple[list[Org], list[MoneyCell]]:
    orgs = [
        _org_from_row(row)
        for row in conn.execute("SELECT * FROM org WHERE version_id=? ORDER BY row_id", (version_id,))
    ]
    cells = [
        MoneyCell(row["inn"], row["indicator"], row["year"], row["amount_rub"])
        for row in conn.execute("SELECT inn, indicator, year, amount_rub FROM financial WHERE version_id=?", (version_id,))
    ]
    return orgs, cells


def load_metric_defs(conn: sqlite3.Connection, version_id: int) -> list[MetricDef]:
    return [
        MetricDef(row["code"], row["title_ru"], row["unit"], bool(row["additive"]), int(row["ord"]))
        for row in conn.execute(
            "SELECT code, title_ru, unit, additive, ord FROM metric_def WHERE version_id=? ORDER BY ord, code",
            (version_id,),
        )
    ]


def load_company_attrs(conn: sqlite3.Connection, version_id: int) -> list[CompanyAttr]:
    return [
        CompanyAttr(row["row_id"], int(row["ord"]), row["title"], row["value"] or "")
        for row in conn.execute(
            "SELECT row_id, ord, title, value FROM company_attr WHERE version_id=? ORDER BY row_id, ord, title",
            (version_id,),
        )
    ]


def read_attr_index(
    conn: sqlite3.Connection, version_id: int
) -> tuple[dict[str, dict[str, str]], list[str], frozenset[str]]:
    """Словарь атрибутов без сборки CompanyAttr на каждую ячейку."""

    by_row: dict[str, dict[str, str]] = {}
    titles: list[str] = []
    seen: set[str] = set()
    sample: set[str] = set()
    rows = conn.execute(
        """
        SELECT row_id, ord, title, value
        FROM company_attr WHERE version_id=? ORDER BY ord, title
        """,
        (int(version_id),),
    )
    for row_id, _ord, title, value in rows:
        if not title:
            continue
        text = (value or "").strip()
        if text.lower() in {"none", "nan"}:
            text = ""
        by_row.setdefault(row_id, {})[title] = text
        if title not in seen:
            seen.add(title)
            titles.append(title)
        if title == "Выборка" and text.casefold() == "да":
            sample.add(row_id)
    return by_row, titles, frozenset(sample)


def version_stamp(conn: sqlite3.Connection, version_id: int) -> str:
    """Меняется, когда версию перезаписали: дата публикации, число строк, последний id показателя."""

    row = conn.execute(
        """
        SELECT
            (SELECT published_at FROM version WHERE id = ?),
            (SELECT COUNT(*) FROM company_attr WHERE version_id = ?),
            (SELECT COUNT(*) FROM org WHERE version_id = ?),
            (SELECT COUNT(*) FROM metric_def WHERE version_id = ?),
            (SELECT MAX(id) FROM financial WHERE version_id = ?)
        """,
        (version_id, version_id, version_id, version_id, version_id),
    ).fetchone()
    return "|".join("" if item is None else str(item) for item in row)


def apply_sample_flags(orgs: list[Org], attrs: list[CompanyAttr]) -> None:
    """Метка выборки живёт в company_attr, чтобы таблицу org не расширять."""

    flags = {item.row_id: item.value == "да" for item in attrs if item.title == "Выборка"}
    for org in orgs:
        if org.row_id in flags:
            org.in_sample = flags[org.row_id]


def save_rows(
    conn: sqlite3.Connection,
    version_id: int,
    orgs: list[Org],
    financials: list[MoneyCell],
    metrics: list[MetricDef] | None = None,
    attrs: list[CompanyAttr] | None = None,
) -> None:
    conn.execute("DELETE FROM org WHERE version_id=?", (version_id,))
    conn.execute("DELETE FROM financial WHERE version_id=?", (version_id,))
    conn.execute("DELETE FROM coordinate WHERE version_id=?", (version_id,))
    # None — не трогать уже записанные метрики и атрибуты. Пустой список по-прежнему очищает.
    if metrics is not None:
        conn.execute("DELETE FROM metric_def WHERE version_id=?", (version_id,))
    if attrs is not None:
        conn.execute("DELETE FROM company_attr WHERE version_id=?", (version_id,))
    conn.executemany(
        """
        INSERT INTO org (
            version_id, row_id, type, name, short_name, inn, ogrn, address, subject_code, subject_name,
            municipal_code, municipal_name,
            settlement, settlement_code, status, kind, is_branch, parent_row_id, founder, ownership,
            org_status, website, phone, segment, okved, accepted_without_inn, revenue_sign_confirmed,
            lat, lon, precision, coord_source, exclude_reason
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (
                version_id,
                org.row_id,
                org.type,
                org.name,
                org.short_name,
                org.inn,
                org.ogrn,
                org.address,
                org.subject_code,
                org.subject_name,
                org.municipal_code,
                org.municipal_name,
                org.settlement,
                org.settlement_code,
                org.status,
                org.kind,
                int(org.is_branch),
                org.parent_row_id,
                org.founder,
                org.ownership,
                org.org_status,
                org.website,
                org.phone,
                org.segment,
                org.okved,
                int(org.accepted_without_inn),
                int(org.revenue_sign_confirmed),
                org.lat,
                org.lon,
                org.precision,
                org.coord_source,
                org.exclude_reason,
            )
            for org in orgs
        ],
    )
    conn.executemany(
        "INSERT INTO financial (version_id, inn, indicator, year, amount_rub, conflict) VALUES (?,?,?,?,?,0)",
        [(version_id, cell.inn, cell.indicator, cell.year, cell.amount) for cell in financials],
    )
    conn.executemany(
        """
        INSERT INTO coordinate (version_id, row_id, lat, lon, precision, source, login)
        VALUES (?,?,?,?,?,?,?)
        """,
        [
            (version_id, org.row_id, org.lat, org.lon, org.precision, org.coord_source, "")
            for org in orgs
            if org.lat is not None and org.lon is not None
        ],
    )
    if metrics:
        conn.executemany(
            """
            INSERT INTO metric_def (version_id, code, title_ru, unit, additive, ord)
            VALUES (?,?,?,?,?,?)
            """,
            [(version_id, item.code, item.title_ru, item.unit, int(item.additive), item.ord) for item in metrics],
        )
    if attrs:
        conn.executemany(
            """
            INSERT INTO company_attr (version_id, row_id, ord, title, value)
            VALUES (?,?,?,?,?)
            """,
            [(version_id, item.row_id, item.ord, item.title, item.value) for item in attrs],
        )


def current_version(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM version WHERE is_current=1").fetchone()
