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

_NAME_PHRASES = (
    "городское муниципальное образование",
    "муниципальное образование город",
    "городской округ",
    "муниципальный округ",
    "муниципальный район",
    "муниципальное образование",
    "город",
    "рабочий",
    "зато",
    "район",
    "округ",
    "рп",
)
_REGION_PHRASES = (
    "город федерального значения",
    "включая автономные округа",
    "автономный округ",
    "автономная область",
    "республика",
    "область",
    "край",
    "кузбасс",
    "город",
)
_REGION_ALIASES = {
    "чувашская": "чувашия",
    "г москва": "москва",
    "г санкт петербург": "санкт петербург",
    "г севастополь": "севастополь",
}
# Лишний токен меняет место: Усть-Абаканский — не Абакан.
# Короткий префикс, который меняет другое место: Усть-Абакан, Верхний Тагил.
# «красно» сюда не входит: иначе «Краснокаменск» не склеивается со своим районом.
_EXTRA_EXACT = {"усть", "верхний", "нижний", "малый", "большой", "новый", "старый"}
_EXTRA_PREFIX = ("усть", "верхне", "нижне", "ново", "старо", "северо", "южно", "западно", "восточно")
_ANCHOR = ("нижн", "верхн", "велик", "вышн")
_INFLECTION = {"", "а", "я", "о", "е", "и", "ы", "у", "ь", "й", "ка", "ки", "ок", "ин", "ов", "ск", "ий", "ия"}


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
        props = {"code": area.code, "name": area.name, "mo_kind": place_kind(area.name)}
        lines.append({"type": "Feature", "properties": props, "geometry": geometry})
        if not enabled:
            continue
        value = matched.get(area.code)
        paint = population_paint(value, positives, scale)
        fill_props = dict(props)
        if paint is not None and value is not None:
            fill_props["fill"] = paint.color
            fill_props["fill_opacity"] = paint.opacity
            fill_props["population"] = value
            fill_props["residents"] = value
            fill_props["residents_year"] = 2024
        else:
            # Нет сведения — штриховка. Ноль остаётся цветом нижнего класса, не штриховкой.
            fill_props["hatch"] = 1
            fill_props["residents"] = None
        fills.append({"type": "Feature", "properties": fill_props, "geometry": geometry})
    empty = {"type": "FeatureCollection", "features": []}
    counts = _legend_counts(areas, matched, scale) if enabled else None
    legend = population_legend(positives, scale, counts) if enabled else []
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
    text = _strip_words(fold(value), _NAME_PHRASES)
    text = re.sub(r"[^a-zа-я0-9]+", " ", text)
    return " ".join(token for token in text.split() if token != "г")


def region_key(value: object) -> str:
    text = _strip_words(fold(value).split(",")[0], _REGION_PHRASES)
    text = re.sub(r"[^a-zа-я0-9()]+", " ", text)
    key = " ".join(text.split())
    return _REGION_ALIASES.get(key, key)


def place_kind(value: object) -> str:
    """Городской округ и район не схлопываются в один ключ."""

    text = fold(value)
    if re.search(r"(?<![а-я])район(?![а-я])", text) or "муниципальный округ" in text:
        return "district"
    if "городской округ" in text or "городское муниципальное образование" in text or re.search(
        r"(?<![а-я])город(?![а-я])", text
    ):
        return "city"
    if re.search(r"(?<![а-я])зато(?![а-я])", text):
        return "city"
    return "plain"


def match_population(areas: list[Territory], rows: list[tuple[str, str, str, int]], book: Catalog) -> dict[str, int]:
    """Код МО → численность. Два одинаково подходящих кандидата не выбираются."""

    subject_by_key: dict[str, str] = {}
    for subject in book.subjects:
        subject_by_key.setdefault(region_key(subject.name), subject.code)
    grouped: dict[str, list[_Pop]] = {}
    for _oktmo, name, region, population in rows:
        if _aggregate_name(name):
            continue
        pop = _pop(name, int(population))
        if not pop.key:
            continue
        code = subject_by_key.get(region_key(region))
        if code:
            grouped.setdefault(f"s:{code}", []).append(pop)
        grouped.setdefault(f"f:{region_key(region)}", []).append(pop)
    matched: dict[str, int] = {}
    for area in areas:
        group = f"s:{area.subject_code}" if area.subject_code else f"f:{region_key(area.region_file)}"
        chosen = _pick(area.name, grouped.get(group, []))
        if chosen is not None:
            matched[area.code] = chosen
    return matched


class _Pop:
    __slots__ = ("key", "stems", "kind", "population")

    def __init__(self, key: str, stems: frozenset[str], kind: str, population: int) -> None:
        self.key = key
        self.stems = stems
        self.kind = kind
        self.population = population


def _pop(name: str, population: int) -> _Pop:
    key = name_key(name)
    stems = frozenset(_stem(token) for token in key.split() if token)
    return _Pop(key, stems, place_kind(name), population)


