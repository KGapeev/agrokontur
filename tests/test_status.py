"""Порядок статусов ПР-22."""

import pytest

from agrokontur.domain.status import choose_status


def test_first_matching_status_wins():
    assert choose_status({"on_map", "no_house_number", "contour_conflict"}) == "no_house_number"
    assert choose_status({"on_map", "no_building"}) == "no_building"
    assert choose_status({"excluded", "on_map"}) == "excluded"
    assert choose_status({"rejected", "excluded"}) == "rejected"
    assert choose_status({"contour_conflict", "no_building"}) == "contour_conflict"
    assert choose_status({"on_map"}) == "on_map"


def test_financial_conflict_is_not_a_marker_status():
    with pytest.raises(ValueError):
        choose_status({"conflict"})
