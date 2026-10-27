"""ПР-26, ПМ-15, ПМ-17. Публикация переключает текущую версию только после записи новой."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from agrokontur.domain.house import has_house_number
from agrokontur.domain.models import MoneyCell, Org
from agrokontur.domain.status import choose_status
from agrokontur.domain.territory import point_in_row_contour
from agrokontur.journal.log import write_event
from agrokontur.storage.db import load_company_attrs, load_metric_defs, load_orgs, save_rows

# Центр города этой командой не подставляется: координата появляется только если она уже была.
CITY_CENTER = None


class PublishError(Exception):
    def __init__(self, message: str, pending: list[str] | None = None):
        super().__init__(message)
        self.pending = pending or []


def create_draft(
    conn: sqlite3.Connection,
    source_note: str,
    factor: int,
    show_revenue: bool,
    show_profit: bool,
    show_headcount: bool,
) -> int:
    if factor not in (1, 1000):
        raise PublishError("единица файла — рубли или тысячи рублей")
    cursor = conn.execute(
        """
        INSERT INTO version (state, is_current, money_unit_factor, source_note, show_revenue, show_profit, show_headcount)
        VALUES ('draft', 0, ?, ?, ?, ?, ?)
        """,
        (factor, source_note, int(show_revenue), int(show_profit), int(show_headcount)),
    )
    conn.commit()
    return int(cursor.lastrowid)


def classify(org: Org, subject_geom, settlement_geom) -> str:
    issues: list[str] = []
    if org.exclude_reason:
        issues.append("excluded")
    has_point = org.lat is not None and org.lon is not None and org.precision == "building"
    # Номер дома нужен, когда точки ещё нет. Координата из файла уже ставит компанию на карту.
    if not has_house_number(org.address) and not has_point:
        issues.append("no_house_number")
    if not has_point:
        issues.append("no_building")
    else:
        relation = point_in_row_contour(org.lat, org.lon, subject_geom, settlement_geom)
        if relation != "inside":
            issues.append("contour_conflict")
    if not any(item in issues for item in ("excluded", "no_house_number", "no_building", "contour_conflict")):
        issues.append("on_map")
    return choose_status(issues)


def decisions_of(conn: sqlite3.Connection, version_id: int) -> dict[str, sqlite3.Row]:
    return {
        row["row_id"]: row
        for row in conn.execute("SELECT * FROM queue_decision WHERE version_id=?", (version_id,))
    }


def set_decision(
    conn: sqlite3.Connection,
    version_id: int,
    row_id: str,
    decision: str,
    reason: str = "",
    login: str = "",
    lat: float | None = None,
    lon: float | None = None,
) -> None:
    if decision not in {"ready", "leave", "exclude", "confirm_sign"}:
        raise PublishError("неизвестное решение")
    if decision == "exclude" and not reason.strip():
        raise PublishError("причина исключения обязательна")
    if decision == "confirm_sign":
        conn.execute(
            "UPDATE org SET revenue_sign_confirmed=1 WHERE version_id=? AND row_id=?",
            (version_id, row_id),
        )
        conn.commit()
        return
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO queue_decision (version_id, row_id, decision, reason, login, decided_at)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT(version_id, row_id) DO UPDATE SET
            decision=excluded.decision, reason=excluded.reason, login=excluded.login, decided_at=excluded.decided_at
        """,
        (version_id, row_id, decision, reason.strip(), login, now),
    )
    if decision == "exclude":
        conn.execute(
            "UPDATE org SET exclude_reason=?, status='excluded' WHERE version_id=? AND row_id=?",
            (reason.strip(), version_id, row_id),
        )
        write_event(conn, login, "exclude", version_id, row_id, "исключена")
    elif decision == "confirm_sign":
        conn.execute(
            "UPDATE org SET revenue_sign_confirmed=1 WHERE version_id=? AND row_id=?",
            (version_id, row_id),
        )
    elif lat is not None and lon is not None and decision == "ready":
        # Ручная точка важнее ответа сервиса. Источник manual, точность «здание».
        conn.execute(
            """
            UPDATE org SET lat=?, lon=?, precision='building', coord_source='manual'
            WHERE version_id=? AND row_id=?
            """,
            (lat, lon, version_id, row_id),
        )
    conn.commit()


