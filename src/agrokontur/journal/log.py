"""ФН-22. В журнал не попадают суммы, текст файла и содержимое выгрузки."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def write_event(
    conn: sqlite3.Connection,
    login: str | None,
    event_type: str,
    version_id: int | None = None,
    row_id: str | None = None,
    result: str = "",
) -> None:
    conn.execute(
        "INSERT INTO journal (at_utc, login, event_type, version_id, row_id, result) VALUES (?,?,?,?,?,?)",
        (datetime.now(timezone.utc).isoformat(), (login or "")[:64], event_type, version_id, row_id, result),
    )


def upload_rejection_result(reason: str) -> str:
    """Отказ из-за столбца руководства. В журнал не попадают имена столбцов и текст файла."""

    if "физического лица" in (reason or ""):
        return "столбец руководства"
    return ""


def list_events(conn: sqlite3.Connection, limit: int = 200) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT at_utc, login, event_type, version_id, row_id, result
            FROM journal ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        )
    )
