"""ПР-22. На экране один статус: первое подходящее, а не «самое мягкое»."""

from __future__ import annotations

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
