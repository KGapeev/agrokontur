"""Импорт вымышленного реестра школ. Боевой файл в data/raw для этого не нужен."""

import sqlite3
from pathlib import Path

import pandas as pd

from agrokontur.domain.schools import card_lines
from agrokontur.ingest.schools import (
    import_schools,
    load_school_bundle,
    parse_school_coordinate,
    school_candidates,
    sync_schools,
)
from agrokontur.storage.db import connect, init_db

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "schools_sample.csv"


def test_coordinate_orders_and_decimals():
    direct = parse_school_coordinate("55.751244, 37.618423")
    assert direct.note == "" and round(direct.lat, 2) == 55.75
    comma = parse_school_coordinate("55,76 37,64")
    assert comma.note == "" and round(comma.lat, 2) == 55.76 and round(comma.lon, 2) == 37.64
    swapped = parse_school_coordinate("37.62, 55.74")
    assert swapped.note == "swapped"
    assert round(swapped.lat, 2) == 55.74 and round(swapped.lon, 2) == 37.62
    assert parse_school_coordinate("").note == "empty"
    assert parse_school_coordinate("не карта").note == "unparsed"
    assert parse_school_coordinate("10.0, 10.0").note == "outside"


def test_fixture_import_accepts_dedupes_and_counts(tmp_path):
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    assert school_candidates(tmp_path) == []
    assert sync_schools(conn, tmp_path) is None
    assert load_school_bundle(conn) == ([], {})

    report = import_schools(conn, FIXTURE)
    assert report.accepted == 5
    assert report.rejected == 2
    assert report.without_coordinates == 2
    assert report.swapped == 1
    assert "повтор" in report.text
    orgs, cards = load_school_bundle(conn)
    assert len(orgs) == 5
    assert {org.type for org in orgs} == {"school"}
    by_reg = {org.ogrn: org for org in orgs}
    assert "ВЫМ-001" in by_reg and by_reg["ВЫМ-001"].status == "on_map"
    assert by_reg["ВЫМ-003"].lat is not None and by_reg["ВЫМ-003"].lat > 50
    assert by_reg["ВЫМ-004"].lat is None and by_reg["ВЫМ-004"].status != "on_map"
    lines = dict(card_lines(cards[by_reg["ВЫМ-001"].row_id]))
    assert lines["Регистрационный номер"] == "ВЫМ-001"
    assert lines["Руководство"] == "И. И. Вымышленный"
    assert "Полевая" in lines["Краткое наименование"]
    stored = conn.execute("SELECT accepted, rejected, without_coordinates FROM school_import").fetchone()
    assert tuple(stored) == (5, 2, 2)


def test_xlsx_and_sqlite_use_the_same_headers(tmp_path):
    frame = pd.read_csv(FIXTURE, sep=";", dtype=str)
    xlsx = tmp_path / "schools_vymysel.xlsx"
    frame.to_excel(xlsx, index=False)
    db = tmp_path / "schools_vymysel.sqlite"
    raw = sqlite3.connect(db)
    frame.to_sql("school", raw, index=False)
    raw.close()
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    from_xlsx = import_schools(conn, xlsx)
    assert from_xlsx.accepted == 5 and from_xlsx.rejected == 2
    from_db = import_schools(conn, db)
    assert (from_db.accepted, from_db.rejected, from_db.without_coordinates) == (5, 2, 2)


def test_header_spaces_and_case_still_map(tmp_path):
    path = tmp_path / "schools.csv"
    path.write_text(
        "  НАИМЕНОВАНИЕ  ; Регистрационный   номер ;КООРДИНАТЫ\n"
        "Вымышленная школа «Запятая»;вым-010;44,95, 34,10\n",
        encoding="utf-8",
    )
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    report = import_schools(conn, path)
    assert report.accepted == 1 and report.rejected == 0 and report.without_coordinates == 0
    orgs, _cards = load_school_bundle(conn)
    assert orgs[0].subject_name == "Республика Крым"
    assert orgs[0].lat is not None and orgs[0].lat < 50
