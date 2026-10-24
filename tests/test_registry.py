"""Координаты из файла и субъект из адреса. Фамилии в реестр не читаются."""

from pathlib import Path

import pandas as pd
import pytest

from agrokontur.domain.house import has_house_number
from agrokontur.domain.models import Filters, MoneyCell, Org, Selection
from agrokontur.domain.money import PART_NO_INN, aggregate
from agrokontur.domain.populations import populations
from agrokontur.geo.contours import catalog
from agrokontur.ingest.registry_files import load_registry, parse_coordinate_pair, registry_paths
from agrokontur.ingest.subjects import resolve_subject
from agrokontur.seed import seed_real_registry
from agrokontur.storage.db import connect, init_db


def test_house_number_accepts_street_form_and_rejects_building_alone():
    assert has_house_number("ул. Вавилова, 1")
    assert has_house_number("пр-т Красноармейский, 98")
    assert has_house_number("Октябрьский пр-т, 133")
    assert has_house_number("Институтская площадь, 1")
    assert has_house_number("ул. Мира, владение 13")
    assert has_house_number("Примерск, ул. Полевая, д. 10")
    assert has_house_number("дом 10")
    assert has_house_number("д.10")
    assert not has_house_number("Иркутский район, пос. Молодежный")
    assert not has_house_number("ул. Коминтерна стр. 16 офис 504")
    assert not has_house_number("ул. Полевая, стр. 28")
    assert not has_house_number("с. Лесниково")
    assert not has_house_number("корпус 2")


def test_coordinate_pair_is_latitude_then_longitude():
    assert parse_coordinate_pair("54.560361 36.304357") == (54.560361, 36.304357)
    assert parse_coordinate_pair("53,344012 83,768901") == (53.344012, 83.768901)
    assert parse_coordinate_pair("") is None
    assert parse_coordinate_pair("нет") is None


def test_subject_aliases_do_not_swap_neighbors():
    book = catalog()
    assert resolve_subject("Калужская обл.", book).name == "Калужская область"
    assert resolve_subject("г. Москва, ул. Тимирязевская, 58", book).name == "Москва"
    assert resolve_subject("Московская обл., г. Балашиха", book).name == "Московская область"
    assert resolve_subject("Алтайский край, г. Барнаул", book).name == "Алтайский край"
    assert resolve_subject("Республика Алтай", book).name == "Алтай"
    assert resolve_subject("Татарстан респ.", book).name == "Татарстан"
    assert resolve_subject("Мордовия респ.", book).name == "Республика Мордовия"
    assert resolve_subject("Чувашская Республика", book).name == "Чувашия"
    assert resolve_subject("Читинская область", book) is None


def test_revenue_filter_keeps_company_without_inn_inside_the_range():
    small = Org(
        row_id="co-small",
        type="company",
        name="Малая",
        address="Примерск, ул. Полевая, д. 1",
        status="on_map",
        subject_code="example-krai",
        accepted_without_inn=True,
        lat=40.3,
        lon=-9.6,
    )
    large = Org(
        row_id="co-large",
        type="company",
        name="Крупная",
        address="Примерск, ул. Полевая, д. 2",
        status="on_map",
        subject_code="example-krai",
        accepted_without_inn=True,
        lat=40.4,
        lon=-9.5,
    )
    college = Org(
        row_id="edu-1",
        type="suz",
        name="Колледж",
        address="Примерск, ул. Полевая, д. 3",
        status="on_map",
        subject_code="example-krai",
        lat=40.35,
        lon=-9.7,
    )
    cells = [
        MoneyCell("co-small", "revenue", 2025, 40_000_000),
        MoneyCell("co-large", "revenue", 2025, 200_000_000),
    ]
    filters = Filters(revenue_min=0, revenue_max=50_000_000)
    pops = populations([small, large, college], Selection(subject_codes={"example-krai"}), filters, cells)
    names = {org.name for org in pops.on_map}
    assert names == {"Малая", "Колледж"}
    result = aggregate(pops.registry, cells, "revenue", None)
    assert result.n == 0
    assert result.total == 40_000_000
    assert result.total_text == "40,0"
    assert result.u == 1


def test_screen_money_bound_is_millions():
    from agrokontur.ui.view import money_bound

    assert money_bound("50") == 50_000_000
    assert money_bound("0,5") == 500_000
    assert money_bound("") is None
    with pytest.raises(Exception):
        money_bound("не число")


def test_amount_without_inn_is_summed_once_and_not_merged():
    org = Org(
        row_id="co-1",
        type="company",
        name="1МК",
        address="Калуга, ул. Полевая, д. 14",
        status="on_map",
        accepted_without_inn=True,
    )
    result = aggregate([org], [MoneyCell("co-1", "revenue", 2025, 990_000_000)], "revenue", None)
    assert result.n == 0
    assert result.u == 1
    assert result.total == 990_000_000
    assert result.total_text == "990,0"
    assert result.values["row:co-1"] == 990_000_000
    assert result.participation["co-1"] == PART_NO_INN
    assert "без ИНН 1" in result.caption


