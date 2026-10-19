"""ПР-25. «Ростов» не равен «Ростов-на-Дону»: после снятия типа пункта остаток сравнивается точно."""

from __future__ import annotations

import re

from agrokontur.domain.models import Org

# Длинные слова раньше коротких, иначе «г» съест «город», а «п» — «пгт».
_PREFIXES = (
    "пгт.",
    "поселок",
    "деревня",
    "город",
    "село",
    "пгт",
    "г.",
    "п.",
    "с.",
    "д.",
    "рп",
    "г",
    "п",
)


def fold(value: object) -> str:
    text = str(value or "").replace("\xa0", " ").replace("\u202f", " ")
    text = text.lower().replace("ё", "е")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def fold_settlement(value: object) -> str:
    text = fold(value)
    for prefix in _PREFIXES:
        if text == prefix:
            return ""
        if text.startswith(prefix + " "):
            return text[len(prefix) + 1 :].strip()
        if prefix.endswith(".") and text.startswith(prefix):
            return text[len(prefix) :].strip()
    return text


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def search(query: str, org: Org) -> bool:
    folded = fold(query)
    if not folded:
        return True
    name = fold(org.name)
    address = fold(org.address)
    inn = _digits(org.inn)
    if folded.isdigit():
        # Короче 4 цифр — фрагмент имени и адреса. ИНН таким запросом не открывают.
        if len(folded) < 4:
            return folded in name or folded in address
        if len(folded) <= 12:
            return bool(inn) and inn.startswith(folded)
        return folded in name or folded in address
    text_hit = folded in name or folded in address
    inn_hit = any(inn.startswith(group) for group in re.findall(r"\d{4,12}", folded))
    return text_hit or inn_hit
