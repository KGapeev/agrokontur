# Проверка main 10.11.2026

- Вершина: `50b1b7d5ed3051eb0657ffc59b47892bc9b49a7a` — Merge pull request #13 (`actions/setup-python` 7.1.0).
- В этой вершине уже есть PR #18 (ползунок `pop_bounds`, школы, кластер школ) и пять обновлений Dependabot: pytest 9.2.0, plotly 6.3.1 → 7.1.0, pandas 3.1.0, pyproj 3.8.0, actions/setup-python 7.1.0.
- Дата проверки: 10.11.2026.
- Код приложения не менялся. Учётные записи analyst, steward и admin не удалялись, пароли по умолчанию в README и docker-compose не возвращались. Прогон страниц шёл во временном каталоге SQLite, не в рабочем томе.

## Вердикт

Сборка зависимостей, ruff, pytest, pip-audit и страницы Streamlit на этой вершине проходят. Конфликта версий нет. Plotly 7.1.0 и pandas 3.1.0 графики и страницу «Анализ» не ломают. Исправлять код не потребовалось.

Прогон CI на `50b1b7d` ([run 42774397344](https://github.com/KGapeev/agrokontur/actions/runs/42774397344)) перезапустить нельзя: у токена нет права на `workflow_dispatch` и повтор прогона. Пустой коммит в `main` не делался.

## Почему отменился Install

Это не ошибка резолвера и не конфликт версий.

В [`.github/workflows/docker-image.yml`](../../.github/workflows/docker-image.yml) стоит группа `ci-${{ github.ref }}` с `cancel-in-progress: true`. Шесть слияний в `main` прошли за примерно 80 секунд, и все push делят одну группу `ci-refs/heads/main`:

| Время UTC | Run | Вершина | Итог |
|---|---|---|---|
| 07:17:28 | [42774250803](https://github.com/KGapeev/agrokontur/actions/runs/42774250803) | `f3d58f8` pytest 9.2.0 | success, завершился в 07:24:12 |
| 07:17:44 | [42774280766](https://github.com/KGapeev/agrokontur/actions/runs/42774280766) | `210ed40` PR #18 | cancelled |
| 07:17:58 | [42774305500](https://github.com/KGapeev/agrokontur/actions/runs/42774305500) | `a50f232` plotly 7.1.0 | cancelled |
| 07:18:13 | [42774333582](https://github.com/KGapeev/agrokontur/actions/runs/42774333582) | `1a2edf1` pandas 3.1.0 | cancelled |
| 07:18:30 | [42774366455](https://github.com/KGapeev/agrokontur/actions/runs/42774366455) | `26bedba` pyproj 3.8.0 | cancelled |
| 07:18:45 | [42774397344](https://github.com/KGapeev/agrokontur/actions/runs/42774397344) | `50b1b7d` setup-python 7.1.0 | cancelled в 07:19:33 |

На `50b1b7d` шаги checkout и `actions/setup-python` 7.1.0 успели завершиться успешно. Шаг Install оборвался в 07:19:30 сообщением `The operation was canceled` на строке `Installing collected packages`. К этому моменту pip уже разрешил дерево и скачал колёса, включая pandas 3.1.0, plotly 7.1.0, pyproj 3.8.0, pytest 9.2.0 и ruff 0.17.4. Ошибки разрешения зависимостей в логе нет. Одновременно отменилась сборка Docker-образа, на том же сообщении.

До конца дошёл только самый ранний прогон, `f3d58f8`. В нём есть pytest 9.2.0 и нет ни PR #18 после `6e000af`, ни plotly 7, ни pandas 3.1, ни pyproj 3.8. Совместное состояние `50b1b7d` в CI не исполнялось.

## Установка, как в CI

Python 3.12.3, чистый venv, команда job `test`:

```bash
pip install -r requirements.txt ruff
```

Установка завершилась без конфликта. `pip check` — `No broken requirements found`. Зафиксированные версии встали как в `requirements.txt`, ruff подтянулся без пина, как в CI:

| Пакет | Версия |
|---|---|
| plotly | 7.1.0 |
| pandas | 3.1.0 |
| pyproj | 3.8.0 |
| pytest | 9.2.0 |
| geopandas | 1.2.0 |
| streamlit | 1.66.1 |
| shapely | 2.2.0 |
| pyogrio | 0.13.0 |
| pillow | 13.0.0 |
| openpyxl | 3.1.5 |
| argon2-cffi | 25.1.0 |
| maplibre | 0.3.6 |
| ruff | 0.17.4 |

## Ruff, pytest, pip-audit

- `ruff check src tests` — All checks passed.
- `python -m pytest -q` — **218 passed**, 1 warning, 233.01 с. Предупреждение не роняет тесты: `shapely.ops.transform()` в `src/agrokontur/geo/contours.py:120` помечен устаревшим в пользу `shapely.transform()`. Код из-за предупреждения не менялся.
- `pip-audit` 2.10.1 по `requirements.txt` — `No known vulnerabilities found`.

## Plotly 7 и pandas 3.1

Графики строятся через `plotly.graph_objects` (`go.Bar`, `go.Scatter`) в `src/agrokontur/ui/charts.py` и `src/agrokontur/ui/screen.py`. Карта — свой компонент MapLibre, не plotly-mapbox, поэтому удаление `scattermapbox` в plotly 7 приложение не затрагивает. Цвета `rgba(...)` с альфа-каналом сериализуются. `st.plotly_chart` в Streamlit 1.66.1 вызывает `plotly.tools.return_figure_from_figure_or_data` и `plotly.io.to_json`; оба вызова на фигурах приложения проходят.

Страницы проверены через `streamlit.testing.v1.AppTest` на `src/agrokontur/ui/app.py`. Вход выполнен учётной записью analyst во временной базе. Исключений `st.exception` и `st.error` не было.

| Шаг | Что открылось | Исключения |
|---|---|---|
| Экран входа | поля учётной записи и пароля, кнопка «Войти» | 0 |
| Карта, Россия | раздел «Карта», ползунок `pop_range` = («0», «и выше»), слои СУЗы, вузы, компании и школы включены, 15 графиков plotly, 6 таблиц | 0 |
| Фильтр населения | ползунок сдвинут на («0», «50 тыс.»), классы сжались до диапазона от «0 — не живут» по «25–50 тыс.», СУЗы на карте 220 → 130 | 0 |
| Школы | слой выключен (таблиц 5) и снова включён (таблиц 6) | 0 |
| Анализ | заголовок «Анализ», срез «СУЗ 221, вузы 59, школы 13949, компании 9319», 3 графика plotly (прогноз) | 0 |

Предупреждение Streamlit `missing ScriptRunContext` относится к голому запуску AppTest и страницы не роняет.

Сборку Docker и Trivy локально не повторял: в CI они отменились тем же событием, что и Install, а установка пакетов проверена той же командой, что у job `test`.

## CI

Повтор [run 42774397344](https://github.com/KGapeev/agrokontur/actions/runs/42774397344) завершился отказом: `run 42774397344 cannot be rerun; Resource not accessible by integration`. В workflow нет `workflow_dispatch`, поэтому запуск с вершины `main` этой командой тоже недоступен. Пустой коммит не создавался.

Отчёт — единственное изменение относительно `50b1b7d` — лежит в PR #20: https://github.com/KGapeev/agrokontur/pull/20. CI `main` на `50b1b7d` остаётся cancelled.

CI PR #20 на коммите `b6d90f6` — **success**, [run 42786776616](https://github.com/KGapeev/agrokontur/actions/runs/42786776616). Job `test`: Install, Ruff, Pytest и pip-audit зелёные. Job `build`: образ собрался, Trivy завершился успешно. Предыдущий прогон того же PR на `8f7d616` ([run 42786721757](https://github.com/KGapeev/agrokontur/actions/runs/42786721757)) отменён следующим push в ту же группу `cancel-in-progress`, так же, как прогоны на `main`. PR не слит.