def _source_columns(path: Path) -> set[str]:
    if path.suffix.casefold() == ".sqlite":
        import sqlite3

        source = sqlite3.connect(path)
        try:
            rows = source.execute("PRAGMA table_info(spark_kompanii_koordinaty)").fetchall()
        finally:
            source.close()
        return {row[1] for row in rows}
    return set(pd.read_excel(path, nrows=0).columns)


def test_real_files_put_buildings_on_the_map():
    paths = registry_paths()
    if paths is None:
        pytest.skip("файлы реестра не лежат в data/raw")
    education, companies = paths
    edu_columns = set(pd.read_excel(education, nrows=0).columns)
    company_columns = _source_columns(companies)
    assert "Руководитель" not in edu_columns
    assert "Руководство" not in company_columns
    loaded = load_registry(education, companies, catalog())
    counts = loaded.counts()
    assert counts["vuz"] >= 40
    assert counts["suz"] >= 150
    assert counts["company"] >= 2500
    barnaul = next(org for org in loaded.orgs if "Алтайский государственный аграрный университет" in org.name)
    assert barnaul.status == "on_map"
    assert barnaul.subject_name == "Алтайский край"
    assert barnaul.lat == pytest.approx(53.344012, abs=1e-5)
    assert barnaul.lon == pytest.approx(83.768901, abs=1e-5)
    assert all("Колпаков" not in org.name for org in loaded.orgs)
    assert all(org.founder == "" for org in loaded.orgs)


def test_logo_is_the_supplied_sk_mark():
    root = Path(__file__).resolve().parents[1]
    ui = root / "src" / "agrokontur" / "ui" / "assets" / "logo-sk.png"
    brand = root / "docs" / "brand" / "logo-sk.png"
    assert ui.read_bytes() == brand.read_bytes()
    from PIL import Image

    image = Image.open(ui)
    assert image.size == (363, 363)
    assert image.getpixel((0, 0))[3] == 0
    assert image.getpixel((40, 40)) == (177, 236, 82, 255)
    assert image.getpixel((180, 180)) == (77, 87, 89, 255)


def test_region_search_and_filtered_revenue_sum():
    paths = registry_paths()
    if paths is None:
        pytest.skip("файлы реестра не лежат в data/raw")
    from agrokontur.domain.metrics import build_header
    from agrokontur.ui.view import build_slice

    loaded = load_registry(paths[0], paths[1], catalog())
    book = catalog()
    altai = book.match_subject("Алтайский край")
    russia = build_slice(
        loaded.orgs, loaded.financials, Selection(), Filters(),
        geoms=[], fit_token="russia", territory_name="Россия", contour_note="",
        show_revenue=True, show_profit=True, show_headcount=True,
    )
    region = build_slice(
        loaded.orgs, loaded.financials, Selection(subject_codes={altai.code}), Filters(),
        geoms=[], fit_token=f"subject:{altai.code}", territory_name="Алтайский край", contour_note="",
        show_revenue=True, show_profit=True, show_headcount=True,
    )
    assert region.header.company_map < russia.header.company_map
    assert region.header.vuz_map >= 1
    assert any("Алтайский государственный аграрный университет" in org.name for org in region.pops.on_map)
    assert region.fit_token != russia.fit_token
    named = build_slice(
        loaded.orgs, loaded.financials, Selection(), Filters(search="1МК"),
        geoms=[], fit_token="russia", territory_name="Россия", contour_note="",
        show_revenue=True, show_profit=True, show_headcount=False,
    )
    assert named.header.company_registry >= 1
    assert all("1мк" in org.name.casefold() for org in named.pops.registry)
    capped = build_slice(
        loaded.orgs, loaded.financials, Selection(), Filters(revenue_max=1_000_000_000),
        geoms=[], fit_token="russia", territory_name="Россия", contour_note="",
        show_revenue=True, show_profit=True, show_headcount=False,
    )
    assert capped.header.company_map < russia.header.company_map
    assert capped.header.suz_map == russia.header.suz_map
    assert capped.header.vuz_map == russia.header.vuz_map
    manual = sum(
        (
            capped.header.revenue.values[key]
            for key, bucket in capped.header.revenue.buckets.items()
            if bucket in {"N", "U"}
        ),
        start=0,
    )
    assert capped.header.revenue.total == manual
    assert capped.header.revenue.total_text != "не определено"
    assert capped.header.revenue_message == ""
    header = build_header(capped.pops.registry, capped.pops.on_map, capped.pops.signal_rows, loaded.financials, None)
    assert header.revenue.total == capped.header.revenue.total


def test_real_registry_publishes_once(tmp_path: Path):
    if registry_paths() is None:
        pytest.skip("файлы реестра не лежат в data/raw")
    conn = connect(tmp_path / "real.sqlite")
    init_db(conn)
    first = seed_real_registry(conn)
    second = seed_real_registry(conn)
    assert first is not None
    assert second is None
    current = conn.execute("SELECT source_note FROM version WHERE is_current=1").fetchone()
    assert "точность «здание»" in current["source_note"]
    on_map = conn.execute(
        "SELECT type, COUNT(*) AS n FROM org WHERE version_id=? AND status='on_map' GROUP BY type",
        (first,),
    ).fetchall()
    found = {row["type"]: row["n"] for row in on_map}
    assert found["vuz"] >= 40
    assert found["suz"] >= 150
    assert found["company"] >= 2500
