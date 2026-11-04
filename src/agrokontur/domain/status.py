"""ПР-22. На экране один статус: первое подходящее, а не «самое мягкое»."""

from __future__ import annotations

from agrokontur.domain.house import has_house_number
from agrokontur.domain.models import Org

ORDER = (
    "rejected",
    "excluded",
    "no_house_number",
    "contour_conflict",
    "no_building",
    "on_map",
)

LABELS = {
    "rejected": "Не прошла проверку файла",
    "excluded": "Исключена распорядителем",
    "no_house_number": "Нет номера дома",
    "contour_conflict": "Конфликт контура и координаты",
    "no_building": "Геокодер не дал здание",
    "on_map": "На карте",
}


def choose_status(issues: set[str] | list[str] | tuple[str, ...]) -> str:
    present = set(issues)
    for status in ORDER:
        if status in present:
            return status
    raise ValueError("у строки нет ни одного исхода ПР-22")


def label(status: str) -> str:
    return LABELS.get(status, status)


def marker_label(org: Org) -> str:
    """Компания с координатами, но без субъекта, не получает подпись про геокодер."""

    if org.type == "school" and org.status == "no_building":
        if org.precision == "вне границ РФ":
            return "вне границ РФ"
        return "Нет координат"
    if org.status == "no_building" and org.lat is not None and org.lon is not None and not org.subject_code:
        return "Субъект не сопоставлен"
    return label(org.status)


def company_map_gap(orgs: list[Org]) -> str:
    """Сколько компаний реестра не на карте. Группы не пересекаются и в сумме дают остаток."""

    companies = [org for org in orgs if org.type == "company"]
    on_map = 0
    house_coords = 0
    house_nocoord = 0
    subject_house = 0
    subject_nohouse = 0
    coords_missing = 0
    conflict = 0
    other = 0
    for org in companies:
        if org.status == "on_map":
            on_map += 1
            continue
        coords = org.lat is not None and org.lon is not None
        house = has_house_number(org.address)
        if org.status == "contour_conflict":
            conflict += 1
        elif not org.subject_code:
            if house:
                subject_house += 1
            else:
                subject_nohouse += 1
        elif org.status == "no_house_number":
            if coords:
                house_coords += 1
            else:
                house_nocoord += 1
        elif not coords:
            coords_missing += 1
        else:
            other += 1
    no_house = house_coords + house_nocoord
    no_subject = subject_house + subject_nohouse
    off = len(companies) - on_map
    if other or no_house + no_subject + coords_missing + conflict != off:
        raise ValueError("разложение компаний вне карты не сходится")
    return (
        f"На карте {on_map} из {len(companies)}. Не на карте {off}: "
        f"нет номера дома {no_house} (с координатами {house_coords}, без координат {house_nocoord}), "
        f"субъект не сопоставлен {no_subject} (с номером дома {subject_house}, без номера дома {subject_nohouse}), "
        f"нет координат при известном субъекте и номере дома {coords_missing}, конфликт контура {conflict}."
    )
