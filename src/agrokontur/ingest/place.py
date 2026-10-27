"""Субъект строки берётся из справочника контуров. Неизвестное имя не угадывается."""

from __future__ import annotations

import sqlite3

from agrokontur.domain.models import Org
from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog
from agrokontur.ingest.publish import classify
from agrokontur.storage.db import load_orgs

# Каталог сегментов в этой версии пуст, поэтому любое значение остаётся без класса.
UNCLASSIFIED = "не классифицировано"


def attach_contours(orgs: list[Org], book: Catalog) -> list[str]:
    notes: list[str] = []
    for org in orgs:
        org.segment = UNCLASSIFIED
        subject = book.match_subject(org.subject_name)
        if subject is None or subject.geom is None:
            org.subject_code = ""
            notes.append(f"{org.name}: субъект не найден в справочнике, в срез территории не входит")
            if org.lat is not None and org.lon is not None and org.precision == "building":
                org.status = "on_map"
            continue
        org.subject_code = subject.code
        org.subject_name = subject.name
        settlement_geom = None
        if org.settlement:
            for item in book.settlements_of(subject.code):
                if fold(item.name) == fold(org.settlement):
                    org.settlement_code = item.code
                    settlement_geom = item.geom
                    if item.geom is None:
                        notes.append(f"{org.name}: у населённого пункта нет полигона")
                    break
        org.status = classify(org, subject.geom, settlement_geom)
    return notes


def refresh_status(conn: sqlite3.Connection, version_id: int, row_id: str, book: Catalog) -> None:
    """После ручной точки статус считается заново. Центр города здесь не появляется."""

    orgs, _financials = load_orgs(conn, version_id)
    org = next((item for item in orgs if item.row_id == row_id), None)
    if org is None:
        return
    subject = book.by_code(org.subject_code) if org.subject_code else None
    settlement = book.by_code(org.settlement_code) if org.settlement_code else None
    org.status = classify(
        org,
        subject.geom if subject else None,
        settlement.geom if settlement else None,
    )
    conn.execute(
        """
        UPDATE org
        SET status=?, lat=?, lon=?, precision=?, coord_source=?
        WHERE version_id=? AND row_id=?
        """,
        (org.status, org.lat, org.lon, org.precision, org.coord_source, version_id, row_id),
    )
    conn.commit()
