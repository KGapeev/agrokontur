"""Имя субъекта из столбца или из адреса. Неизвестное имя не заменяется другим регионом."""

from __future__ import annotations

import re

from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog, Territory

# Краткие официальные имена того же субъекта, а не соседнего региона.
_EXTRA = {
    "Чувашия": ("чувашская республика", "чувашская респ", "чувашская респ."),
    "Удмуртская республика": ("удмуртия", "удмуртская респ", "удмуртская респ."),
    "Кабардино-Балкарская республика": ("кабардино-балкария", "кбр"),
    "Карачаево-Черкесская республика": ("карачаево-черкесия", "кчр"),
    "Чеченская республика": ("чечня", "чеченская респ", "чеченская респ."),
    "Северная Осетия - Алания": ("рсо-алания", "северная осетия", "алания"),
    "Ханты-Мансийский автономный округ - Югра": (
        "хмао",
        "хмао - югра",
        "ханты-мансийский автономный округ",
        "ханты-мансийский ао",
    ),
    "Ямало-Ненецкий автономный округ": ("янао", "ямало-ненецкий ао"),
    "Еврейская автономная область": ("еао",),
    "Ненецкий автономный округ": ("нао",),
    "Чукотский автономный округ": ("чао",),
    "Республика Саха (Якутия)": ("якутия", "саха респ", "саха (якутия) респ"),
    "Кемеровская область": ("кемеровская область - кузбасс", "кемеровская обл. - кузбасс"),
    "Республика Крым": ("респ. крым", "респ крым"),
    "Севастополь": ("город севастополь", "г. севастополь", "севастополь г"),
    "Донецкая Народная Республика": ("днр", "донецкая обл", "донецкая обл.", "донецкая область"),
    "Луганская Народная Республика": ("лнр", "луганская обл", "луганская обл.", "луганская область"),
}

# «ул. Крым» — улица, не республика. Короткий псевдоним после этих слов не срабатывает.
_STREET = {
    "ул",
    "улица",
    "пр",
    "проспект",
    "пер",
    "переулок",
    "ш",
    "шоссе",
    "наб",
    "бульвар",
    "пл",
    "площадь",
    "проезд",
}


def _norm(value: object) -> str:
    text = fold(value).replace("—", "-").replace("–", "-")
    text = re.sub(r"\s*-\s*", " - ", text)
    return re.sub(r"\s+", " ", text).strip()


def _forms(name: str) -> set[str]:
    forms = {_norm(name)}
    if name.endswith(" область"):
        base = name[: -len(" область")]
        forms.add(_norm(base + " обл."))
        forms.add(_norm(base + " обл"))
    elif name.endswith(" край"):
        base = name[: -len(" край")]
        forms.add(_norm(base + " кр."))
        forms.add(_norm(base + " кр"))
    elif name.endswith(" автономный округ"):
        base = name[: -len(" автономный округ")]
        forms.add(_norm(base + " ао"))
        forms.add(_norm(base + " авт. округ"))
    elif name.endswith(" автономная область"):
        base = name[: -len(" автономная область")]
        forms.add(_norm(base + " аобл"))
        forms.add(_norm(base + " авт. область"))
    lowered = _norm(name)
    if lowered.startswith("республика "):
        rest = lowered[len("республика ") :]
        forms.add(rest)
        forms.add(rest + " респ")
        forms.add(rest + " респ.")
    else:
        forms.add(_norm("республика " + name))
        forms.add(_norm(name + " респ"))
        forms.add(_norm(name + " респ."))
    if lowered.endswith(" республика"):
        base = lowered[: -len(" республика")].strip()
        forms.add(base + " респ")
        forms.add(base + " респ.")
    if " - " in lowered:
        forms.add(lowered.split(" - ", 1)[0].strip())
    for extra in _EXTRA.get(name, ()):
        forms.add(_norm(extra))
    forms.discard("")
    return forms


def _bounded(text: str, alias: str) -> int | None:
    start = 0
    while True:
        found = text.find(alias, start)
        if found < 0:
            return None
        before = text[found - 1] if found else " "
        after_at = found + len(alias)
        after = text[after_at] if after_at < len(text) else " "
        if not before.isalpha() and not after.isalpha():
            return found
        start = found + 1


def alias_index(book: Catalog) -> list[tuple[str, str]]:
    """Пары (нормализованное имя, код), длинные имена раньше коротких."""

    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for subject in book.subjects:
        if subject.code == "example-krai":
            continue
        for alias in _forms(subject.name):
            key = (alias, subject.code)
            if key in seen:
                continue
            seen.add(key)
            pairs.append(key)
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


def _street_krym(norm: str, found: int, alias: str) -> bool:
    if alias != "крым":
        return False
    before = norm[:found].rstrip(" .,")
    token = before.split()[-1].strip(".") if before.split() else ""
    return token in _STREET


def resolve_subject(text: str, book: Catalog, aliases: list[tuple[str, str]] | None = None) -> Territory | None:
    raw = (text or "").strip()
    if not raw:
        return None
    exact = book.match_subject(raw)
    if exact is not None and exact.code != "example-krai":
        return exact
    norm = _norm(raw)
    table = aliases if aliases is not None else alias_index(book)
    # Город федерального значения назван рядом с республикой: это Севастополь, не Крым.
    for alias, code in table:
        if code != "sevastopol":
            continue
        if alias == norm or _bounded(norm, alias) is not None:
            return book.by_code(code)
    best: tuple[int, int, str] | None = None
    for alias, code in table:
        if alias == norm:
            return book.by_code(code)
        found = _bounded(norm, alias)
        if found is None or _street_krym(norm, found, alias):
            continue
        rank = (len(alias), -found)
        if best is None or rank > (best[0], best[1]):
            best = (len(alias), -found, code)
    if best is None:
        return None
    return book.by_code(best[2])
