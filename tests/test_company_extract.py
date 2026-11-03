"""Пункт 1 приёмки: основной файл, выборка, деньги и вузы. Без сети."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from agrokontur.domain.models import Filters, Selection
from agrokontur.domain.money import PART_CONFLICT, PART_COUNTED, PART_EMPTY, PART_REPEAT, aggregate
from agrokontur.domain.populations import populations
from agrokontur.geo.contours import catalog
from agrokontur.ingest.place import attach_contours
from agrokontur.ingest.reader import LoadOptions, read_table
from agrokontur.ingest.registry_files import (
    COMPANY_SQLITE,
    _companies,
    _rub_from_millions,
    company_source,
    load_registry,
    parse_coordinate_pair,
    registry_paths,
)
from agrokontur.domain.status import company_map_gap
from agrokontur.ingest.spark import (
    EmptyRegistry,
    _compare_2025,
    blocked_column,
    identifier_digits,
    load_companies,
    parse_number,
    sample_path_near,
)
from agrokontur.seed import _stamp, registry_stamp_paths, seed_real_registry
from agrokontur.storage.db import apply_sample_flags, connect, init_db, load_company_attrs, load_orgs
from agrokontur.ui.view import build_slice
from tests.support_sheets import SAMPLE_FILE, load_pair, write_sheet

ROOT = Path(__file__).resolve().parents[1]
FIO = "Тестов Тест Тестович"
OGRN = "1027700132195"
INN = "7700000010"


def _company(**extra):
    row = {
        "Наименование": "Ромашка",
        "Адрес (место нахождения)": "Москва, ул. Полевая, д. 1",
        "Регистрационный номер": OGRN,
        "Код налогоплательщика": INN,
    }
    row.update(extra)
    return row


def _blob(bundle) -> str:
    parts = list(bundle.notes)
    for org in bundle.orgs:
        parts.extend(
            [
                org.name,
                org.short_name,
                org.address,
                org.phone,
                org.website,
                org.okved,
                org.ogrn,
                org.inn or "",
                org.founder,
            ]
        )
    for attr in bundle.attrs:
        parts.append(attr.title)
        parts.append(attr.value)
    for cell in bundle.cells:
        parts.append(cell.inn)
        parts.append(cell.indicator)
    return "\n".join(parts)


def test_millions_to_rubles():
    assert _rub_from_millions("1,5") == 1_500_000.0
    assert _rub_from_millions("0,0000005") == 1.0
    assert _rub_from_millions("") is None
    assert _rub_from_millions("abc") is None
    assert parse_number("1,234.5") == Decimal("1234.5")
    assert parse_number("\u22121,5") == Decimal("-1.5")
    assert parse_number("1,5") == Decimal("1.5")


def test_sqlite_export_is_preferred_over_xlsx(tmp_path, monkeypatch):
    monkeypatch.setattr("agrokontur.ingest.registry_files.raw_dir", lambda: tmp_path)
    (tmp_path / "spark_kompanii_koordinaty.xlsx").write_bytes(b"xlsx")
    assert company_source().suffix == ".xlsx"
    (tmp_path / "spark_kompanii_koordinaty.sqlite").write_bytes(b"sqlite")
    assert company_source().name == "spark_kompanii_koordinaty.sqlite"


def test_export_is_the_company_source_and_sample_is_a_mark(real_company_bundle):
    paths = registry_paths()
    assert paths is not None
    assert paths[1].name == COMPANY_SQLITE
    sample = sample_path_near(paths[1])
    assert sample is not None
    assert "выборк" in sample.name.casefold()
    assert "20261013_2312" not in Path("src/agrokontur/ingest/spark.py").read_text(encoding="utf-8")
    years = {cell.year for cell in real_company_bundle.cells}
    assert {2021, 2022, 2023, 2024, 2025} <= years
    assert real_company_bundle.orgs
    marked = [org for org in real_company_bundle.orgs if org.in_sample]
    assert marked
    assert any(not org.in_sample for org in real_company_bundle.orgs)
    assert any(org.lat is not None for org in marked)
    protocol = next(note for note in real_company_bundle.notes if note.startswith("Выгрузка:"))
    accepted = len(real_company_bundle.orgs)
    without_coords = sum(1 for org in real_company_bundle.orgs if org.lat is None or org.lon is None)
    assert "в листе 9321 строк, пустых 2, к разбору 9319" in protocol
    assert f"Принято {accepted}" in protocol
    assert accepted == 9319
    assert without_coords == 0
    assert f"Среди принятых без координат {without_coords}" in protocol
    reconcile = next(note for note in real_company_bundle.notes if note.startswith("Сверка с xlsx:"))
    assert "с координатами 9319" in reconcile
    assert "В xlsx ОГРН 9319, с координатами 3397" in reconcile
    assert "Отброшено 0" in protocol
    assert "Дубли ИНН-ОГРН 0" in protocol
    assert "Повтор ОГРН и адреса 0" in protocol
    assert "В выборке помечено 3400, в выборке вне выгрузки 13" in protocol


def test_sample_rows_all_accounted_for(real_company_bundle):
    assert real_company_bundle.sample_matched + real_company_bundle.sample_only == 3413
    assert real_company_bundle.sample_only == 13
    assert real_company_bundle.sample_matched == 3400
    shown = {org.ogrn for org in real_company_bundle.orgs}
    assert len(shown) == 9319
    outside = [note for note in real_company_bundle.notes if "есть только в выборке" in note]
    assert len(outside) == 13
    assert all(note.split()[1] not in shown for note in outside)


def test_sample_manager_column_not_read(tmp_path, real_company_bundle):
    import pandas as pd

    paths = registry_paths()
    frame = pd.read_excel(sample_path_near(paths[1]), sheet_name="report", header=3, dtype=str)
    assert "Руководство" in set(frame.columns)
    values = [str(item).strip() for item in frame["Руководство"].dropna().unique() if len(str(item).strip()) >= 8]
    assert not any("руковод" in attr.title.casefold() or "директор" in attr.title.casefold() for attr in real_company_bundle.attrs)
    # Совпадение с «Наименованием» не считается чтением столбца: в протокол значение не пишется.
    assert not any(value in note for value in values for note in real_company_bundle.notes)

    raised = tmp_path / "raised"
    raised.mkdir()
    with pytest.raises(ValueError) as caught:
        load_pair(raised, [_company()], primary_headers=("Руководство",))
    assert FIO not in str(caught.value)

    kept = tmp_path / "kept"
    kept.mkdir()
    bundle = load_pair(
        kept,
        [_company()],
        [{**_company(), "Руководство": FIO, "2025, Выручка, млн. RUB": "1"}],
        sample_headers=("Руководство",),
    )
    assert FIO not in _blob(bundle)
    assert bundle.orgs


def test_every_matched_ogrn_present(real_company_bundle):
    shown = {org.ogrn for org in real_company_bundle.orgs if org.in_sample}
    assert len(shown) == real_company_bundle.sample_matched == 3400
    assert not any("есть только в выборке" in note and any(org.ogrn in note for org in real_company_bundle.orgs if org.in_sample) for note in [])
    outside_notes = [note for note in real_company_bundle.notes if "есть только в выборке" in note]
    assert len(outside_notes) == 13
    assert all(note.split()[1] not in shown for note in outside_notes)


def test_empty_money_cell_is_not_zero(tmp_path):
    bundle = load_pair(
        tmp_path,
        [
            _company(**{"2024, Выручка, млн. RUB": "1,5"}),
            _company(
                **{
                    "Наименование": "Пустая",
                    "Регистрационный номер": "1027700132196",
                    "Код налогоплательщика": "7700000020",
                    "Адрес (место нахождения)": "Москва, ул. Полевая, д. 2",
                }
            ),
        ],
    )
    empty = next(org for org in bundle.orgs if org.name == "Пустая")
    assert not any(cell.inn == empty.inn and cell.indicator == "revenue" for cell in bundle.cells)
    result = aggregate(bundle.orgs, bundle.cells, "revenue", 2024)
    assert result.buckets[empty.inn] == "B"
    assert result.participation[empty.row_id] == PART_EMPTY
    filled = next(cell for cell in bundle.cells if cell.indicator == "revenue")
    assert filled.amount == 1_500_000.0


def test_same_inn_two_sites_counts_once(tmp_path):
    bundle = load_pair(
        tmp_path,
        [
            _company(**{"2024, Выручка, млн. RUB": "1,5", "Наименование": "Альфа"}),
            _company(
                **{
                    "Наименование": "Склад",
                    "Адрес (место нахождения)": "Москва, ул. Складская, д. 8",
                    "Регистрационный номер": "1027700132196",
                    "2024, Выручка, млн. RUB": "1,5",
                }
            ),
        ],
    )
    result = aggregate(bundle.orgs, bundle.cells, "revenue", 2024)
    assert result.total == 1_500_000
    assert result.n == 1
    assert set(result.participation.values()) == {PART_COUNTED, PART_REPEAT}


def test_same_inn_two_sites_conflict(tmp_path):
    bundle = load_pair(
        tmp_path,
        [
            _company(**{"2024, Выручка, млн. RUB": "10", "Наименование": "Одна"}),
            _company(
                **{
                    "Наименование": "Другая",
                    "Адрес (место нахождения)": "Москва, ул. Складская, д. 8",
                    "Регистрационный номер": "1027700132196",
                    "2024, Выручка, млн. RUB": "12",
                }
            ),
        ],
    )
    result = aggregate(bundle.orgs, bundle.cells, "revenue", 2024)
    assert result.k == 1
    assert result.total is None
    assert set(result.participation.values()) == {PART_CONFLICT}


def test_duplicate_ogrn_address_is_dropped_with_note(tmp_path):
    bundle = load_pair(tmp_path, [_company(), _company(**{"Наименование": "Копия"})])
    assert len(bundle.orgs) == 1
    assert any("повтор ОГРН" in note for note in bundle.notes)


def test_bad_inn_goes_to_accepted_without_inn(tmp_path):
    rows = []
    for index, inn in enumerate(("123456789", "1234567890123", ""), start=1):
        rows.append(
            _company(
                **{
                    "Наименование": f"Без {index}",
                    "Регистрационный номер": f"102770013219{index}",
                    "Код налогоплательщика": inn,
                    "Адрес (место нахождения)": f"Москва, ул. Полевая, д. {index}",
                    "2024, Выручка, млн. RUB": "1",
                }
            )
        )
    bundle = load_pair(tmp_path, rows)
    assert len(bundle.orgs) == 3
    assert all(org.accepted_without_inn and org.inn is None for org in bundle.orgs)
    result = aggregate(bundle.orgs, bundle.cells, "revenue", 2024)
    assert result.n == 0
    assert result.u == 3
    for org in bundle.orgs:
        assert result.row_key[org.row_id] == f"row:{org.row_id}"


def test_company_without_coordinates_in_registry_not_on_map(tmp_path):
    bundle = load_pair(tmp_path, [_company(**{"Координаты": ""})])
    book = catalog()
    attach_contours(bundle.orgs, book)
    org = bundle.orgs[0]
    assert org.status == "no_building"
    assert org.lat is None
    view = build_slice(
        bundle.orgs,
        bundle.cells,
        Selection(subject_codes={org.subject_code}),
        Filters(),
        geoms=[],
        fit_token="subject",
        territory_name="Москва",
        contour_note="",
        show_revenue=True,
        show_profit=True,
        show_headcount=True,
    )
    pops = populations(bundle.orgs, Selection(subject_codes={org.subject_code}), Filters(), bundle.cells)
    assert org in pops.registry
    assert org not in pops.on_map
    assert view.points["company"]["features"] == []


def test_company_with_coordinates_on_map(tmp_path):
    book = catalog()
    moscow = book.match_subject("Москва")
    point = moscow.geom.representative_point()
    bundle = load_pair(
        tmp_path,
        [_company(**{"Координаты": f"{point.y} {point.x}", "Адрес (место нахождения)": "Москва, ул. Тимирязевская, д. 58"})],
    )
    attach_contours(bundle.orgs, book)
    org = bundle.orgs[0]
    assert org.status == "on_map"
    assert org.lat == pytest.approx(point.y)
    assert org.lon == pytest.approx(point.x)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("nan", None),
        ("55.7", None),
        ("91 37", None),
        ("55,75 37,6", (55.75, 37.6)),
    ],
)
def test_coordinate_pair_edge_cases(raw, expected):
    assert parse_coordinate_pair(raw) == expected


def test_unknown_subject_company_not_in_territory(tmp_path):
    bundle = load_pair(
        tmp_path,
        [_company(**{"Адрес (место нахождения)": "ул. Полевая, д. 1, Неизвестное королевство"})],
    )
    book = catalog()
    attach_contours(bundle.orgs, book)
    org = bundle.orgs[0]
    assert org.subject_code == ""
    hidden = populations(bundle.orgs, Selection(subject_codes={"77"}), Filters(), bundle.cells)
    assert org not in hidden.registry
    russia = populations(bundle.orgs, Selection(), Filters(), bundle.cells)
    assert org in russia.unmatched


def test_years_2021_2025_all_read(tmp_path):
    row = _company()
    for year in (2021, 2022, 2023, 2024, 2025):
        row[f"{year}, Выручка, млн. RUB"] = "1"
        row[f"{year}, Чистая прибыль (убыток), млн. RUB"] = "0,5"
        row[f"{year}, Среднесписочная численность работников"] = "3"
    bundle = load_pair(tmp_path, [row])
    found = {(cell.indicator, cell.year) for cell in bundle.cells}
    for year in (2021, 2022, 2023, 2024, 2025):
        assert ("revenue", year) in found
        assert ("profit", year) in found
        assert ("headcount", year) in found


def test_negative_revenue_requires_confirmation(tmp_path):
    bundle = load_pair(tmp_path, [_company(**{"2024, Выручка, млн. RUB": "-2"})])
    assert any("отрицательн" in note for note in bundle.notes)
    result = aggregate(bundle.orgs, bundle.cells, "revenue", 2024)
    assert result.q == 1
    assert result.n == 0
    assert result.total is None


def test_education_rows_unchanged_by_company_extract():
    paths = registry_paths()
    if paths is None:
        pytest.skip("файлы реестра не лежат в data/raw")
    snapshot = json.loads((ROOT / "tests" / "data" / "education_snapshot.json").read_text(encoding="utf-8"))
    loaded = load_registry(paths[0], paths[1], catalog())
    fresh = [
        {
            "row_id": org.row_id,
            "name": org.name,
            "status": org.status,
            "lat": org.lat,
            "lon": org.lon,
            "subject_code": org.subject_code,
            "type": org.type,
        }
        for org in loaded.orgs
        if org.type in {"vuz", "suz"}
    ]
    fresh.sort(key=lambda item: item["row_id"])
    assert fresh == snapshot


def test_empty_export_keeps_the_current_version(tmp_path, monkeypatch):
    if registry_paths() is None:
        pytest.skip("файлы реестра не лежат в data/raw")
    from agrokontur.seed import seed_fixture

    conn = connect(tmp_path / "keep.sqlite")
    init_db(conn)
    first = seed_fixture(conn)
    assert first is not None

    def empty(*_args, **_kwargs):
        raise EmptyRegistry("Выгрузка компаний не дала ни одной строки. Версия без компаний не публикуется")

    monkeypatch.setattr("agrokontur.seed.load_registry", empty)
    assert seed_real_registry(conn) is None
    current = conn.execute("SELECT id, state FROM version WHERE is_current=1").fetchone()
    assert current["id"] == first
    assert current["state"] == "published"
    assert conn.execute("SELECT COUNT(*) AS n FROM version").fetchone()["n"] == 1


def test_missing_sample_does_not_block_the_export(tmp_path, monkeypatch):
    monkeypatch.setenv("AGRO_SAMPLE_FILE", "nope.xlsx")
    path = tmp_path / "kompanii.xlsx"
    write_sheet(path, [_company()])
    bundle = load_companies(path, catalog(), [])
    assert len(bundle.orgs) == 1
    assert bundle.orgs[0].in_sample is False
    assert any("AGRO_SAMPLE_FILE=nope.xlsx" in note for note in bundle.notes)
    assert any(note.startswith("Выгрузка:") and "Принято 1" in note for note in bundle.notes)


def test_real_registry_thresholds_hold(real_company_bundle):
    paths = registry_paths()
    loaded = load_registry(paths[0], paths[1], catalog())
    counts = loaded.counts()
    assert counts["vuz"] >= 40
    assert counts["suz"] >= 150
    assert counts["company"] >= 2500
    companies = [org for org in loaded.orgs if org.type == "company"]
    on_map = [org for org in companies if org.status == "on_map"]
    assert len(on_map) == 9203
    assert all(org.lat is not None for org in on_map)
    assert company_map_gap(loaded.orgs) == (
        "На карте 9203 из 9319. Не на карте 116: "
        "нет номера дома 0 (с координатами 0, без координат 0), "
        "субъект не сопоставлен 0 (с номером дома 0, без номера дома 0), "
        "нет координат при известном субъекте и номере дома 0, конфликт контура 116."
    )
    unmatched = [org for org in companies if org.lat is not None and not org.subject_code]
    assert len(unmatched) == 9
    assert all(org.status == "on_map" for org in unmatched)


def test_seed_real_registry_publishes_with_sample_once(tmp_path, real_company_bundle):
    paths = registry_paths()
    if paths is None or sample_path_near(paths[1]) is None:
        pytest.skip("файлы реестра не лежат в data/raw")
    sample = sample_path_near(paths[1])
    conn = connect(tmp_path / "real.sqlite")
    init_db(conn)
    first = seed_real_registry(conn)
    assert first is not None
    stored = conn.execute("SELECT value FROM setting WHERE key='real_registry'").fetchone()["value"]
    assert stored == _stamp(registry_stamp_paths())
    assert seed_real_registry(conn) is None
    note = conn.execute("SELECT source_note FROM version WHERE is_current=1").fetchone()["source_note"]
    assert "точность «здание»" in note
    assert sample.name in note
    attrs = load_company_attrs(conn, first)
    assert attrs
    assert any(item.title == "Выборка" and item.value == "да" for item in attrs)
    orgs, cells = load_orgs(conn, first)
    apply_sample_flags(orgs, attrs)
    companies = [org for org in orgs if org.type == "company"]
    assert len(companies) == len(real_company_bundle.orgs) == 9319
    assert {org.ogrn for org in companies} == {org.ogrn for org in real_company_bundle.orgs}
    sample_ids = {item.row_id for item in attrs if item.title == "Выборка" and item.value == "да"}
    assert len(sample_ids) == 3400
    assert sample_ids <= {org.row_id for org in companies}
    assert "Принято 9319" in note
    assert "На карте 9203 из 9319. Не на карте 116:" in note
    assert "Повтор ОГРН и адреса 0" in note
    view = build_slice(
        orgs,
        cells,
        Selection(),
        Filters(),
        geoms=[],
        fit_token="russia",
        territory_name="Россия",
        contour_note="",
        show_revenue=True,
        show_profit=True,
        show_headcount=True,
    )
    assert view.header.company_registry == len(companies)
    assert view.header.company_map == len(view.points["company"]["features"])
    assert view.header.company_map == sum(1 for org in companies if org.status == "on_map")
    digest = hashlib.sha256()
    for path in tuple(paths) + (sample,):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    conn.execute("UPDATE setting SET value=? WHERE key='real_registry'", (digest.hexdigest(),))
    conn.commit()

    def fake_registry(_education, _companies, _book):
        from agrokontur.domain.fixture import example_orgs
        from agrokontur.ingest.registry_files import RegistryLoad

        loaded = RegistryLoad()
        loaded.orgs = [org for org in example_orgs() if org.type == "company"][:1]
        loaded.notes = ["Выгрузка: в листе 1 строк, пустых 0, к разбору 1. Принято 1."]
        return loaded

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr("agrokontur.seed.load_registry", fake_registry)
    try:
        second = seed_real_registry(conn)
    finally:
        monkeypatch.undo()
    assert second is not None and second != first
    current = conn.execute("SELECT id FROM version WHERE is_current=1").fetchone()
    assert current["id"] == second
    retired = conn.execute("SELECT state FROM version WHERE id=?", (first,)).fetchone()
    assert retired["state"] == "retired"
    left = tmp_path / "left.bin"
    right = tmp_path / "right.bin"
    left.write_bytes(b"one")
    right.write_bytes(b"two")
    before = _stamp((left, right))
    right.write_bytes(b"three")
    assert _stamp((left, right)) != before


def test_manual_upload_rejects_manager_and_normalizes_identifiers(tmp_path):
    path = tmp_path / "hand.xlsx"
    write_sheet(
        path,
        [
            {
                "Наименование": "А",
                "Адрес": "Москва, ул. Полевая, д. 1",
                "Субъект": "Москва",
                "ИНН": "7700000010.0",
                "ОГРН": "1027700132195.0",
                "Руководство": FIO,
            }
        ],
    )
    blocked = read_table(
        path,
        LoadOptions(
            columns={
                "name": "Наименование",
                "address": "Адрес",
                "subject": "Субъект",
                "inn": "ИНН",
                "ogrn": "ОГРН",
            },
            constant_type="company",
        ),
    )
    assert blocked.ok is False
    assert blocked.orgs == []
    assert FIO not in blocked.reason

    clean = tmp_path / "clean.xlsx"
    write_sheet(
        clean,
        [
            {
                "Наименование": "А",
                "Адрес": "Москва, ул. Полевая, д. 1",
                "Субъект": "Москва",
                "ИНН": "7700000010.0",
                "ОГРН": "1027700132195.0",
            }
        ],
    )
    loaded = read_table(
        clean,
        LoadOptions(
            columns={
                "name": "Наименование",
                "address": "Адрес",
                "subject": "Субъект",
                "inn": "ИНН",
                "ogrn": "ОГРН",
            },
            constant_type="company",
        ),
    )
    assert loaded.ok is True
    assert loaded.orgs[0].inn == "7700000010"
    assert loaded.orgs[0].ogrn == "1027700132195"
    assert identifier_digits("1234567890123.0") == "1234567890123"
    assert len(identifier_digits("1234567890123.0")) == 13


def test_companies_alias_reads_sample_column_as_ignored(tmp_path):
    directory = tmp_path / "alias"
    directory.mkdir()
    primary = directory / "kompanii.xlsx"
    write_sheet(primary, [_company()])
    write_sheet(
        directory / SAMPLE_FILE,
        [{**_company(), "Руководство": FIO}],
        sheet="report",
        preamble=3,
    )
    book = catalog()
    bundle = _companies(primary, book, [])
    assert bundle.orgs
    assert FIO not in _blob(bundle)


def test_various_is_not_personal_and_missing_2025_is_not_called_kept():
    import pandas as pd

    assert blocked_column("Различные показатели") is False
    assert blocked_column("Личный телефон") is True
    assert blocked_column("Руководство") is True
    empty: list[str] = []
    _compare_2025("Ромашка", OGRN, pd.Series({"2025, Выручка, млн. RUB": "12"}), {}, empty)
    assert empty
    assert all("оставлено значение прежнего файла" not in note for note in empty)
    assert "не используется" in empty[0]
    assert "пустой" in empty[0]
    kept: list[str] = []
    _compare_2025(
        "Ромашка",
        OGRN,
        pd.Series({"2025, Выручка, млн. RUB": "12"}),
        {(OGRN, "revenue", 2025): {Decimal("1")}},
        kept,
    )
    assert any("оставлено значение прежнего файла" in note for note in kept)
