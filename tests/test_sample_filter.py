"""Выборка и переключатель. Синтетика в tmp, боевые файлы — через fixture. Без сети."""

from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from agrokontur.domain.models import Filters, Org, Selection
from agrokontur.domain.money import aggregate
from agrokontur.domain.populations import populations
from agrokontur.export.book import build_workbook
from agrokontur.ingest.spark import identifier_digits
from agrokontur.ui.state import DEFAULTS
from agrokontur.ui.view import build_slice, company_chart_bars, filters_from
from tests.support_sheets import load_pair

FIO = "Тестов Тест Тестович"
MAIN = "1027700132195"
OTHER = "1027700132196"
ONLY = "1037700132195"
INN = "7700000010"


def _main(name, ogrn, address, **extra):
    row = {
        "Наименование": name,
        "Адрес (место нахождения)": address,
        "Регистрационный номер": ogrn,
        "Код налогоплательщика": INN if ogrn == MAIN else "7700000099",
    }
    row.update(extra)
    return row


def _sample(name, ogrn, **extra):
    row = {
        "Наименование": name,
        "Регистрационный номер": ogrn,
        "Адрес (место нахождения)": "Москва, ул. Полевая, д. 4",
        "Руководство": FIO,
    }
    row.update(extra)
    return row


def _pair(tmp_path):
    return load_pair(
        tmp_path,
        [
            _main("В обеих", MAIN, "Москва, ул. Полевая, д. 1", **{
                "2024, Выручка, млн. RUB": "8",
                "2025, Выручка, млн. RUB": "10",
            }),
            _main("Только прежний", OTHER, "Москва, ул. Полевая, д. 2", **{
                "2025, Выручка, млн. RUB": "5",
                "Код налогоплательщика": "7700000099",
            }),
        ],
        [
            _sample("В обеих", f"{MAIN}.0", **{"2025, Выручка, млн. RUB": "12"}),
            _sample("Только выборка", ONLY, **{"2025, Выручка, млн. RUB": "7"}),
        ],
        sample_headers=("Руководство",),
    )


def _view(bundle, year=None):
    return build_slice(
        bundle.orgs,
        bundle.cells,
        Selection(),
        Filters(year=year),
        geoms=[],
        fit_token="russia",
        territory_name="Россия",
        contour_note="",
        show_revenue=True,
        show_profit=True,
        show_headcount=True,
    )


def test_sample_switch_is_gone():
    screen = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    view = Path("src/agrokontur/ui/view.py").read_text(encoding="utf-8")
    populations_src = Path("src/agrokontur/domain/populations.py").read_text(encoding="utf-8")
    assert "sample_only" not in DEFAULTS
    assert "sample_only" not in Filters.__dataclass_fields__
    assert "sample_only" not in screen
    assert "sample_only" not in view
    assert "sample_only" not in populations_src
    assert "Только выборка из нового файла" not in screen
    assert "нет метки выборки" not in screen
    assert screen.index("Год показателя") < screen.index("Выручка от, млн руб.")


def test_registry_is_the_sample_not_the_old_file(tmp_path):
    bundle = _pair(tmp_path)
    shown = {org.ogrn for org in bundle.orgs}
    assert shown == {MAIN, ONLY}
    assert all(org.in_sample for org in bundle.orgs)
    view = _view(bundle)
    companies = {org.ogrn for org in view.pops.registry if org.type == "company"}
    assert companies == {MAIN, ONLY}
    assert "Только прежний" not in {org.name for org in view.pops.registry}


