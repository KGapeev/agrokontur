"""Привязка точки компании к муниципальному округу и заливка по населению."""

from __future__ import annotations

import math
import re

from shapely.geometry import Point, mapping
from shapely.strtree import STRtree

from agrokontur.domain.models import Org
from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog, Territory, for_display

_NAME_TOKENS = (
    "муниципальное образование город",
    "городской округ",
    "муниципальный округ",
    "муниципальный район",
    "муниципальное образование",
    "город",
    "зато",
    "район",
    "округ",
)
_REGION_TOKENS = (
    "автономный округ",
    "автономная область",
    "республика",
    "область",
    "край",
    "город",
)


def map_areas(areas: list[Territory], matched: dict[str, int], enabled: bool) -> tuple[dict, dict, list[dict[str, str]]]:
    """Линии МО и, если переключатель включён, заливка. Пустая численность не красится в ноль."""

    lines = []
    fills = []
    positives = [value for value in matched.values() if value > 0]
    for area in areas:
        if area.geom is None or area.geom.is_empty:
            continue
        shown = for_display(area.geom)
        if shown is None or shown.is_empty:
            continue
        geometry = mapping(shown.simplify(0.01, preserve_topology=True))
        props = {"code": area.code, "name": area.name}
        lines.append({"type": "Feature", "properties": props, "geometry": geometry})
        if not enabled:
            continue
        color = population_color(matched.get(area.code), positives)
        fill_props = dict(props)
        if color:
            fill_props["fill"] = color
            fill_props["population"] = matched.get(area.code)
        fills.append({"type": "Feature", "properties": fill_props, "geometry": geometry})
    empty = {"type": "FeatureCollection", "features": []}
    legend = population_legend(positives) if enabled else []
    return (
        {"type": "FeatureCollection", "features": fills} if fills else empty,
        {"type": "FeatureCollection", "features": lines} if lines else empty,
        legend,
    )


def assign_municipalities(orgs: list[Org], book: Catalog) -> None:
    """Точка внутри полигона МО. Чужой субъект не перебивает уже сопоставленный регион."""

    items = [item for item in book.municipalities if item.geom is not None and not item.geom.is_empty]
    if not items:
        return
    tree = STRtree([item.geom for item in items])
    for org in orgs:
        org.municipal_code = ""
        org.municipal_name = ""
        if org.lat is None or org.lon is None:
            continue
        point = Point(float(org.lon), float(org.lat))
        for index in tree.query(point):
            item = items[int(index)]
            if org.subject_code and item.subject_code and item.subject_code != org.subject_code:
                continue
            if item.geom is not None and item.geom.covers(point):
                org.municipal_code = item.code
                org.municipal_name = item.name
                break


def name_key(value: object) -> str:
    text = fold(value)
    for token in _NAME_TOKENS:
        text = text.replace(token, " ")
    text = re.sub(r"[^a-zа-я0-9]+", " ", text)
    return " ".join(text.split())


def region_key(value: object) -> str:
    text = fold(value).split(",")[0]
    for token in _REGION_TOKENS:
        text = text.replace(token, " ")
    text = re.sub(r"[^a-zа-я0-9()]+", " ", text)
    return " ".join(text.split())


def match_population(areas: list[Territory], rows: list[tuple[str, str, str, int]], book: Catalog) -> dict[str, int]:
    """Код МО → численность. Совпадение по региону и названию, без догадки при двух кандидатах."""

    subject_by_key: dict[str, str] = {}
    for subject in book.subjects:
        subject_by_key.setdefault(region_key(subject.name), subject.code)
    grouped: dict[str, list[tuple[str, int]]] = {}
    for _oktmo, name, region, population in rows:
        code = subject_by_key.get(region_key(region))
        if not code:
            continue
        grouped.setdefault(code, []).append((name_key(name), int(population)))
    matched: dict[str, int] = {}
    for area in areas:
        candidates = grouped.get(area.subject_code, [])
        key = name_key(area.name)
        if not key or not candidates:
            continue
        exact = [pop for other, pop in candidates if other == key]
        if len(exact) == 1:
            matched[area.code] = exact[0]
            continue
        if exact:
            continue
        loose = [pop for other, pop in candidates if _loose(key, other)]
        if len(loose) == 1:
            matched[area.code] = loose[0]
    return matched


def _loose(left: str, right: str) -> bool:
    if len(left) >= 5 and left in right:
        return True
    if len(right) >= 5 and right in left:
        return True
    return False


def population_color(value: int | None, positives: list[int]) -> str | None:
    """0 — серый. Дальше логарифм от зелёного к красному: численность отличается на порядки."""

    if value is None:
        return None
    if value <= 0:
        return "#E4E4E4"
    if not positives:
        return "#2F9E44"
    low = min(positives)
    high = max(positives)
    if high <= low:
        return "#2F9E44"
    span = math.log(high) - math.log(max(low, 1))
    if span <= 0:
        return "#2F9E44"
    ratio = (math.log(max(value, 1)) - math.log(max(low, 1))) / span
    ratio = min(1.0, max(0.0, ratio))
    if ratio < 0.5:
        return _mix("#7DCEA0", "#1E8C3A", ratio / 0.5)
    return _mix("#1E8C3A", "#E10600", (ratio - 0.5) / 0.5)


def population_legend(positives: list[int]) -> list[dict[str, str]]:
    rows = [{"color": "#E4E4E4", "label": "0 жителей"}]
    if not positives:
        rows.append({"color": "#FFFFFF", "label": "нет сведений"})
        return rows
    low = min(positives)
    high = max(positives)
    mid = int(round(math.exp((math.log(max(low, 1)) + math.log(max(high, 1))) / 2)))
    rows.append({"color": population_color(low, positives) or "#7DCEA0", "label": f"от {_people(low)}"})
    if low != high:
        rows.append({"color": population_color(mid, positives) or "#1E8C3A", "label": f"около {_people(mid)}"})
        rows.append({"color": population_color(high, positives) or "#E10600", "label": f"до {_people(high)}"})
    rows.append({"color": "#FFFFFF", "label": "нет сведений"})
    return rows


def _people(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _mix(start: str, end: str, ratio: float) -> str:
    left = _rgb(start)
    right = _rgb(end)
    parts = [round(left[index] + (right[index] - left[index]) * ratio) for index in range(3)]
    return "#" + "".join(f"{part:02X}" for part in parts)


def _rgb(color: str) -> tuple[int, int, int]:
    text = color.removeprefix("#")
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