def _apply_decisions(orgs: list[Org], decisions: dict[str, sqlite3.Row]) -> list[str]:
    pending: list[str] = []
    for org in orgs:
        decision = decisions.get(org.row_id)
        if decision is None:
            pending.append(org.name)
            continue
        kind = decision["decision"]
        if kind == "exclude":
            org.status = "excluded"
            org.exclude_reason = decision["reason"] or ""
        elif kind == "leave" and org.status == "on_map":
            # Явно оставлена без метки: готовая точка не публикуется меткой.
            org.status = "no_building"
    return pending


def publish(
    conn: sqlite3.Connection,
    version_id: int,
    login: str,
    *,
    before_switch=None,
) -> None:
    row = conn.execute("SELECT * FROM version WHERE id=?", (version_id,)).fetchone()
    if row is None or row["state"] != "draft":
        raise PublishError("публиковать можно только черновик")
    orgs, financials = load_orgs(conn, version_id)
    metrics = load_metric_defs(conn, version_id)
    attrs = load_company_attrs(conn, version_id)
    pending = _apply_decisions(orgs, decisions_of(conn, version_id))
    if pending:
        raise PublishError("публикация недоступна: есть строки без решения", pending)
    try:
        conn.execute("BEGIN")
        save_rows(conn, version_id, orgs, financials, metrics, attrs)
        published_at = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE version SET state='published', published_at=?, is_current=0 WHERE id=?",
            (published_at, version_id),
        )
        if before_switch is not None:
            before_switch()
        conn.execute(
            "UPDATE version SET is_current=0, state='retired' WHERE is_current=1 AND id<>?",
            (version_id,),
        )
        conn.execute("UPDATE version SET is_current=1 WHERE id=?", (version_id,))
        write_event(conn, login, "publish", version_id, result="опубликована")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def publish_without_new_geocoding(conn: sqlite3.Connection, version_id: int, login: str) -> list[str]:
    """Уже подтверждённые точки публикуются. Новым адресам центр города не назначается."""

    orgs, _financials = load_orgs(conn, version_id)
    named: list[str] = []
    known = decisions_of(conn, version_id)
    for org in orgs:
        if org.row_id in known:
            continue
        ready = (
            org.lat is not None
            and org.lon is not None
            and org.precision == "building"
            and org.coord_source in {"manual", "file_verified"}
            and has_house_number(org.address)
            and org.status == "on_map"
        )
        if ready:
            set_decision(conn, version_id, org.row_id, "ready", login=login)
        else:
            # Координату не выдумываем. CITY_CENTER остаётся пустым нарочно.
            assert CITY_CENTER is None
            set_decision(conn, version_id, org.row_id, "leave", login=login)
            named.append(org.name)
    publish(conn, version_id, login)
    return named


def rollback(conn: sqlite3.Connection, version_id: int, login: str) -> None:
    row = conn.execute("SELECT * FROM version WHERE id=?", (version_id,)).fetchone()
    if row is None or row["state"] not in {"published", "retired"}:
        raise PublishError("откатывать можно только уже опубликованную версию")
    try:
        conn.execute("BEGIN")
        conn.execute("UPDATE version SET is_current=0, state='retired' WHERE is_current=1")
        conn.execute(
            "UPDATE version SET is_current=1, state='published' WHERE id=?",
            (version_id,),
        )
        write_event(conn, login, "rollback", version_id, result="снова рабочая")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def publish_known_points(conn: sqlite3.Connection, version_id: int, login: str) -> list[str]:
    """Точки, которые уже подтверждены в файле. Новым адресам координата не назначается."""

    return publish_without_new_geocoding(conn, version_id, login)


def delete_draft(conn: sqlite3.Connection, version_id: int) -> None:
    row = conn.execute("SELECT state FROM version WHERE id=?", (version_id,)).fetchone()
    if row is None:
        return
    if row["state"] != "draft":
        raise PublishError("опубликованную версию удалять нельзя")
    for table in ("org", "financial", "coordinate", "queue_decision", "org_issue", "metric_def", "company_attr"):
        conn.execute(f"DELETE FROM {table} WHERE version_id=?", (version_id,))
    conn.execute("DELETE FROM version WHERE id=?", (version_id,))
    conn.commit()