def _pick(area_name: str, candidates: list[_Pop]) -> int | None:
    key = name_key(area_name)
    if not key or not candidates:
        return None
    stems = frozenset(_stem(token) for token in key.split() if token)
    pool = _narrow(place_kind(area_name), candidates)
    chosen = _unique(pool, key, stems)
    if chosen is not None:
        return chosen
    if pool is not candidates:
        chosen = _unique(candidates, key, stems)
        if chosen is not None:
            return chosen
        return _anchored(candidates, stems)
    return _anchored(pool, stems)


def _narrow(kind: str, candidates: list[_Pop]) -> list[_Pop]:
    if kind == "district":
        same = [item for item in candidates if item.kind == "district"]
        return same or candidates
    if kind in {"city", "plain"}:
        cities = [item for item in candidates if item.kind == "city"]
        return cities or candidates
    return candidates


def _unique(candidates: list[_Pop], key: str, stems: frozenset[str]) -> int | None:
    exact = [item for item in candidates if item.key == key]
    if len(exact) == 1:
        return exact[0].population
    if len(exact) > 1:
        return None
    stemmed = [item for item in candidates if item.stems == stems and stems]
    if len(stemmed) == 1:
        return stemmed[0].population
    if len(stemmed) > 1:
        return None
    loose = [item for item in candidates if _stems_close(stems, item.stems)]
    if len(loose) == 1:
        return loose[0].population
    return None


def _stems_close(left: frozenset[str], right: frozenset[str], allow_anchor: bool = False) -> bool:
    if not left or not right or left == right:
        return False
    short, long = (left, right) if len(left) <= len(right) else (right, left)
    if min(len(token) for token in short) < 4:
        return False
    used: set[str] = set()
    for token in short:
        found = next((other for other in long if other not in used and _close_token(token, other)), None)
        if found is None:
            return False
        used.add(found)
    extras = [token for token in long if token not in used]
    if not extras:
        return True
    if allow_anchor:
        return all(_blocked_extra(token) and any(token.startswith(prefix) for prefix in _ANCHOR) for token in extras)
    return all(not _blocked_extra(token) for token in extras)


def _close_token(left: str, right: str) -> bool:
    if left == right:
        return True
    length = min(len(left), len(right))
    shared = 0
    while shared < length and left[shared] == right[shared]:
        shared += 1
    if shared < 4:
        return False
    return left[shared:] in _INFLECTION and right[shared:] in _INFLECTION


def _blocked_extra(token: str) -> bool:
    if token in _EXTRA_EXACT:
        return True
    return any(token.startswith(prefix) for prefix in _EXTRA_PREFIX)


def _anchored(candidates: list[_Pop], stems: frozenset[str]) -> int | None:
    """«Новгород» внутри одного субъекта — это «Нижний Новгород», если второй такой нет."""

    hits = [item for item in candidates if _stems_close(stems, item.stems, allow_anchor=True)]
    if len(hits) == 1:
        return hits[0].population
    return None


def _stem(token: str) -> str:
    for suffix in ("ский", "ская", "ское", "цкой", "цкая", "цкое"):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def _aggregate_name(value: object) -> bool:
    text = fold(value)
    return any(
        phrase in text
        for phrase in (
            "область",
            "край",
            "республика",
            "автономный округ",
            "автономная область",
            "федерального значения",
            "российская федерация",
        )
    )


def _strip_words(text: str, phrases: tuple[str, ...]) -> str:
    for phrase in phrases:
        text = re.sub(rf"(?<![0-9a-zа-я]){re.escape(phrase)}(?![0-9a-zа-я])", " ", text)
    return text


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
    counts: dict | None = None,
) -> list[dict[str, str]]:
    def counted(label: str, key) -> str:
        if not counts or key not in counts:
            return label
        return f"{label} · {counts[key]} МО"

    if scale.mode == "thresholds":
        rows = []
        for stop in sorted(scale.stops, key=lambda item: item.at, reverse=True):
            rows.append({"color": stop.color, "label": counted(_label(stop.label, stop.at), stop.at)})
        rows.append({"color": scale.zero_color, "label": counted(scale.zero_label, 0)})
    elif scale.mode == "log":
        rows = [{"color": scale.zero_color, "label": scale.zero_label}]
        rows.extend(_log_legend(positives, scale))
    else:
        raise ValueError(f"POPULATION_SCALE.mode must be 'log' or 'thresholds', got {scale.mode!r}")
    rows.append({"color": scale.unknown_swatch, "label": counted(scale.unknown_label, None), "pattern": "hatch"})
    return rows


def _legend_counts(areas: list[Territory], matched: dict[str, int], scale: PopulationScale) -> dict:
    counts: dict = {}
    for area in areas:
        value = matched.get(area.code)
        if value is None:
            key = None
        elif value <= 0:
            key = 0
        else:
            key = scale.stops[0].at
            for stop in scale.stops:
                if value >= stop.at:
                    key = stop.at
        counts[key] = counts.get(key, 0) + 1
    return counts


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
