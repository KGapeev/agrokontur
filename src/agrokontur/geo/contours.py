"""Чтение справочника контуров. Список субъектов в коде приложения не зашит."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache

import geopandas as gpd
from shapely.geometry import box, mapping
from shapely.ops import orient
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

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


@dataclass
class Catalog:
    subjects: list[Territory]
    settlements: list[Territory]
    districts: dict[str, str]

    def by_code(self, code: str) -> Territory | None:
        for item in self.subjects + self.settlements:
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


def _optional_geom(value) -> BaseGeometry | None:
    if value is None or value.is_empty:
        return None
    return value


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
    return Catalog(subjects, settlements, districts)


@lru_cache(maxsize=1)
def cached_catalog(stamp: float) -> Catalog:
    del stamp
    return load_catalog()


def catalog() -> Catalog:
    path = gpkg_path()
    return cached_catalog(path.stat().st_mtime)


def outline_and_mask(geoms: list[BaseGeometry]) -> tuple[dict, dict, list[list[float]] | None]:
    usable = [geom for geom in geoms if geom is not None and not geom.is_empty]
    empty = {"type": "FeatureCollection", "features": []}
    if not usable:
        return empty, empty, None
    union = unary_union(usable)
    outline = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(union)}]}
    world = box(-180, -85, 180, 85)
    # Внешнее кольцо против часовой, отверстие по часовой: иначе заливка карты
    # закрывает выбранный контур и оставляет открытым всё остальное.
    mask_geom = orient(world.difference(union), sign=1.0)
    mask = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(mask_geom)}]}
    minx, miny, maxx, maxy = union.bounds
    return outline, mask, [[minx, miny], [maxx, maxy]]
