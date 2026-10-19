"""ПР-10, ПР-14, ПМ-16 на синтетических полигонах."""

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from agrokontur.domain.territory import coordinate_ok, covers_point, point_in_row_contour


def test_boundary_stays_with_the_row_subject():
    left = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    right = Polygon([(1, 0), (2, 0), (2, 1), (1, 1)])
    foreign = Polygon([(5, 5), (6, 5), (6, 6), (5, 6)])
    assert point_in_row_contour(0.5, 1, left, None) == "inside"
    assert point_in_row_contour(0.5, 1, right, None) == "inside"
    assert covers_point(0.5, 1, left) and covers_point(0.5, 1, right)
    assert point_in_row_contour(0.5, 1, foreign, None) == "conflict"


def test_island_and_hole():
    mainland = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    island = Polygon([(3, 3), (4, 3), (4, 4), (3, 4)])
    subject = unary_union([mainland, island])
    assert point_in_row_contour(3.5, 3.5, subject, None) == "inside"
    # Точка острова не лежит в прямоугольнике материка, но контур её принимает.
    assert not mainland.covers(Point(3.5, 3.5))
    ring = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)], holes=[[(1, 1), (2, 1), (2, 2), (1, 2)]])
    assert point_in_row_contour(1.5, 1.5, ring, None) == "conflict"
    assert point_in_row_contour(0.5, 0.5, ring, None) == "inside"


def test_settlement_polygon_can_reject_a_point_inside_the_subject():
    subject = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
    city = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    assert point_in_row_contour(0.5, 0.5, subject, city) == "inside"
    assert point_in_row_contour(3, 3, subject, city) == "conflict"


def test_chukotka_longitude_is_not_rejected_by_the_range_check():
    assert coordinate_ok(66.0, 179.0) is True
    assert coordinate_ok(66.0, 181.0) is False
    assert coordinate_ok(95.0, 100.0) is False
    assert point_in_row_contour(None, None, Polygon([(0, 0), (1, 0), (1, 1)]), None) == "bad_coordinate"
