"""Диапазон численности и отбор территорий с организациями внутри полигона.

Ползунок и готовые классы описывают один и тот же полуинтервал [от, до).
«до 50 тыс.» — это правая граница 50 000, класс «50–100» в него не входит.
Численность неизвестна — территория в диапазон не попадает.
"""

from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import Point
from shapely.strtree import STRtree

from agrokontur.domain.models import Org
from agrokontur.geo.contours import Territory


@dataclass(frozen=True)
class PopulationBand:
    label: str
    lo: int
    hi: int | None


# Те же пороги, что у POPULATION_SCALE. Ноль входит в «до 1 тыс.».
BANDS: tuple[PopulationBand, ...] = (
    PopulationBand("до 1 тыс.", 0, 1_000),
    PopulationBand("1–5", 1_000, 5_000),
    PopulationBand("5–10", 5_000, 10_000),
    PopulationBand("10–25", 10_000, 25_000),
    PopulationBand("25–50", 25_000, 50_000),
    PopulationBand("50–100", 50_000, 100_000),
    PopulationBand("100–500", 100_000, 500_000),
    PopulationBand("от 500 тыс.", 500_000, None),
)

EDGE_LABELS: tuple[str, ...] = (
    "0",
    "1 тыс.",
    "5 тыс.",
    "10 тыс.",
    "25 тыс.",
    "50 тыс.",
    "100 тыс.",
    "500 тыс.",
    "и выше",
)
EDGE_VALUES: tuple[int | None, ...] = (0, 1_000, 5_000, 10_000, 25_000, 50_000, 100_000, 500_000, None)


def values_of(left: str, right: str) -> tuple[int, int | None]:
    """Подписи ползунка → границы. Правая граница не включается, «и выше» открыта."""

    start = EDGE_LABELS.index(left)
    end = EDGE_LABELS.index(right)
    if end < start:
        start, end = end, start
    lo = EDGE_VALUES[start]
    hi = EDGE_VALUES[end]
    return 0 if lo is None else lo, hi


def edge_pair(lo: int, hi: int | None) -> tuple[str, str]:
    def label(value: int | None) -> str:
        return EDGE_LABELS[EDGE_VALUES.index(value)]

    return label(lo), label(hi)


def _overlaps(band: PopulationBand, lo: int, hi: int | None) -> bool:
    if band.hi is not None and band.hi <= lo:
        return False
    if hi is not None and band.lo >= hi:
        return False
    return True


def bands_covering(lo: int, hi: int | None) -> list[str]:
    return [band.label for band in BANDS if _overlaps(band, lo, hi)]


def span_of(labels: list[str]) -> tuple[int, int | None]:
    """Выбранные классы схлопываются в один непрерывный диапазон."""

    chosen = [band for band in BANDS if band.label in set(labels)]
    if not chosen:
        return 0, 0
    lo = min(band.lo for band in chosen)
    if any(band.hi is None for band in chosen):
        return lo, None
    return lo, max(band.hi for band in chosen if band.hi is not None)


def filter_active(lo: int, hi: int | None) -> bool:
    return not (lo <= 0 and hi is None)


@dataclass
class PopulationCut:
    active: bool
    orgs: list[Org]
    areas: list[Territory]
    territories_seen: int
    territories_in: int
    territories_out: int
    orgs_seen: int
    orgs_in: int
    orgs_out: int

    @property
    def caption(self) -> str:
        if not self.active:
            return ""
        return (
            f"Фильтр населения: территорий {self.territories_in} из {self.territories_seen}, "
            f"вне фильтра {self.territories_out}. "
            f"Организаций {self.orgs_in} из {self.orgs_seen}, вне фильтра {self.orgs_out}."
        )


def areas_in_scope(
    selected: list[Territory],
    all_areas: list[Territory],
    *,
    active: bool,
    russia: bool,
) -> list[Territory]:
    """На всей России заливка включается только вместе с фильтром численности."""

    if selected or not active or not russia:
        return selected
    return all_areas


def _kept_areas(areas: list[Territory], matched: dict[str, int], lo: int, hi: int | None) -> list[Territory]:
    kept = []
    for area in areas:
        value = matched.get(area.code)
        if value is None:
            continue
        if value < lo:
            continue
        if hi is not None and value >= hi:
            continue
        if area.geom is None or area.geom.is_empty:
            continue
        kept.append(area)
    return kept


def _orgs_inside(orgs: list[Org], areas: list[Territory]) -> list[Org]:
    geoms = [area.geom for area in areas if area.geom is not None and not area.geom.is_empty]
    if not geoms:
        return []
    tree = STRtree(geoms)
    kept = []
    for org in orgs:
        if org.lat is None or org.lon is None:
            continue
        point = Point(float(org.lon), float(org.lat))
        for index in tree.query(point):
            geom = geoms[int(index)]
            if geom is not None and geom.covers(point):
                kept.append(org)
                break
    return kept


def apply_population_filter(
    orgs: list[Org],
    areas: list[Territory],
    matched: dict[str, int],
    lo: int,
    hi: int | None,
) -> PopulationCut:
    """Активный фильтр оставляет территории диапазона и организации с точкой внутри них."""

    seen_territories = len(areas)
    seen_orgs = len(orgs)
    if not filter_active(lo, hi):
        return PopulationCut(False, list(orgs), list(areas), seen_territories, seen_territories, 0, seen_orgs, seen_orgs, 0)
    kept_areas = _kept_areas(areas, matched, lo, hi)
    kept_orgs = _orgs_inside(orgs, kept_areas)
    return PopulationCut(
        active=True,
        orgs=kept_orgs,
        areas=kept_areas,
        territories_seen=seen_territories,
        territories_in=len(kept_areas),
        territories_out=seen_territories - len(kept_areas),
        orgs_seen=seen_orgs,
        orgs_in=len(kept_orgs),
        orgs_out=seen_orgs - len(kept_orgs),
    )
