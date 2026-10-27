"""Сборка data/contours/municipalities.gpkg из полигонов OSM admin_level=6.

Источник и лицензия описаны в docs/municipalities.md. Скрипт не ходит в сеть:
ему нужна уже скачанная папка GeoJson's/Regions. Упрощение около 20% делает
mapshaper с общей топологией, чтобы соседние границы не разъехались.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import box, mapping, shape
from shapely.ops import transform, unary_union
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parents[1]
CONTOURS = ROOT / "data" / "contours"
MAPSHAPER = Path("/tmp/ms/node_modules/.bin/mapshaper")


def _polygonal(geom):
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


def _antimeridian(geom):
    """Часть Чукотки в OSM лежит за 180°. Обрезаем её в полушарие карты, не склеивая через весь мир."""

    minx, _miny, maxx, _maxy = geom.bounds
    if maxx - minx <= 180 and -180 <= minx and maxx <= 180:
        return geom
    shifted = transform(lambda x, y, z=None: ((x + 360, y) if x < 0 else (x, y)), geom)
    clipped = shifted.intersection(box(-180, -85, 180, 85))
    return _polygonal(clipped)


def _points(geom) -> int:
    if geom is None or geom.is_empty:
        return 0
    return len(mapping(geom).get("coordinates", []).__repr__().split(",")) // 2 or 0


def _vertex_count(frame: gpd.GeoDataFrame) -> int:
    total = 0
    for geom in frame.geometry:
        if geom is None:
            continue
        total += sum(1 for _ in geom.exterior.coords) if geom.geom_type == "Polygon" else 0
        if geom.geom_type == "Polygon":
            total += sum(len(ring.coords) for ring in geom.interiors)
        elif geom.geom_type == "MultiPolygon":
            for part in geom.geoms:
                total += len(part.exterior.coords)
                total += sum(len(ring.coords) for ring in part.interiors)
    return total


def collect(source: Path) -> gpd.GeoDataFrame:
    records = []
    for path in sorted(source.rglob("*.geojson")):
        region = path.name.split("_", 1)[0]
        payload = json.loads(path.read_text(encoding="utf-8"))
        for feature in payload.get("features", []):
            props = feature.get("properties") or {}
            name = str(props.get("district") or "").strip()
            if not name:
                continue
            geom = _antimeridian(_polygonal(shape(feature["geometry"])))
            if geom is None or geom.is_empty:
                continue
            records.append({"name": name, "region_file": region, "geometry": geom})
    frame = gpd.GeoDataFrame(records, geometry="geometry", crs="EPSG:4326")
    return frame


def simplify(frame: gpd.GeoDataFrame, work: Path) -> gpd.GeoDataFrame:
    raw = work / "mo-raw.geojson"
    out = work / "mo-simple.geojson"
    frame.to_file(raw, driver="GeoJSON")
    before = _vertex_count(frame)
    if not MAPSHAPER.is_file():
        raise SystemExit(f"нет mapshaper: {MAPSHAPER}")
    subprocess.run(
        [
            str(MAPSHAPER),
            str(raw),
            "-clean",
            "-simplify",
            "weighted",
            "80%",
            "keep-shapes",
            "-clean",
            "-o",
            "format=geojson",
            str(out),
        ],
        check=True,
    )
    simplified = gpd.read_file(out)
    after = _vertex_count(simplified)
    print(f"вершины {before} -> {after} ({after / before:.3f})")
    return simplified


def _subjects() -> gpd.GeoDataFrame:
    frame = gpd.read_file(CONTOURS / "territories.gpkg", layer="territories")
    frame = frame[frame["kind"] != "settlement"].copy()
    return frame


def assign_subjects(frame: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    subjects = _subjects()
    subjects["geometry"] = [_polygonal(geom) for geom in subjects.geometry]
    geoms = list(subjects.geometry)
    from shapely.strtree import STRtree

    tree = STRtree(geoms)
    codes = []
    districts = []
    used: set[str] = set()
    for row in frame.itertuples(index=False):
        geom = _polygonal(row.geometry)
        best_i = None
        best_area = 0.0
        if geom is not None:
            for index in tree.query(geom):
                subject = geoms[int(index)]
                if subject is None or not subject.intersects(geom):
                    continue
                try:
                    area = subject.intersection(geom).area
                except Exception:
                    left = _polygonal(subject.buffer(0))
                    right = _polygonal(geom.buffer(0))
                    if left is None or right is None or not left.intersects(right):
                        continue
                    area = left.intersection(right).area
                if area > best_area:
                    best_area = area
                    best_i = int(index)
        if best_i is None:
            subject_code = ""
            district_code = ""
        else:
            subject_code = str(subjects.iloc[best_i]["code"] or "")
            district_code = str(subjects.iloc[best_i]["district_code"] or "")
        digest = hashlib.sha1(f"{row.region_file}\n{row.name}".encode()).hexdigest()[:12]
        code = f"mo-{digest}"
        while code in used:
            code += "x"
        used.add(code)
        codes.append(code)
        districts.append((subject_code, district_code))
    frame = frame.copy()
    frame["code"] = codes
    frame["subject_code"] = [item[0] for item in districts]
    frame["district_code"] = [item[1] for item in districts]
    frame["kind"] = "municipal"
    frame["geometry"] = [_polygonal(geom) for geom in frame.geometry]
    frame = frame[frame.geometry.notna()].copy()
    return frame[
        ["kind", "code", "name", "subject_code", "district_code", "region_file", "geometry"]
    ]


def build(source: Path, work: Path, reuse: bool = False) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    simple_path = work / "mo-simple.geojson"
    if reuse and simple_path.is_file():
        simplified = gpd.read_file(simple_path)
        print(f"берём готовое упрощение {simple_path}")
    else:
        collected = collect(source)
        print(f"полигонов {len(collected)}")
        simplified = simplify(collected, work)
    # mapshaper сохраняет поля. Имена могли стать name, если GeoJSON их так записал.
    if "name" not in simplified.columns and "district" in simplified.columns:
        simplified = simplified.rename(columns={"district": "name"})
    assigned = assign_subjects(simplified)
    target = CONTOURS / "municipalities.gpkg"
    if target.exists():
        target.unlink()
    assigned.to_file(target, layer="municipalities", driver="GPKG")
    matched = int((assigned["subject_code"] != "").sum())
    print(f"записано {len(assigned)}, с субъектом {matched}, файл {target}")
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--work", type=Path, default=Path("/tmp/mo-work"))
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()
    build(args.source, args.work, reuse=args.reuse)


if __name__ == "__main__":
    main()
