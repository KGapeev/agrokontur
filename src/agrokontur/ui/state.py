"""Состояние среза. Сброс возвращает Россию и пустые фильтры, но не версию и не вход."""

from __future__ import annotations

DEFAULTS = {
    "dist": "Россия",
    "subject": "",
    "settlement": "",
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
    # Выключено, пока версия не покажет метку «Выборка». Экран включает переключатель только тогда.
    "sample_only": False,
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
