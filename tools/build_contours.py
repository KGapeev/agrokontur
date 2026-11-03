"""Сборка data/contours/territories.gpkg из выгрузки границ.

Приложение этот список субъектов не вшивает: оно читает готовый GeoPackage.
Источник первой сборки — публичный GeoJSON административных границ России
(набор click_that_hood, поля name / name_latin). Шесть субъектов, которых в том
файле нет, дописываются из source/new_subjects.geojson. Справочник не утверждён
владельцем продукта, поэтому в интерфейсе остаётся пометка.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parents[1]
CONTOURS = ROOT / "data" / "contours"
SOURCE = CONTOURS / "source" / "russia.geojson"
EXTRA = CONTOURS / "source" / "new_subjects.geojson"


def _code(latin: str, name: str) -> str:
    raw = (latin or name).strip().lower()
    out = []
    for char in raw:
        if char.isalnum():
            out.append(char)
        else:
            out.append("-")
    code = "".join(out).strip("-")
    while "--" in code:
        code = code.replace("--", "-")
    return code or "subject"


def _extra_records(taken: set[str]) -> list[dict]:
    """Шесть субъектов, которых нет в исходном russia.geojson. Округ записан в файле."""

    if not EXTRA.is_file():
        return []
    frame = gpd.read_file(EXTRA)
    records = []
    for row in frame.itertuples(index=False):
        code = str(row.code)
        if code in taken:
            raise SystemExit(f"код субъекта уже занят: {code}")
        taken.add(code)
        # Округ в subject_district.csv главнее поля в geojson, если имя там есть.
        district = row.district_code
        csv_path = CONTOURS / "subject_district.csv"
        if csv_path.is_file():
            import csv as _csv

            with csv_path.open(encoding="utf-8") as handle:
                for raw in _csv.DictReader(handle):
                    if raw["name"] == row.name and raw.get("district_code"):
                        district = raw["district_code"]
                        break
        records.append(
            {
                "kind": "subject",
                "code": code,
                "name": row.name,
                "subject_code": "",
                "district_code": district,
                "geometry": row.geometry,
            }
        )
    return records


def build(source: Path = SOURCE) -> Path:
    if not source.is_file():
        raise SystemExit(f"нет файла границ: {source}")
    frame = gpd.read_file(source)
    mapping = {}
    with (CONTOURS / "subject_district.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            mapping[row["name"]] = row["district_code"]
    missing = sorted(set(frame["name"]) - set(mapping))
    if missing:
        raise SystemExit("нет округа для: " + ", ".join(missing))
    frame = frame.to_crs(4326)
    records = []
    for row in frame.itertuples(index=False):
        records.append(
            {
                "kind": "subject",
                "code": _code(getattr(row, "name_latin", ""), row.name),
                "name": row.name,
                "subject_code": "",
                "district_code": mapping[row.name],
                "geometry": row.geometry,
            }
        )
    records.extend(_extra_records(taken={item["code"] for item in records}))
    # Учебный субъект приложения В. Полигон лежит вне России, чтобы не спорить с боевым контуром.
    krai = Polygon([(-10, 40), (-9, 40), (-9, 41), (-10, 41)])
    city = Polygon([(-9.8, 40.2), (-9.4, 40.2), (-9.4, 40.6), (-9.8, 40.6)])
    records.append(
        {
            "kind": "subject",
            "code": "example-krai",
            "name": "Примерский край",
            "subject_code": "",
            "district_code": "example",
            "geometry": krai,
        }
    )
    records.append(
        {
            "kind": "settlement",
            "code": "example-city",
            "name": "Примерск",
            "subject_code": "example-krai",
            "district_code": "",
            "geometry": city,
        }
    )
    # Населённый пункт без полигона хранится отдельной строкой справочника settlements.csv.
    # Пустая геометрия в слое полигонов ломает часть читателей, поэтому её здесь нет.
    table = gpd.GeoDataFrame(pd.DataFrame(records), geometry="geometry", crs="EPSG:4326")
    target = CONTOURS / "territories.gpkg"
    if target.exists():
        target.unlink()
    table.to_file(target, layer="territories", driver="GPKG")
    print(f"записано {len(table)} контуров в {target}")
    return target


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE
    build(source)
