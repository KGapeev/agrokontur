"""Годовой прогноз публикует только то, что обошло наивный ориентир на том же окне."""

from agrokontur.domain.forecast import forecast_annual


def test_linear_series_keeps_the_methods_that_beat_the_naive_repeat():
    path = forecast_annual([2021, 2022, 2023, 2024], [1.0, 2.0, 3.0, 4.0])
    assert path.role == "combination"
    assert path.years[-1] == 2025
    assert path.point[-1] == 5.0
    assert path.low[-1] == path.high[-1] == 5.0
    assert "равные веса" in path.method
    assert "не вероятностный веер" in path.note


def test_flat_series_stays_on_the_naive_benchmark():
    path = forecast_annual([2021, 2022, 2023, 2024], [5.0, 5.0, 5.0, 5.0])
    assert path.role == "benchmark"
    assert path.point[-1] == 5.0
    assert "наивный ориентир" in path.method


def test_a_gap_or_a_short_series_is_not_filled_with_zero():
    gap = forecast_annual([2021, 2022, 2023, 2024], [1.0, None, 3.0, 4.0])
    assert gap.role == "unavailable"
    assert "пропуск" in gap.note
    assert all(item is None for item in gap.point)

    short = forecast_annual([2022, 2023, 2024], [10.0, 12.0, 11.0])
    assert short.role == "unavailable"
    assert "четырёх лет" in short.note

    empty = forecast_annual([], [])
    assert empty.role == "unavailable"
    assert empty.point == ()
