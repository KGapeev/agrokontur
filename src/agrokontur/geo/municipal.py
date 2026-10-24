"""Привязка точки компании к муниципальному округу и заливка по населению."""

from __future__ import annotations

import math
import re

from shapely.geometry import Point, mapping
from shapely.strtree import STRtree

from agrokontur.domain.models import Org
from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog, Territory, for_display
from agrokontur.geo.population_scale import POPULATION_SCALE, PopulationScale, ScaleStop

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


def map_areas(
    areas: list[Territory],
    matched: dict[str, int],
    enabled: bool,
    scale: PopulationScale = POPULATION_SCALE,
) -> tuple[dict, dict, list[dict[str, str]]]:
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
        paint = population_paint(matched.get(area.code), positives, scale)
        fill_props = dict(props)
        if paint is not None:
            fill_props["fill"] = paint.color
            fill_props["fill_opacity"] = paint.opacity
            fill_props["population"] = matched.get(area.code)
        fills.append({"type": "Feature", "properties": fill_props, "geometry": geometry})
    empty = {"type": "FeatureCollection", "features": []}
    legend = population_legend(positives, scale) if enabled else []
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


class PopulationPaint:
    """Цвет и прозрачность одного полигона. Оба числа приходят из шкалы."""

    __slots__ = ("color", "opacity")

    def __init__(self, color: str, opacity: float) -> None:
        self.color = color
        self.opacity = opacity


def population_color(
    value: int | None,
    positives: list[int],
    scale: PopulationScale = POPULATION_SCALE,
) -> str | None:
    paint = population_paint(value, positives, scale)
    return None if paint is None else paint.color


def population_paint(
    value: int | None,
    positives: list[int],
    scale: PopulationScale = POPULATION_SCALE,
) -> PopulationPaint | None:
    """Нет сведения — без заливки. Ноль и положительные значения красит шкала."""

    if value is None:
        return None
    if value <= 0:
        return PopulationPaint(scale.zero_color, scale.fill_opacity)
    if scale.mode == "thresholds":
        return _threshold_paint(value, scale)
    if scale.mode != "log":
        raise ValueError(f"POPULATION_SCALE.mode must be 'log' or 'thresholds', got {scale.mode!r}")
    return _log_paint(value, positives, scale)


def population_legend(
    positives: list[int],
    scale: PopulationScale = POPULATION_SCALE,
) -> list[dict[str, str]]:
    rows = [{"color": scale.zero_color, "label": scale.zero_label}]
    if scale.mode == "thresholds":
        for stop in sorted(scale.stops, key=lambda item: item.at):
            rows.append({"color": stop.color, "label": _label(stop.label, stop.at)})
    elif scale.mode == "log":
        rows.extend(_log_legend(positives, scale))
    else:
        raise ValueError(f"POPULATION_SCALE.mode must be 'log' or 'thresholds', got {scale.mode!r}")
    rows.append({"color": scale.unknown_swatch, "label": scale.unknown_label})
    return rows


def _log_paint(value: int, positives: list[int], scale: PopulationScale) -> PopulationPaint:
    if not positives or not scale.stops:
        return PopulationPaint(scale.flat_color, scale.fill_opacity)
    low = min(positives)
    high = max(positives)
    if high <= low:
        return PopulationPaint(scale.flat_color, scale.fill_opacity)
    span = math.log(high) - math.log(max(low, 1))
    if span <= 0:
        return PopulationPaint(scale.flat_color, scale.fill_opacity)
    ratio = (math.log(max(value, 1)) - math.log(max(low, 1))) / span
    return _interpolate(min(1.0, max(0.0, ratio)), scale)


def _log_legend(positives: list[int], scale: PopulationScale) -> list[dict[str, str]]:
    if not positives or not scale.stops:
        return []
    low = min(positives)
    high = max(positives)
    ordered = sorted(scale.stops, key=lambda item: item.at)
    if high <= low:
        return [{"color": scale.flat_color, "label": _label(ordered[0].label, low)}]
    rows = []
    for stop in ordered:
        value = _value_at(low, high, stop.at)
        rows.append({"color": stop.color, "label": _label(stop.label, value)})
    return rows


def _threshold_paint(value: int, scale: PopulationScale) -> PopulationPaint:
    if not scale.stops:
        return PopulationPaint(scale.flat_color, scale.fill_opacity)
    ordered = sorted(scale.stops, key=lambda item: item.at)
    chosen = ordered[0]
    for stop in ordered:
        if value >= stop.at:
            chosen = stop
    return _stop_paint(chosen, scale)


def _interpolate(ratio: float, scale: PopulationScale) -> PopulationPaint:
    ordered = sorted(scale.stops, key=lambda item: item.at)
    if ratio <= ordered[0].at:
        return _stop_paint(ordered[0], scale)
    if ratio >= ordered[-1].at:
        return _stop_paint(ordered[-1], scale)
    for left, right in zip(ordered, ordered[1:], strict=True):
        if left.at <= ratio <= right.at:
            span = right.at - left.at
            local = 0.0 if span <= 0 else (ratio - left.at) / span
            if local <= 1e-9:
                return _stop_paint(left, scale)
            if local >= 1 - 1e-9:
                return _stop_paint(right, scale)
            opacity = _mix_opacity(left, right, local, scale.fill_opacity)
            return PopulationPaint(_mix(left.color, right.color, local), opacity)
    return _stop_paint(ordered[-1], scale)


def _stop_paint(stop: ScaleStop, scale: PopulationScale) -> PopulationPaint:
    opacity = scale.fill_opacity if stop.opacity is None else stop.opacity
    return PopulationPaint(stop.color, opacity)


def _mix_opacity(left: ScaleStop, right: ScaleStop, ratio: float, fallback: float) -> float:
    start = fallback if left.opacity is None else left.opacity
    end = fallback if right.opacity is None else right.opacity
    return start + (end - start) * ratio


def _value_at(low: int, high: int, fraction: float) -> int:
    start = math.log(max(low, 1))
    end = math.log(max(high, 1))
    return int(round(math.exp(start + (end - start) * fraction)))


def _label(template: str, value: float) -> str:
    return (template or "{value}").replace("{value}", _people(value))


def _people(value: float) -> str:
    number = int(value) if float(value).is_integer() else value
    if isinstance(number, int):
        return f"{number:,}".replace(",", " ")
    return f"{number:,.1f}".replace(",", " ")


def _mix(start: str, end: str, ratio: float) -> str:
    left = _rgb(start)
    right = _rgb(end)
    parts = [round(left[index] + (right[index] - left[index]) * ratio) for index in range(3)]
    return "#" + "".join(f"{part:02X}" for part in parts)


def _rgb(color: str) -> tuple[int, int, int]:
    text = color.removeprefix("#")
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
