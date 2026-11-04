"""Годовой прогноз среза по инструкции НИУ ВШЭ.

На коротком годовом ряде нет квартальной VAR и нет консенсуса экспертов.
Публикуется горизонт, для которого есть вневыборочная ошибка: прогноз на дату
строится только по наблюдениям до неё. В комбинацию входит метод, который на
этом же окне обошёл наивный повтор последнего значения. Веса равные: выборка
короткая, отдельного доказательства других весов нет.

Полоса на графике — разброс вошедших методов. Это не вероятностный веер и не
дисперсия остатков: инструкция такой веер из остатков не разрешает.
"""

from __future__ import annotations

from dataclasses import dataclass

_MIN_TRAIN = 3
_LIMIT = 3
_NAMES = {
    "drift": "случайное блуждание со сносом",
    "mean": "историческое среднее",
    "ar1": "авторегрессия первого порядка",
}


@dataclass(frozen=True)
class YearForecast:
    """Факт и прогноз. Пустое значение остаётся пустым, в ноль не превращается."""

    years: tuple[int, ...]
    actual: tuple[float | None, ...]
    point: tuple[float | None, ...]
    low: tuple[float | None, ...]
    high: tuple[float | None, ...]
    role: str
    method: str
    note: str


def forecast_annual(years: list[int], values: list[float | None]) -> YearForecast:
    """Прогноз уровней. Пропуск внутри ряда и ряд короче четырёх лет останавливают счёт."""

    if len(years) != len(values):
        raise ValueError("годы и значения разной длины")
    if not years:
        return _stop((), (), "нет ряда")
    if any(values[index] is None for index in range(len(values))):
        return _stop(tuple(years), tuple(values), "в ряде есть пропуск, соседний год подставлять нельзя")
    if years != list(range(years[0], years[-1] + 1)):
        return _stop(tuple(years), tuple(values), "годы ряда не идут подряд")
    history = [float(item) for item in values]
    horizon = _horizon(len(history))
    if horizon == 0:
        return _stop(
            tuple(years),
            tuple(values),
            "ряд короче четырёх лет: вневыборочную ошибку на том же горизонте посчитать не из чего",
        )
    points: list[float] = []
    lows: list[float] = []
    highs: list[float] = []
    pieces: list[str] = []
    for step in range(1, horizon + 1):
        kept = _keep(history, step)
        if not kept:
            chosen = _naive(history, step)[step - 1]
            points.append(chosen)
            lows.append(chosen)
            highs.append(chosen)
            pieces.append(f"{years[-1] + step}: наивный ориентир, другие методы его не обошли")
            continue
        forecasts = [method(history, step)[step - 1] for method in kept]
        chosen = sum(forecasts) / len(forecasts)
        points.append(chosen)
        lows.append(min(forecasts))
        highs.append(max(forecasts))
        names = ", ".join(_NAMES[method.__name__.removeprefix("_")] for method in kept)
        pieces.append(f"{years[-1] + step}: равные веса, {names}")
    future = tuple(years[-1] + step for step in range(1, horizon + 1))
    role = "benchmark" if all("наивный ориентир" in piece for piece in pieces) else "combination"
    return YearForecast(
        years=tuple(years) + future,
        actual=tuple(history) + tuple(None for _ in future),
        point=tuple(None for _ in history) + tuple(points),
        low=tuple(None for _ in history) + tuple(lows),
        high=tuple(None for _ in history) + tuple(highs),
        role=role,
        method="; ".join(pieces),
        note=(
            "Полоса — разброс методов, которые обошли наивный прогноз на том же горизонте. "
            "Это не вероятностный веер и не дисперсия остатков."
        ),
    )


def _stop(years: tuple[int, ...], values: tuple[float | None, ...], reason: str) -> YearForecast:
    return YearForecast(years, values, tuple(None for _ in years), tuple(None for _ in years), tuple(None for _ in years), "unavailable", "", reason)


def _horizon(length: int) -> int:
    """Столько шагов, на сколько хватает хотя бы одной вневыборочной точки."""

    return max(0, min(_LIMIT, length - _MIN_TRAIN))


def _keep(history: list[float], step: int) -> list:
    naive = _rmse(history, _naive, step)
    kept = []
    for method in (_drift, _mean, _ar1):
        error = _rmse(history, method, step)
        if error is None or naive is None:
            continue
        if error < naive:
            kept.append(method)
    return kept


def _rmse(history: list[float], method, step: int) -> float | None:
    squares = []
    origin = _MIN_TRAIN + step - 1
    while origin < len(history):
        train = history[: origin - step + 1]
        if len(train) < _MIN_TRAIN:
            origin += 1
            continue
        forecast = method(train, step)
        if forecast is None:
            return None
        error = history[origin] - forecast[step - 1]
        squares.append(error * error)
        origin += 1
    if not squares:
        return None
    return (sum(squares) / len(squares)) ** 0.5


def _naive(history: list[float], steps: int) -> list[float]:
    return [history[-1]] * steps


def _mean(history: list[float], steps: int) -> list[float]:
    value = sum(history) / len(history)
    return [value] * steps


def _drift(history: list[float], steps: int) -> list[float]:
    slope = (history[-1] - history[0]) / (len(history) - 1)
    return [history[-1] + slope * step for step in range(1, steps + 1)]


def _ar1(history: list[float], steps: int) -> list[float] | None:
    """y_t = c + a y_{t-1}. Оценка — МНК. Постоянный ряд коэффициента не имеет."""

    count = len(history) - 1
    if count < 2:
        return None
    sum_x = sum(history[:-1])
    sum_y = sum(history[1:])
    sum_xx = sum(item * item for item in history[:-1])
    sum_xy = sum(left * right for left, right in zip(history[:-1], history[1:]))
    base = count * sum_xx - sum_x * sum_x
    if base == 0:
        return None
    slope = (count * sum_xy - sum_x * sum_y) / base
    intercept = (sum_y - slope * sum_x) / count
    path = []
    last = history[-1]
    for _ in range(steps):
        last = intercept + slope * last
        path.append(last)
    return path