def test_exactly_13_sample_only_companies_have_no_marker(real_company_bundle):
    import copy

    from agrokontur.geo.contours import catalog
    from agrokontur.ingest.place import attach_contours

    orgs = copy.deepcopy(real_company_bundle.orgs)
    attach_contours(orgs, catalog())
    orphans = [
        org
        for org in orgs
        if any(org.ogrn in note and "нет в прежнем файле" in note for note in real_company_bundle.notes)
    ]
    assert len(orphans) == 13
    assert all(org.lat is None and org.inn is None and org.status != "on_map" for org in orphans)
    view = build_slice(
        orgs,
        real_company_bundle.cells,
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
    marked = {feature["properties"]["row_id"] for feature in view.points["company"]["features"]}
    assert not any(org.row_id in marked for org in orphans)


def test_sample_only_companies_listed_without_inn_and_main_figures(tmp_path):
    bundle = _pair(tmp_path)
    orphan = next(org for org in bundle.orgs if org.ogrn == ONLY)
    assert orphan.inn is None
    assert orphan.accepted_without_inn
    assert orphan.lat is None
    assert orphan.in_sample
    years = {cell.year for cell in bundle.cells if cell.inn == orphan.row_id}
    assert years == {2025}
    assert orphan in _view(bundle).pops.registry


@pytest.mark.parametrize(
    "raw",
    [
        "1027700132195",
        " 1027 7001 32195 ",
        "1027700132195.0",
        "1234567890123.0",
        1027700132195.0,
        "1.027700132195e12",
    ],
)
def test_ogrn_formats_match_one_key(tmp_path, raw):
    digits = identifier_digits(raw)
    if raw == "1234567890123.0":
        assert digits == "1234567890123"
        assert len(digits) == 13
        return
    assert digits == MAIN
    assert len(digits) == 13
    bundle = load_pair(
        tmp_path,
        [_main("В обеих", MAIN, "Москва, ул. Полевая, д. 1")],
        [_sample("В обеих", raw if isinstance(raw, str) else MAIN)],
        sample_headers=("Руководство",),
    )
    org = bundle.orgs[0]
    assert org.ogrn == MAIN
    assert org.in_sample


def test_ogrn_leading_zero_and_wrong_length_reported(tmp_path):
    leading = "0123456789012"
    assert identifier_digits(f"{leading}.0") == leading
    bundle = load_pair(
        tmp_path,
        [
            _main("С нулём", leading, "Москва, ул. Полевая, д. 1"),
            _main("Длинный", "12345678901234", "Москва, ул. Полевая, д. 2", **{"Код налогоплательщика": "7700000088"}),
        ],
        [
            _sample("С нулём", f" {leading}.0 "),
            _sample("Длинный", "12345678901234.0", **{"Адрес (место нахождения)": "Москва, ул. Полевая, д. 2"}),
        ],
        sample_headers=("Руководство",),
    )
    zero = next(org for org in bundle.orgs if org.name == "С нулём")
    assert zero.ogrn == leading
    assert zero.in_sample
    assert all(org.name != "Длинный" for org in bundle.orgs)
    assert any("ОГРН из 14 цифр не сопоставляется" in note for note in bundle.notes)


def test_sample_duplicate_ogrn_counted_once(tmp_path):
    bundle = load_pair(
        tmp_path,
        [_main("Прежняя", OTHER, "Москва, ул. Полевая, д. 2", **{"Код налогоплательщика": "7700000099"})],
        [
            _sample("Первая", ONLY, **{"2025, Выручка, млн. RUB": "3"}),
            _sample("Вторая", ONLY, **{"2025, Выручка, млн. RUB": "9"}),
        ],
        sample_headers=("Руководство",),
    )
    found = [org for org in bundle.orgs if org.ogrn == ONLY]
    assert len(found) == 1
    assert any("повтор ОГРН и адреса" in note for note in bundle.notes)
    result = aggregate(found, bundle.cells, "revenue", 2025)
    assert result.total == 3_000_000


def test_addressless_ogrn_does_not_block_the_later_row(tmp_path):
    bundle = load_pair(
        tmp_path,
        [_main("Прежняя", ONLY, "Москва, ул. Полевая, д. 2", **{"Код налогоплательщика": "7700000099"})],
        [
            _sample("Без адреса", ONLY, **{"Адрес (место нахождения)": ""}),
            _sample("С адресом", ONLY, **{"2025, Выручка, млн. RUB": "4"}),
        ],
        sample_headers=("Руководство",),
    )
    found = [org for org in bundle.orgs if org.ogrn == ONLY]
    assert len(found) == 1
    assert found[0].name == "С адресом"
    assert found[0].address == "Москва, ул. Полевая, д. 4"
    assert any("нет адреса" in note for note in bundle.notes)
    assert not any("повтор ОГРН" in note and "С адресом" in note for note in bundle.notes)


def test_old_file_duplicate_address_is_counted_once(tmp_path):
    bundle = load_pair(
        tmp_path,
        [
            _main("Первая", MAIN, "Москва, ул. Полевая, д. 1", **{"2024, Выручка, млн. RUB": "2"}),
            _main("Копия", MAIN, "Москва, ул. Полевая, д. 1", **{"2024, Выручка, млн. RUB": "9"}),
        ],
        [_sample("Из выборки", MAIN)],
        sample_headers=("Руководство",),
    )
    assert len([org for org in bundle.orgs if org.ogrn == MAIN]) == 1
    assert any("В прежнем файле повтор ОГРН и адреса 1" in note for note in bundle.notes)
    result = aggregate(bundle.orgs, bundle.cells, "revenue", 2024)
    assert result.total == 2_000_000


def test_matched_capital_stays_with_old_file(tmp_path):
    bundle = load_pair(
        tmp_path,
        [_main("Прежняя", MAIN, "Москва, ул. Полевая, д. 1", **{"Уставный капитал, RUB": "100"})],
        [_sample("Из выборки", MAIN, **{"Уставный капитал, RUB": "999"})],
        sample_headers=("Руководство",),
    )
    org = next(item for item in bundle.orgs if item.ogrn == MAIN)
    assert org.name == "Из выборки"
    cells = [cell for cell in bundle.cells if cell.indicator == "capital"]
    assert [cell.amount for cell in cells] == [100.0]
    assert not any(attr.title.startswith("Уставный капитал") for attr in bundle.attrs if attr.row_id == org.row_id)


def test_sample_rows_without_ogrn_are_skipped_with_note(tmp_path):
    bundle = load_pair(
        tmp_path,
        [_main("Прежняя", MAIN, "Москва, ул. Полевая, д. 1")],
        [_sample("Без номера", ""), _sample("Пусто", None)],
        sample_headers=("Руководство",),
    )
    assert all(org.name != "Без номера" for org in bundle.orgs)
    assert any("нет ОГРН" in note for note in bundle.notes)


def test_sample_rows_not_in_main_file_handled(tmp_path):
    bundle = _pair(tmp_path)
    orphan = next(org for org in bundle.orgs if org.ogrn == ONLY)
    assert orphan.inn is None
    assert orphan.lat is None
    assert not any(cell.year != 2025 and cell.inn == orphan.row_id for cell in bundle.cells)
    assert not any(cell.inn == INN and cell.year == 2025 and cell.amount == 7_000_000 for cell in bundle.cells)


def test_sample_manager_values_nowhere(tmp_path):
    bundle = _pair(tmp_path)
    texts = []
    for org in bundle.orgs:
        texts.extend([org.name, org.short_name, org.address, org.phone, org.website, org.okved, org.inn or "", org.ogrn])
    texts.extend(bundle.notes)
    texts.extend(attr.value for attr in bundle.attrs)
    texts.extend(attr.title for attr in bundle.attrs)
    assert not any(FIO == item or (FIO and FIO in item) for item in texts)
    view = _view(bundle)
    payload = build_workbook(
        view.pops,
        bundle.cells,
        2025,
        version_id=1,
        territory="Россия",
        login="qa_tmp",
        show_revenue=True,
        show_profit=True,
        show_headcount=True,
    )
    assert FIO.encode() not in payload
    grid = load_workbook(BytesIO(payload))
    for sheet in grid.worksheets:
        for row in sheet.iter_rows(values_only=True):
            assert all(FIO not in str(cell) for cell in row if cell is not None)


def test_sample_2025_does_not_overwrite_other_years(tmp_path):
    bundle = _pair(tmp_path)
    amounts = {
        cell.year: cell.amount
        for cell in bundle.cells
        if cell.inn == INN and cell.indicator == "revenue"
    }
    assert amounts[2024] == 8_000_000
    assert amounts[2025] == 10_000_000


def test_sample_2025_conflict_not_summed_silently(tmp_path):
    bundle = _pair(tmp_path)
    org = next(item for item in bundle.orgs if item.ogrn == MAIN)
    result = aggregate([org], bundle.cells, "revenue", 2025)
    assert result.total == Decimal(10_000_000)
    assert result.total != Decimal(22_000_000)
    assert any("оставлено значение прежнего файла" in note for note in bundle.notes)


def test_counters_follow_one_slice(tmp_path):
    bundle = _pair(tmp_path)
    view = _view(bundle)
    companies = [org for org in view.pops.registry if org.type == "company"]
    assert view.header.company_registry == len(companies)
    assert view.header.company_map == len(view.points["company"]["features"])
    assert len(view.pops.on_map) == sum(1 for org in view.pops.registry if org.status == "on_map")
    assert {org.ogrn for org in companies} == {org.ogrn for org in bundle.orgs}


def test_chart_total_matches_header(tmp_path):
    from agrokontur.domain.indicators import series

    bundle = _pair(tmp_path)
    view = _view(bundle, year=2025)
    point = series(view.pops.registry, bundle.cells, "revenue", years=[2025])[0]
    assert point.total == view.header.revenue.total


def test_education_stays_in_the_registry(tmp_path):
    bundle = _pair(tmp_path)
    college = Org(
        row_id="edu-1",
        type="suz",
        name="Колледж",
        address="Москва, ул. Полевая, д. 9",
        status="on_map",
        subject_code="77",
        subject_name="Москва",
    )
    mixed = bundle.orgs + [college]
    view = populations(mixed, Selection(), Filters(), bundle.cells)
    assert [org.row_id for org in view.registry if org.type != "company"] == ["edu-1"]


def test_export_follows_the_same_registry(tmp_path):
    bundle = _pair(tmp_path)
    view = _view(bundle)
    payload = build_workbook(
        view.pops,
        bundle.cells,
        None,
        version_id=1,
        territory="Россия",
        login="qa_tmp",
        show_revenue=True,
        show_profit=False,
        show_headcount=False,
    )
    grid = load_workbook(BytesIO(payload))
    rows = list(grid["Компании"].iter_rows(values_only=True))
    # Строка заголовка и строка примечания, дальше компании реестра.
    assert len(rows) - 2 == view.header.company_registry
    assert view.header.company_registry == len(bundle.orgs)


def test_reset_does_not_restore_a_sample_switch():
    screen = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    assert "def _consume_reset" in screen
    assert "for key, value in DEFAULTS.items()" in screen
    restored = filters_from(dict(DEFAULTS), None)
    assert not hasattr(restored, "sample_only")
    assert "sample_version" not in screen


def test_filter_change_keeps_search_and_year():
    changed = filters_from({**DEFAULTS, "search": "ромашка"}, 2024)
    assert changed.year == 2024
    assert changed.search == "ромашка"


def test_russia_territory_row_is_without_subject(tmp_path):
    from agrokontur.domain.populations import subject_heading
    from agrokontur.geo.contours import catalog
    from agrokontur.ingest.place import attach_contours

    bundle = load_pair(
        tmp_path,
        [_main("Нигде", MAIN, "ул. Полевая, д. 1, г. Нигде")],
        [_sample("Нигде", MAIN, **{"Адрес (место нахождения)": "ул. Полевая, д. 1, г. Нигде"})],
        sample_headers=("Руководство",),
    )
    attach_contours(bundle.orgs, catalog())
    org = bundle.orgs[0]
    org.subject_code = ""
    org.subject_name = "г. Нигде"
    assert subject_heading(org.subject_code, org.subject_name) == "Без субъекта"
    view = _view(bundle)
    assert org in view.pops.territorial
    payload = build_workbook(
        view.pops,
        bundle.cells,
        None,
        version_id=1,
        territory="Россия",
        login="qa_tmp",
        show_revenue=True,
        show_profit=False,
        show_headcount=False,
    )
    grid = load_workbook(BytesIO(payload))
    names = [row[0] for row in grid["Территории"].iter_rows(values_only=True)]
    assert "Без субъекта" in names
    assert "г. Нигде" not in names
    screen = Path("src/agrokontur/ui/screen.py").read_text(encoding="utf-8")
    assert "subject_heading" in screen


def test_chart_bars_sum_matches_registry():
    rows = [
        Org(row_id="a", type="company", name="А", address="а", status="on_map", subject_name="Москва"),
        Org(row_id="b", type="company", name="Б", address="б", status="on_map", subject_name="Тула"),
        Org(row_id="c", type="suz", name="Колледж", address="в", status="on_map", subject_name="Москва"),
    ]
    _title, head = company_chart_bars(rows, None)
    assert sum(count for _name, count in head) == 2
