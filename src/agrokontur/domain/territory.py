"""ПР-10 и ПР-14. Точка на границе внутри: предикат покрытия, не прямоугольник охвата."""

from __future__ import annotations

from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry


def coordinate_ok(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    try:
        latitude = float(lat)
        longitude = float(lon)
    except (TypeError, ValueError):
        return False
    # Чукотка остаётся допустимой: ломает её прямоугольная нарезка, не эти пределы.
    return -90 <= latitude <= 90 and -180 <= longitude <= 180


def covers_point(lat: float, lon: float, geom: BaseGeometry | None) -> bool:
    if geom is None or geom.is_empty:
        return False
    return bool(geom.covers(Point(float(lon), float(lat))))


def point_in_row_contour(
    lat: float | None,
    lon: float | None,
    subject_geom: BaseGeometry | None,
    settlement_geom: BaseGeometry | None = None,
) -> str:
    """Возвращает inside, conflict, no_contour или bad_coordinate.

    Общая граница двух субъектов остаётся меткой субъекта строки, если его
    полигон покрывает точку. Точка в полости или на острове считается по
    геометрии, а не по описывающему прямоугольнику.
    """

    if not coordinate_ok(lat, lon):
        return "bad_coordinate"
    if subject_geom is None or subject_geom.is_empty:
        return "no_contour"
    assert lat is not None and lon is not None
    if not covers_point(lat, lon, subject_geom):
        return "conflict"
    if settlement_geom is not None and not settlement_geom.is_empty:
        if not covers_point(lat, lon, settlement_geom):
            return "conflict"
    return "inside"
