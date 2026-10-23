# Фронтенд-оценка АгроКонтур (Фронтенд-разработчик)

Исходные данные: Streamlit закреплён на 1.50.0, plotly 6.3.1, pandas 2.3.3, Altair нет. Данные: SQLite -> load_orgs() -> датаклассы Org/MoneyCell (inn, indicator, year, amount). Сейчас три показателя: revenue, profit, headcount. Кэширования нет (cache_data, cache_resource, fragment: 0 вхождений). Недоступны в 1.50: selection_default у dataframe (1.56), Custom Components v2 (1.51).

## 1) Графики по годам
- Использовать Plotly (уже в зависимостях и в коде), Altair не добавлять; st.line_chart только для спарклайнов.
- Сейчас один бар в _company_chart (screen.py:583-638), стили руками (Manrope, #4D5759, #E4E4E4, #5858F8).
- Схема: 1) единый шаблон pio.templates["agrokontur"] (шрифт, colorway, сетка, прозрачный фон); 2) pure-функция series(cells, orgs, filters, indicator) -> DataFrame, суммы и медианы брать из domain.money.aggregate, иначе график разойдётся с карточками (правила про нули и корзины знаков N/Q/U); 3) @st.cache_data по ключу (version_id, frozen_filters, indicator), Filters содержит set, нужен хешируемый ключ; 4) выбор показателей через st.pills или multiselect; 5) small multiples одним make_subplots в одном st.plotly_chart, а не 15 вызовов, 6-12 панелей на страницу, остальное пагинацией; 6) секцию графиков обернуть в @st.fragment.
- Заменить use_container_width=True на width="stretch" (screen.py:631).
- Для «всех числовых» показателей расширить ingest/reader.py и show_* в version (схему БД переделывать не нужно).
- Оценка: 2-3 дня на графики с кэшем и фрагментом, плюс 1-2 дня на расширение набора показателей.

## 2) Таблица и карточка компании
- Сейчас _org_table (668-709): st.dataframe(on_select="rerun", одна строка) и затем st.rerun() по table_token, т.е. два прогона на клик.
- 1.50 даёт: сортировка на клиенте, resize и скрытие колонок, pinned, Ctrl+F, виртуализация, column_config (Number, Link, Progress, Multiselect, LineChart-спарклайны), выбор строки.
- Фильтров в шапке столбцов нет; выход: виджеты над таблицей (уже есть в _filter_widgets, 426-494, 12+ виджетов), обернуть в st.form или fragment.
- Карточка: st.dialog уже используется для «Паспорта»; для компании @st.dialog(width="large") по клику на строку (сейчас _org_card под картой, приходится скроллить). Подвох: закрытие диалога «×» не вызывает rerun, открывать по событию, а не по флагу session_state. В карточку добавить график по годам.
- Ограничения 1.50: нельзя программно выделить строку из карты; весь DataFrame уходит в браузер (нормально до 50-100 тыс. строк); нет событий клика по ячейке; нет группировки и итогов; стили ячеек ограничены.
- Находка: карта -> таблица работает, таблица -> карта нет: spec["selected"] отправляется (screen.py:517), но index.html его не читает, нет flyTo и подсветки. JS не читает также data_token и mask_token. Починка ~20 строк JS, React не нужен.
- JS/React нужен только для фильтров в шапке колонок, группировки и итогов, inline-редактирования, клика по ячейке. Варианты: streamlit-aggrid (1-2 дня) или свой CCv2-компонент (3-5 дней, апгрейд до >=1.51).
- Оценка: 3-4 дня без JS-грида, +3-5 дней при заголовочных фильтрах.

## 3) Риски редизайна на Streamlit и обходы
- Перерисовка: на каждом прогоне load_orgs, три aggregate в populations, build_slice и build_workbook (screen.py:740), xlsx собирается каждый раз; весь spec (точки, иконки base64, маска) уходит компоненту. Обход: cache_data, xlsx по кнопке, fragment.
- Потеря состояния: 74 обращения к session_state, часть ключей не в DEFAULTS (selected, table_token, map_nonce, show_brief, load, draft_id, place_notes, user, version_id, layer_epoch, _reset). Виджеты в tabs и expander теряют значение, когда не рендерятся. Обход: ui/state.py как единственный владелец ключей (типизированный SessionState).
- CSS: theme.css держится на data-testid (stBaseButton-primary, stVerticalBlockBorderWrapper, stAppViewContainer, stHeader, stToolbar, stSidebar), !important, глобальные * {box-shadow:none}. При апгрейде Streamlit вёрстка может сломаться молча. Обход: нативная тема в config.toml (>=1.51: theme.light/dark, linkColor, chartCategoricalColors), CSS минимизировать, скриншот-тесты.
- Палитра в трёх местах (theme.css, screen.py, index.html), фон карты #F7F6F2 не совпадает с фоном приложения #F6F7F4. Обход: ui/palette.py как единый источник.
- Шрифт Manrope (165 КБ) кодируется в base64 в <style> на каждом прогоне (_theme() в app.py без кэша). Обход: lru_cache или enableStaticServing.
- Карта: старый v1 (declare_component), postMessage с targetOrigin "*"; JS игнорирует data_token и mask_token, на каждом прогоне setData перестраивает кластеры. Подложка зависит от tiles.openfreemap.org и demotiles.maplibre.org; tile_url = http://127.0.0.1:{port} работает только когда браузер на той же машине. Обход: сверять токены в JS, читать selected и делать flyTo, тайлы с того же origin; позже CCv2.
- Мобильная версия и a11y: карта фиксированных 640 px, широкие таблицы, 12+ фильтров, нет ролей в ak-card, метки карты недоступны с клавиатуры. Обход: упрощённый режим на телефоне.
- Безопасность: enableXsrfProtection=false и enableCORS=false; вход держится на session_state.user; unsafe_allow_html в 6 местах (везде html.escape, но _card(value, sub) принимает готовый HTML).

## 4) Качество UI-кода
- Размеры: screen.py 42,9 КБ, 978 строк, 36 функций (средняя ~26 строк); view.py 237 строк; state.py 42; app.py 52; theme.css 68; map_component/index.html 267. Длинные функции: _queue 97, _filter_widgets 69, _upload 65, _company_chart 56, _map_page 45, _admin 42, _org_table 42, _org_card 36. 26 строк длиннее 120 символов.
- Хорошо: view.py без Streamlit и чистый (build_slice, filters_from, resolve_territory тестируются), domain/* отделён от UI, есть защитные приёмы (_clamp, apply_marker с nonce).
- Плохо: screen.py это 5 экранов в одном файле (логин, админка, карта, версии, очередь), слои смешаны: прямой SQL (conn.execute в 212, 312, 861, 870, 962), sqlite3 и вызовы ingest/publish из UI, 14 доменных импортов.
- Повторы: логотип дважды (194-198, 263-267); блок «выручка / бакет / участие» в _org_card (543-548) и _org_table (681-690); в _queue ветки product_owner и else идентичны (780-783); FIELDS, ROLE_LABEL, TYPE_LABEL лежат в UI; дефолты фильтров «not in choices -> reset» 5 раз; 15 вызовов st.rerun.
- Тесты: test_ui_boundary.py только грепает слово «geocode» и проверяет st_maplibre; AppTest нет, поэтому рефакторинг рискован.
- План: P0 (1 день): страховочные тесты streamlit.testing.v1.AppTest (вход, выбор территории, фильтр, клик по строке) и кэширование (load_orgs, _theme(), xlsx по кнопке). (Отчёт был обрезан на этом месте.)
