"""Импорт вымышленного реестра школ. Боевой файл в data/raw для этого не нужен."""

import sqlite3
from pathlib import Path

import pandas as pd

from agrokontur.domain.schools import card_lines
from agrokontur.domain.status import marker_label
from agrokontur.ingest.schools import (
    import_schools,
    load_school_bundle,
    parse_school_coordinate,
    school_candidates,
    school_import_warning,
    schools_source_missing,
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
    by_reg = {cards[org.row_id].reg_number: org for org in orgs}
    assert "ВЫМ-001" in by_reg and by_reg["ВЫМ-001"].status == "on_map"
    assert by_reg["ВЫМ-003"].lat is not None and by_reg["ВЫМ-003"].lat > 50
    assert by_reg["ВЫМ-004"].lat is None and by_reg["ВЫМ-004"].status != "on_map"
    lines = dict(card_lines(cards[by_reg["ВЫМ-001"].row_id]))
    assert lines["Регистрационный номер"] == "ВЫМ-001"
    assert "Руководство" not in lines
    assert cards[by_reg["ВЫМ-001"].row_id].leadership == ""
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


def test_bad_file_does_not_wipe_schools_and_cp1251_is_read(tmp_path):
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    import_schools(conn, FIXTURE)
    assert len(load_school_bundle(conn)[0]) == 5
    empty = tmp_path / "schools_empty.csv"
    empty.write_bytes(b"")
    refused = import_schools(conn, empty)
    assert "файл пустой" in refused.text or "прежний реестр" in refused.text
    assert len(load_school_bundle(conn)[0]) == 5
    header_only = tmp_path / "schools_header.csv"
    header_only.write_text("Наименование;Регион\n", encoding="utf-8")
    refused = import_schools(conn, header_only)
    assert len(load_school_bundle(conn)[0]) == 5
    coded = tmp_path / "schools_cp1251.csv"
    coded.write_bytes("Наименование;Координаты;Регион\nВымышленная школа «Ять»;55.75 37.61;Москва\n".encode("cp1251"))
    report = import_schools(conn, coded)
    assert report.accepted == 1
    quoted = tmp_path / "schools_comma.csv"
    quoted.write_text(
        'Наименование,Координаты,Регион\n"Вымышленная, школа","55.75, 37.61",Москва\n',
        encoding="utf-8",
    )
    report = import_schools(conn, quoted)
    assert report.accepted == 1 and report.rejected == 0
    broken = tmp_path / "schools_broken.xlsx"
    broken.write_bytes(b"this is not a workbook")
    from agrokontur.ingest.schools import sync_schools

    safe = sync_schools(conn, tmp_path)
    assert safe is not None
    assert "не прочитан" in safe.text or safe.accepted == 0


def test_swapped_kazan_and_missing_region_are_recorded(tmp_path):
    parsed = parse_school_coordinate("49.12, 55.79")
    assert parsed.note == "swapped"
    assert parsed.lat is not None and parsed.lat > 54
    assert parsed.lon is not None and parsed.lon < 51
    path = tmp_path / "schools.csv"
    path.write_text(
        "Наименование;Координаты;Регион\nВымышленная школа без региона;55.75 37.62;\n",
        encoding="utf-8",
    )
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    report = import_schools(conn, path)
    assert report.accepted == 1
    assert any("регион пуст" in note for note in report.notes)
    orgs, _cards = load_school_bundle(conn)
    assert orgs[0].subject_name == "Москва"


def test_duplicate_without_registration_number_is_one_row(tmp_path):
    path = tmp_path / "schools.csv"
    path.write_text(
        "Наименование;Адрес (место нахождения);Регион\n"
        "Вымышленная школа А;г. Нигде, ул. Полевая, д. 1;Москва\n"
        "Вымышленная школа А;г. Нигде, ул. Полевая, д. 1;Москва\n",
        encoding="utf-8",
    )
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    report = import_schools(conn, path)
    assert report.accepted == 1
    assert report.rejected == 1


def test_removed_source_file_hides_the_layer(tmp_path):
    path = tmp_path / "schools.csv"
    path.write_text(
        "Наименование;Координаты;Регион\nВымышленная школа А;55.75 37.62;Москва\n",
        encoding="utf-8",
    )
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    import_schools(conn, path)
    assert load_school_bundle(conn)[0]
    path.unlink()
    assert load_school_bundle(conn) == ([], {})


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


def test_unquoted_coordinates_are_rejected_and_previous_schools_stay(tmp_path):
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    import_schools(conn, FIXTURE)
    assert len(load_school_bundle(conn)[0]) == 5
    shifted = tmp_path / "schools_shifted.csv"
    shifted.write_text(
        "Наименование,Координаты,Регион\n"
        "Вымышленная школа А,55.75, 37.61,Москва\n"
        "Вымышленная школа Б,55.76, 37.62,Москва\n",
        encoding="utf-8",
    )
    report = import_schools(conn, shifted)
    assert report.accepted == 0
    assert "число полей" in report.text
    names = {org.name for org in load_school_bundle(conn)[0]}
    assert names
    assert "55.75" not in names
    assert "Вымышленная школа А" not in names
    mixed = tmp_path / "schools_mixed.csv"
    mixed.write_text(
        "Наименование,Координаты,Регион\n"
        '"Вымышленная школа А","55.75, 37.61",Москва\n'
        "Вымышленная школа Б,55.76, 37.62,Москва\n",
        encoding="utf-8",
    )
    report = import_schools(conn, mixed)
    assert report.accepted == 1
    assert report.rejected == 1
    assert "число полей" in report.text
    kept = load_school_bundle(conn)[0]
    assert [org.name for org in kept] == ["Вымышленная школа А"]
    assert kept[0].lat is not None


def test_rejected_file_is_logged_once_and_rename_keeps_the_layer(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr("agrokontur.ingest.schools.raw_dir", lambda: raw)
    source = raw / "schools.csv"
    source.write_bytes(FIXTURE.read_bytes())
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    assert sync_schools(conn, raw) is not None
    source.write_text(
        "Наименование,Координаты,Регион\nВымышленная школа А,55.75, 37.61,Москва\n",
        encoding="utf-8",
    )
    refused = sync_schools(conn, raw)
    assert refused is not None and refused.accepted == 0
    assert "число полей" in school_import_warning(conn)
    logged = conn.execute("SELECT COUNT(*) FROM school_import").fetchone()[0]
    assert sync_schools(conn, raw) is None
    assert conn.execute("SELECT COUNT(*) FROM school_import").fetchone()[0] == logged
    assert len(load_school_bundle(conn)[0]) == 5
    source.write_bytes(FIXTURE.read_bytes())
    assert sync_schools(conn, raw) is not None
    source.rename(raw / "schools_2026.csv")
    assert schools_source_missing(conn) is False
    assert len(load_school_bundle(conn)[0]) == 5


def test_outside_russia_has_its_own_status_and_missing_contour_keeps_the_point(tmp_path, monkeypatch):
    path = tmp_path / "schools.csv"
    path.write_text(
        "Наименование;Координаты;Регион\nВымышленная школа вне;52.23, 21.01;Москва\n",
        encoding="utf-8",
    )
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    report = import_schools(conn, path)
    assert report.without_coordinates == 1
    org = load_school_bundle(conn)[0][0]
    assert org.lat is None
    assert org.precision == "вне границ РФ"
    assert marker_label(org) == "вне границ РФ"

    import warnings

    import agrokontur.ingest.schools as schools

    schools._contour_warned = False
    monkeypatch.setattr("agrokontur.config.gpkg_path", lambda: tmp_path / "missing.gpkg")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        parsed = parse_school_coordinate("55.75, 37.61")
    assert parsed.note == "unchecked"
    assert parsed.lat == 55.75 and parsed.lon == 37.61
    assert any("контур РФ не прочитан" in str(item.message) for item in caught)


def test_every_bad_row_is_counted_and_numbered_as_in_the_file(tmp_path):
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    shifted = tmp_path / "schools.csv"
    shifted.write_text(
        "Наименование,Координаты,Регион\n"
        "Вымышленная школа А,55.75, 37.61,Москва\n"
        "Вымышленная школа Б,55.76, 37.62,Москва\n",
        encoding="utf-8",
    )
    report = import_schools(conn, shifted)
    assert report.accepted == 0
    assert report.rejected == 2
    assert "строка 2:" in report.text
    assert "строка 3:" in report.text
    assert "отброшено 2" in report.text
    numbered = tmp_path / "schools_number.csv"
    numbered.write_text(
        "Наименование;Координаты;Регион\n55.75;37.61 37.62;Москва\nВымышленная школа Б;55.76 37.62;Москва\n",
        encoding="utf-8",
    )
    report = import_schools(conn, numbered)
    assert report.rejected == 1
    assert report.accepted == 1
    assert "строка 2:" in report.text
    assert "в наименовании число" in report.text


def test_rejection_warning_disappears_when_the_bad_file_is_removed(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr("agrokontur.ingest.schools.raw_dir", lambda: raw)
    path = raw / "schools.csv"
    path.write_text(
        "Наименование,Координаты,Регион\nВымышленная школа А,55.75, 37.61,Москва\n",
        encoding="utf-8",
    )
    conn = connect(tmp_path / "app.sqlite")
    init_db(conn)
    import_schools(conn, path)
    assert "число полей" in school_import_warning(conn)
    path.unlink()
    assert school_import_warning(conn) == ""
