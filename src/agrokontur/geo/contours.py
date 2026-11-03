"""Чтение справочника контуров. Список субъектов в коде приложения не зашит."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from functools import lru_cache

import geopandas as gpd
from shapely.geometry import box, mapping
from shapely.geometry.base import BaseGeometry
from shapely.ops import orient, transform, unary_union
from shapely.validation import make_valid

from agrokontur.config import contours_dir, gpkg_path
from agrokontur.domain.textnorm import fold

UNAPPROVED = "справочник контуров не утверждён"


@dataclass
class Territory:
    kind: str
    code: str
    name: str
    subject_code: str
    district_code: str
    geom: BaseGeometry | None
    region_file: str = ""


@dataclass
class Catalog:
    subjects: list[Territory]
    settlements: list[Territory]
    districts: dict[str, str]
    municipalities: list[Territory] = field(default_factory=list)
    _unions: dict[str, BaseGeometry] = field(default_factory=dict, repr=False)

    def by_code(self, code: str) -> Territory | None:
        for item in self.subjects + self.settlements + self.municipalities:
            if item.code == code:
                return item
        return None

    def match_subject(self, name: str) -> Territory | None:
        folded = fold(name)
        for item in self.subjects:
            if fold(item.name) == folded:
                return item
        return None

    def subjects_of(self, district_code: str) -> list[Territory]:
        return [item for item in self.subjects if item.district_code == district_code and item.geom is not None and not item.geom.is_empty]

    def settlements_of(self, subject_code: str) -> list[Territory]:
        return [item for item in self.settlements if item.subject_code == subject_code]

    def municipalities_of(self, subject_code: str) -> list[Territory]:
        return [
            item
            for item in self.municipalities
            if item.subject_code == subject_code and item.geom is not None and not item.geom.is_empty
        ]

    def district_geom(self, district_code: str) -> BaseGeometry | None:
        cached = self._unions.get(district_code)
        if cached is not None:
            return cached
        parts = [item.geom for item in self.subjects_of(district_code)]
        union = safe_union(parts)
        if union is not None:
            self._unions[district_code] = union
        return union


def _optional_geom(value) -> BaseGeometry | None:
    if value is None or value.is_empty:
        return None
    return polygonal(value)


def polygonal(geom: BaseGeometry | None) -> BaseGeometry | None:
    """Оставляет полигон. Невалидное кольцо чинится до объединения, иначе GEOS рвёт округ."""

    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    if geom.geom_type == "GeometryCollection":
        parts = [part for part in geom.geoms if part.geom_type in {"Polygon", "MultiPolygon"} and not part.is_empty]
        if not parts:
            return None
        geom = unary_union(parts)
    if geom.geom_type not in {"Polygon", "MultiPolygon"} or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    return geom


def for_display(geom: BaseGeometry | None) -> BaseGeometry | None:
    """Чукотка за 180° хранится с отрицательной долготой. Для обводки переносим её к востоку, не разрывая округ через весь мир.

    Точку компании по-прежнему проверяют исходной геометрией: координаты в файле остаются в диапазоне −180…180.
    """

    geom = polygonal(geom)
    if geom is None:
        return None
    minx, _miny, maxx, _maxy = geom.bounds
    crosses = minx < 0 < maxx and maxx > 150 and (maxx - minx) > 180
    eastern_tail = maxx < 0 and minx <= -150
    if not crosses and not eastern_tail:
        return geom

    def shift(x, y, z=None):
        return (x + 360, y) if x < 0 else (x, y)

    return polygonal(transform(shift, geom))


def safe_union(geoms: list[BaseGeometry | None]) -> BaseGeometry | None:
    """Объединение субъектов округа. По одному, если общая склейка снова упирается в топологию."""

    usable = []
    for geom in geoms:
        fixed = for_display(geom)
        if fixed is not None and not fixed.is_empty:
            usable.append(fixed)
    if not usable:
        return None
    try:
        union = unary_union(usable)
    except Exception:
        union = usable[0]
        for geom in usable[1:]:
            try:
                union = union.union(geom)
            except Exception:
                left = polygonal(union.buffer(0))
                right = polygonal(geom.buffer(0))
                if left is None:
                    union = right
                elif right is None:
                    continue
                else:
                    union = left.union(right)
    return polygonal(union)


def load_catalog() -> Catalog:
    path = gpkg_path()
    frame = gpd.read_file(path, layer="territories")
    subjects: list[Territory] = []
    settlements: list[Territory] = []
    for row in frame.itertuples(index=False):
        item = Territory(
            kind=row.kind,
            code=row.code,
            name=row.name,
            subject_code=row.subject_code or "",
            district_code=row.district_code or "",
            geom=_optional_geom(row.geometry),
        )
        if item.kind == "settlement":
            settlements.append(item)
        else:
            subjects.append(item)
    extra = contours_dir() / "settlements.csv"
    if extra.is_file():
        with extra.open(encoding="utf-8") as handle:
            for raw in csv.DictReader(handle):
                if any(item.code == raw["code"] for item in settlements):
                    continue
                settlements.append(
                    Territory(raw.get("kind", "settlement"), raw["code"], raw["name"], raw["subject_code"], "", None)
                )
    districts: dict[str, str] = {}
    with (contours_dir() / "districts.csv").open(encoding="utf-8") as handle:
        for raw in csv.DictReader(handle):
            districts[raw["district_code"]] = raw["name"]
    subjects.sort(key=lambda item: item.name)
    municipalities = _load_municipalities()
    _bind_unassigned(municipalities, subjects)
    return Catalog(subjects, settlements, districts, municipalities)


@lru_cache(maxsize=1)
def cached_catalog(stamp: float) -> Catalog:
    del stamp
    return load_catalog()


def catalog() -> Catalog:
    path = gpkg_path()
    stamp = path.stat().st_mtime
    extra = contours_dir() / "municipalities.gpkg"
    if extra.is_file():
        stamp += extra.stat().st_mtime
    return cached_catalog(stamp)


def _load_municipalities() -> list[Territory]:
    path = contours_dir() / "municipalities.gpkg"
    if not path.is_file():
        return []
    frame = gpd.read_file(path, layer="municipalities")
    items: list[Territory] = []
    for row in frame.itertuples(index=False):
        items.append(
            Territory(
                kind="municipal",
                code=str(row.code),
                name=str(row.name),
                subject_code=str(row.subject_code or ""),
                district_code=str(row.district_code or ""),
                geom=_optional_geom(row.geometry),
                region_file=str(getattr(row, "region_file", "") or ""),
            )
        )
    items.sort(key=lambda item: item.name)
    return items


def _bind_unassigned(items: list[Territory], subjects: list[Territory]) -> None:
    """Полигон МО без субъекта (Крым в старой сборке) берёт код по имени файла региона."""

    by_name: dict[str, Territory] = {}
    for subject in subjects:
        by_name.setdefault(fold(subject.name), subject)
    for item in items:
        if item.subject_code or not item.region_file:
            continue
        subject = by_name.get(fold(item.region_file))
        if subject is None:
            continue
        item.subject_code = subject.code
        if not item.district_code:
            item.district_code = subject.district_code


def outline_and_mask(geoms: list[BaseGeometry]) -> tuple[dict, dict, list[list[float]] | None]:
    union = safe_union(geoms)
    empty = {"type": "FeatureCollection", "features": []}
    if union is None or union.is_empty:
        return empty, empty, None
    outline = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(union)}]}
    world = box(-180, -85, 180, 85)
    # Внешнее кольцо против часовой, отверстие по часовой: иначе заливка карты
    # закрывает выбранный контур и оставляет открытым всё остальное.
    mask_geom = orient(world.difference(union), sign=1.0)
    mask = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(mask_geom)}]}
    minx, miny, maxx, maxy = union.bounds
    return outline, mask, [[minx, miny], [maxx, maxy]]
