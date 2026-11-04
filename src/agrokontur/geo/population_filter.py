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


# Те же пороги, что у легенды. Ноль — отдельный класс, «до 1 тыс.» начинается с одного жителя.
# Подписи совпадают с легендой: «1–5 тыс.», не короткое «1–5».
BANDS: tuple[PopulationBand, ...] = (
    PopulationBand("0 — не живут", 0, 1),
    PopulationBand("до 1 тыс.", 1, 1_000),
    PopulationBand("1–5 тыс.", 1_000, 5_000),
    PopulationBand("5–10 тыс.", 5_000, 10_000),
    PopulationBand("10–25 тыс.", 10_000, 25_000),
    PopulationBand("25–50 тыс.", 25_000, 50_000),
    PopulationBand("50–100 тыс.", 50_000, 100_000),
    PopulationBand("100–500 тыс.", 100_000, 500_000),
    PopulationBand("от 500 тыс.", 500_000, None),
)

EDGE_LABELS: tuple[str, ...] = (
    "0",
    "1 чел.",
    "1 тыс.",
    "5 тыс.",
    "10 тыс.",
    "25 тыс.",
    "50 тыс.",
    "100 тыс.",
    "500 тыс.",
    "и выше",
)
EDGE_VALUES: tuple[int | None, ...] = (0, 1, 1_000, 5_000, 10_000, 25_000, 50_000, 100_000, 500_000, None)


def values_of(left: str, right: str) -> tuple[int, int | None]:
    """Подписи ползунка → границы. Правая граница не включается, «и выше» открыта.

    Оба конца на «и выше» — это класс «от 500 тыс.», а не вся шкала.
    """

    start = EDGE_LABELS.index(left)
    end = EDGE_LABELS.index(right)
    if end < start:
        start, end = end, start
    lo = EDGE_VALUES[start]
    hi = EDGE_VALUES[end]
    if lo is None:
        lo = 500_000
    return lo, hi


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
    """Выбранные классы схлопываются в один непрерывный диапазон.

    Пустой выбор снимает фильтр: иначе карточки обнуляются без пояснения.
    """

    chosen = [band for band in BANDS if band.label in set(labels)]
    if not chosen:
        return 0, None
    lo = min(band.lo for band in chosen)
    if any(band.hi is None for band in chosen):
        return lo, None
    return lo, max(band.hi for band in chosen if band.hi is not None)


def filter_active(lo: int, hi: int | None) -> bool:
    return not (lo <= 0 and hi is None)


# Единственный переключатель заливки при суженном фильтре.
# Владелец оставил заливку МО на России и в ФО даже при выключенном «Население».
# Спецификация дизайнера, где на этих уровнях заливка недоступна, этим решением изменена.
FILL_WHEN_NARROWED = True


def show_population_fill(toggle_on: bool, filter_narrowed: bool) -> bool:
    if filter_narrowed and FILL_WHEN_NARROWED:
        return True
    return bool(toggle_on)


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
    areas_out_of_range: int = 0
    areas_no_data: int = 0
    orgs_no_coordinates: int = 0
    orgs_no_mo_polygons: int = 0
    orgs_mo_no_data: int = 0
    orgs_out_of_range: int = 0

    @property
    def caption(self) -> str:
        if not self.active:
            return ""
        return (
            f"Фильтр населения: территорий {self.territories_in} из {self.territories_seen}, "
            f"вне фильтра {self.territories_out} "
            f"(вне диапазона {self.areas_out_of_range}, без данных о населении {self.areas_no_data}). "
            f"Организаций {self.orgs_in} из {self.orgs_seen}, вне фильтра {self.orgs_out} "
            f"(без координат {self.orgs_no_coordinates}, "
            f"субъект без полигонов МО {self.orgs_no_mo_polygons}, "
            f"МО без данных о населении {self.orgs_mo_no_data}, "
            f"вне диапазона {self.orgs_out_of_range})."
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


def subjects_without_mo(book, subject_codes: set[str] | None) -> set[str]:
    if subject_codes is None:
        codes = [item.code for item in book.subjects if item.code != "example-krai"]
    else:
        codes = subject_codes
    return {code for code in codes if not book.municipalities_of(code)}


def _dropped_buckets(
    orgs: list[Org],
    kept_ids: set[str],
    areas: list[Territory],
    matched: dict[str, int],
    without_mo: set[str],
) -> tuple[int, int, int, int]:
    empty = [area.geom for area in areas if matched.get(area.code) is None and area.geom is not None and not area.geom.is_empty]
    tree = STRtree(empty) if empty else None
    no_coordinates = no_polygons = no_data = out_of_range = 0
    for org in orgs:
        if org.row_id in kept_ids:
            continue
        if org.lat is None or org.lon is None:
            no_coordinates += 1
            continue
        if org.subject_code in without_mo:
            no_polygons += 1
            continue
        point = Point(float(org.lon), float(org.lat))
        bare = False
        if tree is not None:
            for index in tree.query(point):
                geom = empty[int(index)]
                if geom is not None and geom.covers(point):
                    bare = True
                    break
        if bare:
            no_data += 1
        else:
            out_of_range += 1
    return no_coordinates, no_polygons, no_data, out_of_range


def apply_population_filter(
    orgs: list[Org],
    areas: list[Territory],
    matched: dict[str, int],
    lo: int,
    hi: int | None,
    subjects_without_polygons: set[str] | None = None,
) -> PopulationCut:
    """Активный фильтр оставляет территории диапазона и организации с точкой внутри них."""

    seen_territories = len(areas)
    seen_orgs = len(orgs)
    if not filter_active(lo, hi):
        return PopulationCut(False, list(orgs), list(areas), seen_territories, seen_territories, 0, seen_orgs, seen_orgs, 0)
    kept_areas = _kept_areas(areas, matched, lo, hi)
    kept_orgs = _orgs_inside(orgs, kept_areas)
    kept_ids = {org.row_id for org in kept_orgs}
    no_data_areas = sum(1 for area in areas if matched.get(area.code) is None)
    out_of_range_areas = sum(
        1
        for area in areas
        if matched.get(area.code) is not None and area.code not in {item.code for item in kept_areas}
    )
    no_coordinates, no_polygons, mo_no_data, orgs_range = _dropped_buckets(
        orgs, kept_ids, areas, matched, subjects_without_polygons or set()
    )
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
        areas_out_of_range=out_of_range_areas,
        areas_no_data=no_data_areas,
        orgs_no_coordinates=no_coordinates,
        orgs_no_mo_polygons=no_polygons,
        orgs_mo_no_data=mo_no_data,
        orgs_out_of_range=orgs_range,
    )
