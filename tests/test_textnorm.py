"""ПР-25."""

from agrokontur.domain.models import Org
from agrokontur.domain.textnorm import fold, fold_settlement, search


def _org(name: str, address: str, inn: str | None = None) -> Org:
    return Org(row_id="x", type="company", name=name, address=address, status="on_map", inn=inn)


def test_fold_yo_case_and_spaces():
    assert fold("  Ёлка   Поле  ") == "елка поле"


def test_rostov_is_not_rostov_on_don():
    assert fold_settlement("г. Ростов") == "ростов"
    assert fold_settlement("Ростов-на-Дону") == "ростов-на-дону"
    assert fold_settlement("г. Ростов") != fold_settlement("Ростов-на-Дону")
    assert fold_settlement("пгт. Звёздный") == "звездный"
    assert fold_settlement("село Полевое") == "полевое"


def test_short_digits_do_not_search_inn():
    org = _org("Альфа", "Примерск, ул. Полевая, д. 5", "7700000010")
    assert search("10", org) is False
    assert search("0001", org) is False
    assert search("7700", org) is True


def test_digit_query_does_not_open_house_number():
    house = _org("Бета", "Примерск, ул. Полевая, д. 7700", "5000000020")
    assert search("7700", house) is False
    assert search("10", _org("Дом", "Примерск, ул. Полевая, д. 10", "7700000010")) is True


def test_letters_search_name_and_inn_prefix_inside_query():
    org = _org("Альфа", "Примерск, ул. Элеваторная, д. 4", "7700000010")
    assert search("альфа", org) is True
    assert search("элеватор", org) is True
    assert search("нет такого", org) is False
    assert search("склад 7700", org) is True
