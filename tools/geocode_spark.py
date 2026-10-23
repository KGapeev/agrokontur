"""Колонка «Координаты» для выгрузки СПАРК.

Известная точка копируется из предыдущего файла по ОГРН.
Новый адрес спрашивается у Photon, поиска по OpenStreetMap.
В файл пишется только дом: широта и долгота через пробел.
Центр населённого пункта не записывается.
Столбец с фамилиями руководителей в результат не входит.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "raw" / "СПАРК_Выборка_компаний_20261013_2312.xlsx"
PREVIOUS = ROOT / "data" / "raw" / "spark_kompanii_koordinaty.xlsx"
PRIMARY = PREVIOUS
TARGET = ROOT / "data" / "work" / "spark_geocode_output.xlsx"
CACHE = ROOT / "data" / "contours" / "source" / "geocode_cache.json"
ENDPOINT = "https://photon.komoot.io/api/"
USER_AGENT = "AgroKontur-data-prep/1.0 (local agricultural registry)"


def _digits(value: object) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _fold(value: object) -> str:
    text = str(value or "").replace("ё", "е").lower()
    return re.sub(r"\s+", " ", text).strip()


def _numbers(value: object) -> set[str]:
    return set(re.findall(r"\d+", str(value or "")))


class _Gate:
    def __init__(self, interval: float) -> None:
        self.interval = interval
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            delay = self.next_at - now
            self.next_at = max(now, self.next_at) + self.interval
        if delay > 0:
            time.sleep(delay)


def _ask(query: str, gate: _Gate) -> list[dict]:
    gate.wait()
    url = ENDPOINT + "?" + urllib.parse.urlencode({"q": query, "limit": 5})
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                payload = json.load(response)
            return list(payload.get("features") or [])
        except urllib.error.HTTPError as error:
            if error.code < 500:
                return []
            time.sleep(1.5 * (attempt + 1))
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    return []


def _inside_russia(lon: float, lat: float) -> bool:
    return 41.0 <= lat <= 82.0 and 19.0 <= lon <= 180.0


def _pick(features: list[dict], address: str) -> str:
    wanted = _numbers(address)
    words = [word for word in re.findall(r"[а-яе]{5,}", _fold(address)) if word not in {"россия", "район", "область", "город", "улица", "дом"}]
    best = ""
    best_score = 0
    for feature in features:
        props = feature.get("properties") or {}
        kind = str(props.get("type") or "")
        if kind not in {"house", "building"} and props.get("osm_key") != "building":
            continue
        house = _numbers(props.get("housenumber"))
        if not house or not (house & wanted):
            continue
        country = _fold(props.get("country"))
        code = str(props.get("countrycode") or "").upper()
        if code and code != "RU":
            continue
        if country and not any(part in country for part in ("росс", "russia", "russland", "russie", "rusia")):
            continue
        lon, lat = feature.get("geometry", {}).get("coordinates") or (None, None)
        if lon is None or not _inside_russia(float(lon), float(lat)):
            continue
        blob = _fold(
            " ".join(str(props.get(key) or "") for key in ("state", "county", "city", "district", "name", "street"))
        )
        score = sum(1 for word in words if word in blob)
        if score > best_score:
            best_score = score
            best = f"{float(lat):.6f} {float(lon):.6f}"
    return best if best_score else ""


_PLACE = re.compile(r"(?i)(?:^|,\s*)(?:город|село|пгт|рп|г\.|с\.|п\.)\s+(?!о\.)([^,]{2,50})")
_STREET_NAME = re.compile(
    r"(?i)(?:улиц[а-я]*|проспект|проезд|переулок|шоссе|набережн\w*|бульвар|площад\w*|"
    r"ул\.|пр-кт|пр-т|пр-д|пер\.|ш\.|наб\.|б-р|пл\.)\s+([^,]{2,60})"
)
_HOUSE_NO = re.compile(r"(?i)(?:дом|д\.)\s*(\d+)")


def _query(address: str) -> str:
    place = _PLACE.search(address)
    street = _STREET_NAME.search(address)
    house = _HOUSE_NO.search(address)
    parts = []
    if place:
        parts.append(place.group(1).strip())
    if street:
        parts.append(street.group(1).strip())
    if house:
        parts.append(house.group(1))
    if len(parts) >= 2:
        return " ".join(parts)
    text = re.sub(r"^\d{6},?\s*", "", address)
    return re.sub(r"\s+", " ", text).strip(" ,")


def _load_cache() -> dict[str, str]:
    if not CACHE.is_file():
        return {}
    return json.loads(CACHE.read_text(encoding="utf-8"))


def _save_cache(cache: dict[str, str]) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def _previous() -> dict[str, str]:
    frame = pd.read_excel(PREVIOUS, dtype=str)
    found: dict[str, str] = {}
    for _, row in frame.iterrows():
        ogrn = _digits(row.get("Регистрационный номер"))
        point = str(row.get("Координаты") or "").strip()
        if ogrn and point and point.lower() != "nan":
            found[ogrn] = point
    return found


def main() -> None:
    if TARGET.resolve() == PRIMARY.resolve():
        raise SystemExit("Отказ: основной файл с координатами не перезаписывается.")
    known_only = "--known-only" in sys.argv
    frame = pd.read_excel(SOURCE, dtype=str, header=3, sheet_name="report")
    blocked = [name for name in frame.columns if "руковод" in _fold(name) or "директор" in _fold(name)]
    frame = frame.drop(columns=blocked)
    known = _previous()
    cache = _load_cache()
    gate = _Gate(0.2)
    reused = 0
    fresh = 0
    missed = 0
    points: list[str] = []
    pending: list[tuple[int, str]] = []
    for index, row in frame.iterrows():
        address = str(row.get("Адрес (место нахождения)") or "").strip()
        ogrn = _digits(row.get("Регистрационный номер"))
        if ogrn and ogrn in known:
            points.append(known[ogrn])
            reused += 1
            continue
        folded = _fold(address)
        if folded in cache:
            points.append(cache[folded])
            if cache[folded]:
                fresh += 1
            else:
                missed += 1
            continue
        points.append("")
        if address and address.lower() != "nan" and not known_only:
            pending.append((len(points) - 1, address))

    lock = threading.Lock()
    done = 0

    def work(item: tuple[int, str]) -> None:
        nonlocal done, fresh, missed
        slot, address = item
        found = _pick(_ask(_query(address), gate), address)
        with lock:
            points[slot] = found
            cache[_fold(address)] = found
            done += 1
            if found:
                fresh += 1
            else:
                missed += 1
            if done % 100 == 0:
                _save_cache(cache)
                line = f"новых {done}/{len(pending)}, дом {fresh}, пусто {missed}\n"
                with (CACHE.parent / "geocode_log.txt").open("a", encoding="utf-8") as handle:
                    handle.write(line)
                print(line, end="", flush=True)

    from concurrent.futures import ThreadPoolExecutor

    print(f"строк {len(frame)}, из прошлого файла {reused}, спросить {len(pending)}", flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(work, pending))
    _save_cache(cache)
    frame.insert(5, "Координаты", points)
    frame.to_excel(TARGET, index=False)
    filled = sum(1 for item in points if item)
    print(f"записано {TARGET} с координатой {filled} из {len(frame)}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
