"""Порядок статусов ПР-22."""

import pytest

from agrokontur.domain.models import Org
from agrokontur.domain.status import choose_status, label, marker_label


def test_first_matching_status_wins():
    assert choose_status({"on_map", "no_house_number", "contour_conflict"}) == "no_house_number"
    assert choose_status({"on_map", "no_building"}) == "no_building"
    assert choose_status({"excluded", "on_map"}) == "excluded"
    assert choose_status({"rejected", "excluded"}) == "rejected"
    assert choose_status({"contour_conflict", "no_building"}) == "contour_conflict"
    assert choose_status({"on_map"}) == "on_map"


def test_coordinates_without_subject_are_not_blamed_on_the_geocoder():
    placed = Org(
        row_id="co-1",
        type="company",
        name="С точкой",
        address="ул. Полевая, д. 1, г. Нигде",
        status="no_building",
        lat=55.75,
        lon=37.62,
        subject_name="г. Нигде",
    )
    assert marker_label(placed) == "Субъект не сопоставлен"
    assert label(placed.status) == "Геокодер не дал здание"
    bare = Org(
        row_id="co-2",
        type="company",
        name="Без точки",
        address="Москва, ул. Полевая, д. 1",
        status="no_building",
        subject_code="77",
        subject_name="Москва",
    )
    assert marker_label(bare) == "Геокодер не дал здание"


def test_financial_conflict_is_not_a_marker_status():
    with pytest.raises(ValueError):
        choose_status({"conflict"})
