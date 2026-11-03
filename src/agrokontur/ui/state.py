"""Состояние среза. Сброс возвращает Россию и пустые фильтры, но не версию и не вход."""

from __future__ import annotations

DEFAULTS = {
    "dist": "Россия",
    "subject": "",
    "municipal": "",
    "settlement": "",
    "population": False,
    "pop_range": ("0", "и выше"),
    "pop_bands": ["до 1 тыс.", "1–5", "5–10", "10–25", "25–50", "50–100", "100–500", "от 500 тыс."],
    "search": "",
    "year_choice": "последний год",
    "rev_min": "",
    "rev_max": "",
    "profit_min": "",
    "profit_max": "",
    "profit_negative": False,
    "profit_filled": False,
    "head_min": "",
    "head_max": "",
    "kinds": [],
    "founders": [],
    "ownerships": [],
    "org_statuses": [],
    "branch": "все",
}


def apply_marker(state: dict, event: dict | None) -> bool:
    """Клик по метке меняет карточку строки и не меняет выбранный контур."""

    if not event or event.get("event") != "marker":
        return False
    nonce = event.get("nonce")
    if nonce is None or nonce == state.get("map_nonce"):
        return False
    state["map_nonce"] = nonce
    state["selected"] = event.get("row_id") or ""
    return True
