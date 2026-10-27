"""Контур читается из файла. Точка острова и учебный полигон покрываются геометрией, не прямоугольником."""

from shapely.geometry import Point, shape

from agrokontur.domain.territory import covers_point
from agrokontur.geo.contours import UNAPPROVED, catalog, outline_and_mask


def test_catalog_reads_subjects_and_example():
    book = catalog()
    assert "Калининградская область" not in UNAPPROVED
    assert book.match_subject("Калининградская область") is not None
    assert book.by_code("example-krai") is not None
    city = book.by_code("example-city")
    assert city is not None and covers_point(40.35, -9.70, city.geom)
    assert covers_point(40.35, -9.70, book.by_code("example-krai").geom)
    village = book.by_code("selo-polevoe")
    assert village is not None and village.geom is None


def test_multipolygon_part_and_kaliningrad_are_inside():
    book = catalog()
    multi = next(item for item in book.subjects if item.geom is not None and item.geom.geom_type == "MultiPolygon")
    part = multi.geom.geoms[-1]
    point = part.representative_point()
    assert covers_point(point.y, point.x, multi.geom)
    kaliningrad = book.match_subject("Калининградская область")
    assert kaliningrad is not None
    sample = kaliningrad.geom.representative_point()
    assert covers_point(sample.y, sample.x, kaliningrad.geom)
    chukotka = book.match_subject("Чукотский автономный округ")
    assert chukotka is not None
    _minx, _miny, maxx, _maxy = chukotka.geom.bounds
    assert 170 < maxx <= 180
    assert not covers_point(0, 0, kaliningrad.geom)
    assert Point(-9.7, 40.35).within(book.by_code("example-krai").geom)


def test_every_federal_district_outlines_as_a_layer():
    from agrokontur.domain.models import Filters
    from agrokontur.ui.view import build_slice, resolve_territory

    book = catalog()
    codes = ["central", "northwest", "south", "north_caucasus", "volga", "ural", "siberia", "far_east"]
    for code in codes:
        _selection, geoms, token, title, note = resolve_territory(book, code, None, None)
        outline, mask, bounds = outline_and_mask(geoms)
        assert outline["features"], code
        geom = shape(outline["features"][0]["geometry"])
        assert geom.is_valid and not geom.is_empty, code
        minx, _miny, maxx, _maxy = geom.bounds
        assert 0 < maxx - minx < 120, (code, minx, maxx)
        assert mask["features"], code
        assert bounds
        view = build_slice(
            [],
            [],
            _selection,
            Filters(),
            geoms=geoms,
            fit_token=token,
            territory_name=title,
            contour_note=note,
            show_revenue=False,
            show_profit=False,
            show_headcount=False,
        )
        assert view.outline["features"], code
        assert view.mask["features"], code


def test_mask_covers_outside_and_leaves_the_subject_open():
    geom = catalog().by_code("example-krai").geom
    _outline, mask, bounds = outline_and_mask([geom])
    cover = shape(mask["features"][0]["geometry"])
    assert not cover.covers(Point(-9.5, 40.5))
    assert cover.covers(Point(37.6, 55.7))
    assert bounds == [[-10.0, 40.0], [-9.0, 41.0]]
