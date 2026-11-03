"""89 субъектов, шесть новых — в Южном федеральном округе."""

from pathlib import Path

from agrokontur.domain.territory import covers_point
from agrokontur.geo.contours import catalog
from agrokontur.geo.municipal import match_population
from agrokontur.ingest.population import read_population_file
from agrokontur.ingest.subjects import resolve_subject

ROOT = Path(__file__).resolve().parents[1]
NEW = {
    "Республика Крым": "republic-of-crimea",
    "Севастополь": "sevastopol",
    "Донецкая Народная Республика": "donetsk-peoples-republic",
    "Луганская Народная Республика": "luhansk-peoples-republic",
    "Запорожская область": "zaporizhzhia-oblast",
    "Херсонская область": "kherson-oblast",
}


def test_russia_has_89_subjects_and_the_six_are_southern():
    book = catalog()
    real = [item for item in book.subjects if item.code != "example-krai"]
    assert len(real) == 89
    assert all(item.geom is not None and item.geom.is_valid and not item.geom.is_empty for item in real)
    south = {item.name for item in book.subjects_of("south")}
    assert set(NEW) <= south
    for name, code in NEW.items():
        subject = book.match_subject(name)
        assert subject is not None and subject.code == code
        assert subject.district_code == "south"
        point = subject.geom.representative_point()
        assert covers_point(point.y, point.x, subject.geom)


def test_crimea_and_sevastopol_are_separate_and_cities_fall_inside():
    book = catalog()
    crimea = book.match_subject("Республика Крым")
    sevastopol = book.match_subject("Севастополь")
    assert covers_point(44.95, 34.10, crimea.geom)
    assert not covers_point(44.95, 34.10, sevastopol.geom)
    assert covers_point(44.60, 33.52, sevastopol.geom)
    assert not covers_point(44.60, 33.52, crimea.geom)
    assert crimea.geom.intersection(sevastopol.geom).area < 0.001
    rostov = book.match_subject("Ростовская область")
    donetsk = book.by_code("donetsk-peoples-republic")
    assert donetsk.geom.intersection(rostov.geom).area < 0.01


def test_addresses_of_the_new_subjects_do_not_steal_neighbours():
    book = catalog()
    cases = {
        "Крым респ., г. Симферополь, ул. Ленина, д. 1": "Республика Крым",
        "Краснодарский край, м.р-н Крымский, с. Киевское, ул. Победы, д. 1": "Краснодарский край",
        "Донецкая Народная респ., г. Донецк, ул. Артёма, д. 1": "Донецкая Народная Республика",
        "Ростовская область, г. Донецк, ул. Ленина, д. 1": "Ростовская область",
        "г. Севастополь, ул. Ленина, д. 1": "Севастополь",
        "Белгородская обл., г. Губкин, ул. Севастопольская, д. 2": "Белгородская область",
        "Запорожская обл., г. Мелитополь, ул. Кирова, д. 1": "Запорожская область",
        "Камчатский кр., с. Запорожье, ул. Колхозная, д. 1": "Камчатский край",
        "Херсонская обл., м.о. Каховский, ул. Полевая, д. 1": "Херсонская область",
        "Луганская Народная респ., г. Луганск, ул. Ленина, д. 1": "Луганская Народная Республика",
        "ЛНР, г. Луганск, ул. Ленина, д. 1": "Луганская Народная Республика",
        "Донецкая обл., г. Макеевка, ул. Ленина, д. 1": "Донецкая Народная Республика",
        "Луганская обл., г. Алчевск, ул. Ленина, д. 1": "Луганская Народная Республика",
        "Республика Крым, г. Севастополь, ул. Ленина, д. 1": "Севастополь",
    }
    for address, name in cases.items():
        found = resolve_subject(address, book)
        assert found is not None and found.name == name, address
    street = resolve_subject("г. Краснодар, ул. Крым, д. 3", book)
    assert street is None or street.name == "Краснодарский край"


def test_crimea_municipalities_are_linked_and_take_population():
    book = catalog()
    crimea = book.match_subject("Республика Крым")
    areas = book.municipalities_of(crimea.code)
    assert len(areas) >= 20
    assert all(item.district_code == "south" for item in areas)
    rows = read_population_file(ROOT / "data" / "raw" / "naselenie_mo_2024.csv")
    matched = match_population(areas, rows, book)
    assert len(matched) >= 15
    assert book.municipalities_of("sevastopol") == []
    assert covers_point(44.95, 34.10, crimea.geom)
