# АгроКонтур — дизайн-бриф редизайна

Источник: репозиторий KGapeev/agrokontur (чтение через GitHub): `src/agrokontur/ui/theme.css`, `screen.py`, `view.py`, `state.py`, `app.py`, `map_component/frontend/index.html`, `domain/*`, `ingest/registry_files.py`, `.streamlit/config.toml`, `docs/brand/README.md`, `docs/map-trial.md`, `requirements.txt` (Streamlit 1.50.0, plotly 6.3.1). Код не менялся.
Цель: сайт заметно стильнее при той же гамме, шрифте Manrope и логотипе «Sk» (файл не трогаем).

---

## 0. Что есть сейчас (факты из кода)

**Палитра (hex):**
| Роль | Hex | Где |
|---|---|---|
| Фон страницы | `#F6F7F4` | theme.css, config.toml |
| Поверхность | `#FFFFFF` | карточки, кнопки |
| Текст («графит») | `#4D5759` | везде; обводка меток |
| Граница | `#E4E4E4` | карточки, grid plotly |
| Главная кнопка / primaryColor | `#B1EC52` | кнопки, config.toml |
| Лайм меток (вуз), полоса карточек | `#9CD83C` | |
| Индиго (компании, график) | `#5858F8` | метка, столбцы |
| Циан (акцент показателей) | `#5FC9E5` | полоса «Доля на карте»; на воду не красить |
| Янтарь (СУЗ) | `#FCBC48` | метка |
| Фиолетовый | `#9430FC` | в брендбуке: НЕ на метки и НЕ на главную кнопку |
| Ссылки | `#15408B` | `a` |
| Только карта | `#F7F6F2` (фон iframe), `#F4F1EA` (маска, opacity .92) | index.html — три почти одинаковых бежевых |

**Шрифт:** Manrope (TTF, base64 в `@font-face`, вес 200–800; в брендбуке начертания 400/500/700). `config.toml`: `font = "sans serif"`.
**Радиусы:** кнопки 12px, карточки/контейнеры 16px, полоса `.ak-bar` 4px, легенда карты 12px. **Тени:** отсутствуют — `* { box-shadow: none !important }`.
**Размеры:** `.ak-kicker` 13/500, `.ak-value` 28/700 (−0.03em, lh 1.15), `.ak-sub` 14 (lh 1.4), бренд 22px, логотип 56×56. Сетка карточек `.ak-grid`: flex-wrap, gap 12, карточка min 190px, padding 14/16/16.
**Скрыто:** header, toolbar, меню, footer, sidebar (`visibility:hidden; height:0` / `display:none`).

**Страница сейчас (screen.py):** шапка (логотип «Сколково / АгроКонтур», мета «версия N · дата · единица · логин, роль», кнопки Паспорт/Сброс/Выйти) → баннер версии → radio «Карта/Версия» → селекты Округ/Субъект/Населённый пункт → заголовок территории + предупреждение «справочник не утверждён» → колонки [1 : 2.3]: слева «Слои» (3 чекбокса + «Скрыть чужой тип…»), поиск, expander «Образование», expander «Компании»; справа карта 640px + карточка организации → полоса метрик → график «Компании реестра по субъектам/населённым пунктам» → «Сигналы для разбора» → вкладки таблиц → «Справка» и «Файл».

**Метрики (карточки):** СУЗы, Вузы, Компании (на карте / в реестре), «Площадок на одну образовательную», «Доля на карте»; при наличии флагов версии — Выручка, Прибыль (млн руб., медиана, caption «вошло/без значения/конфликт», разбивка по годам, «площадок в реестре»), Численность (человек, медиана).
**Фильтры:** Слои СУЗ/Вузы/Компании; hide_others; поиск (название, адрес, ИНН); Образование: Вид, Учредитель, Форма собственности, Статус организации, Головная/филиал; Компании: «Год показателя» (последний год / годы), Выручка от/до (млн руб.), Прибыль от/до, «Только отрицательная», «Только заполненная», Численность от/до. Год сейчас спрятан внутри expander «Компании».
**Таблицы:** СУЗы/Вузы: Наименование, Населённый пункт, Адрес, Статус. Компании: Наименование, ИНН, Адрес, Статус, Выручка млн руб., Участие. Территории: Субъект, СУЗы, Вузы, Компании, На карте, Сигнал. Качество адресов: как у СУЗ. Все — `st.dataframe` (canvas), single-row select.
**Карточка организации сейчас:** название, тип, адрес, «субъект · НП», статус, ИНН, сайт, выручка и «участие» (для компаний), «в том же контуре» (до 12 имён). Показателей по годам нет.
**Поля Org (models.py):** row_id, type, name, short_name, address, status, subject_code/name, settlement(_code), inn, ogrn, kind, is_branch, parent_row_id, founder, ownership, org_status, website, phone, segment, okved, lat, lon, precision, coord_source, exclude_reason.
**Числовые показатели по годам (MoneyCell):** `revenue` (млн руб.), `profit` (млн руб., бывает отрицательной), `headcount` (чел.); годы 2021–2025 (`YEARS` в registry_files.py). Правила: пустая ячейка ≠ 0; конфликт значений (K) не прячется; отрицательная выручка требует подтверждения (Q); площадки одного ИНН не суммируются; формат «0,0 / < 0,1 / > −0,1», десятичная запятая, «−» (U+2212).
**Статусы метки (status.py):** На карте; Не прошла проверку файла; Исключена распорядителем; Нет номера дома; Конфликт контура и координаты; Геокодер не дал здание.
**Карта (index.html):** MapLibre в iframe; легенда внизу слева (3 знака + «© OpenStreetMap»), метки 64px PNG (круг «С» янтарь, ромб «В» лайм, скруглённый квадрат «К» индиго, обводка графит 4px), кластеры до zoom 10 (радиус 16/20/26, обводка 2px графит, счётчик 13px), контур региона графит 2px, маска вне региона. Тултипов нет (только курсор pointer), клик по метке → карточка под картой; `spec.selected` передаётся, но на карте не подсвечивается. Подложка недоступна → белая плашка «Подложка недоступна».
**Пустые/загрузка сейчас:** «В срезе нет строк», «В контуре нет строк реестра», «Сигналов по порогам нет.», «Версия не опубликована / На карте нет точек…», «нет компаний в расчёте», «не определено», `st.error("Справочник контуров не собран.")`. Своей индикации загрузки нет (статус-виджет Streamlit лежит в скрытом header).

**Проблемы, которые нужно снять сначала:**
1. `* { box-shadow: none !important }` блокирует и тени, и focus-ring Streamlit-инпутов (доступность!). Удалить.
2. Три разных бежевых (`#F6F7F4`, `#F7F6F2`, `#F4F1EA`) → единый `--ak-bg`.
3. Карта в iframe использует `font-family: sans-serif` — Manrope туда не доходит.
4. Все три карточки СУЗ/Вузы/Компании имеют зелёную полосу — не соответствует цветам меток.
5. Год — самый влиятельный фильтр, но спрятан в expander.
6. Нет красного в палитре, а используются `st.error/st.warning` — нужен единый стиль без новых цветов (см. §7).

---

## 1. Принципы стиля, типографика, сетка, токены

**Принципы:** (1) «Светлая бумага, графитовый текст, лайм — только для действия и выбранного». (2) Цвет несёт смысл: янтарь/лайм/индиго = СУЗ/вуз/компания везде (метки, карточки, легенда, фильтры, карточка организации). (3) Показатели: выручка — индиго, прибыль — тёмный лайм, численность — циан. (4) Воздух и иерархия вместо рамок: белые карточки на `#F6F7F4`, hairline-граница + мягкая тень. (5) Числа — tabular, правое выравнивание, «не определено» вместо нуля. (6) Фиолетовый `#9430FC` зарезервирован, в этом брифе не используется.

**Типографика (Manrope, веса 400/500/700 как в брендбуке; line-height — безразмерный):**
| Токен | px / rem | Вес | lh | Применение |
|---|---|---|---|---|
| display | 32 / 2rem | 700, −0.03em | 1.1 | значение KPI |
| h1 | 28 / 1.75rem | 700, −0.02em | 1.2 | заголовок территории |
| h2 | 20 / 1.25rem | 700, −0.01em | 1.3 | заголовки разделов, название организации |
| h3 | 16 / 1rem | 700 | 1.4 | заголовок карточки/графика |
| body | 15 / .9375rem | 400 | 1.5 | текст, значения полей (500) |
| small | 13 / .8125rem | 400/500 | 1.4 | подписи, таблица, caption |
| kicker | 12 / .75rem | 700, uppercase, +0.06em | 1.3 | метки полей, заголовки групп фильтров |
Минимум 12px. Цифры: `font-variant-numeric: tabular-nums lining-nums`. На мобильном поля ввода 16px (без zoom iOS). Рекомендуется `baseFontSize = 15` в config.toml.

**Spacing (шаг 4px):** `--ak-s-1:4, s-2:8, s-3:12, s-4:16, s-5:20, s-6:24, s-8:32, s-10:40, s-12:48, s-16:64`. Внутри карточки 12–16; между карточками 16; между разделами 32; секционный заголовок → контент 12.
**Сетка:** контейнер max-width 1440px, боковые поля 24px (≥1280) / 16px (768–1279) / 12px (<768). 12 колонок, gap 24/16/12. Основная раскладка ≥1280: панель фильтров 360px фикс. + контент 1fr (в Streamlit: `st.columns([1, 2.6], gap="large")`).
**Радиусы:** 6 (чипы, теги), 8 (мелкие поля), 12 (кнопки, инпуты, легенда, тултип — как сейчас), 16 (карточки — как сейчас), 20 (диалоги, большие панели), 999 (пилюли).
**Тени (графитовый rgba(77,87,89,…)):** xs `0 1px 2px rgba(77,87,89,.06)`; sm `0 1px 2px rgba(77,87,89,.06), 0 4px 12px rgba(77,87,89,.06)`; md `0 2px 4px rgba(77,87,89,.06), 0 12px 28px rgba(77,87,89,.12)`; focus `0 0 0 3px rgba(88,88,248,.35)`.
**Движение:** 160ms `cubic-bezier(.2,.7,.2,1)`; hover карточки `translateY(-1px)` + sm; отключать при `prefers-reduced-motion`.

**Производные оттенки (только из текущей палитры):**
- `--ak-text-muted #666F70` (графит 86% на белом).
- `--ak-border-strong #8B9293` (граница инпутов, графит 65%).
- Лайм: hover кнопки `#A6E247` (середина #B1EC52/#9CD83C), tint-050 `#F4FCE7`, tint-100 `#EEFBD9`, tint-200 `#E0F7BA`.
- Индиго: hover `#4747D6`, tint-050 `#F5F5FF`, tint-100 `#EBEBFE`.
- Янтарь: tint-100 `#FEF2DA`, тёмный (текст/линии) `#9A6400`.
- Циан: tint-100 `#E2F5FA`, тёмный (линии) `#237F99`.
- Лайм тёмный (линии/значки) `#4F7F0F`.
- Графит-тинты: `#F1F2F2` (шапка таблицы, skeleton), `#E6E7E8` (skeleton shimmer).

---

## 2. Карточки сводных метрик

**Раскладка:** два ряда. Ряд A «Реестр» — 5 карточек (СУЗы, Вузы, Компании, Площадок на образовательную, Доля на карте), ряд B «Показатели компаний за {год}» — до 3 карточек (Выручка, Прибыль, Численность; только если включены `show_*`). Сетка `repeat(auto-fit, minmax(200px, 1fr))`, gap 16; ряд B `minmax(280px, 1fr)`. Над рядами — kicker-заголовок и справа чип выбранного года («2024» или «последний год»).

**Карточка:** белая, граница `1px #E4E4E4`, радиус 16, padding 16/20, тень xs; hover — тень sm. Структура сверху вниз:
1. Строка: kicker 12px/700 uppercase muted + справа глиф 20×20 (для СУЗ/вуз/компании — **форма и цвет метки карты**: круг `#FCBC48`, ромб `#9CD83C`, скруглённый квадрат (r4) `#5858F8`, обводка 1.5px графит; для ratio/доля — циан-точка `#5FC9E5`; для денег — индиго/тёмный лайм/циан по §6).
2. Значение: display 32/700 tabular. Единица рядом — 14/500 muted («млн руб.», «чел.»).
3. Подпись `small` muted: «на карте · в реестре N».
4. Мини-прогресс 4px, радиус 4, трек `#F1F2F2`, заливка цветом типа: ширина = на карте / в реестре (для «Доля на карте» — доля; цвет циан).
Денежные карточки: значение + «медиана X млн руб.» (small); ниже чипы-счётчики (радиус 999, bg `#F1F2F2`, small): «вошло 85», «без значения 12», «конфликт 2», «требует подтверждения 1», «без ИНН 7» — чипы с ненулевым «конфликт»/«подтверждение» на `#FEF2DA`; разбивка по годам «2024: 61 · 2023: 24» — small muted; «площадок в реестре: N». Верхний акцент 3px (`border-top`) цветом показателя.
**Состояния:** «не определено» / «нет компаний в расчёте» — значение 20/500 muted (не 0, не «—»), под ним «показатель не заменяется нулём». Отрицательная прибыль: минус «−», цвет текста графит (не красный), справа значок «▼» 12px. «< 0,1» показывать как есть.
**Подсказка карточки:** `help`/title с пояснением правил (одна площадка на ИНН, пустое не ноль).

---

## 3. Панель фильтров

**Контейнер:** `st.container(border=True, key="filters")` → класс `.st-key-filters`; белая карточка r16, padding 20, тень xs; на ≥1280 `position: sticky; top: 16px; max-height: calc(100vh - 32px); overflow: auto` (проверить sticky внутри Streamlit). Ширина 360px.
**Порядок (сверху вниз):**
1. **Год отчётности** (kicker «ГОД ОТЧЁТНОСТИ»): `st.segmented_control` на всю ширину, варианты «Последний» · 2021 · 2022 · 2023 · 2024 · 2025 (из `financials`); высота 40, радиус 12, трек `#F1F2F2`, активный сегмент — лайм `#B1EC52` + графит 700 + тень xs. Подпись small muted: «Влияет на выручку, прибыль, численность, таблицу и карточку». Ключ `year_choice` сохраняется.
2. **Поиск** (input 44px, иконка лупы, placeholder «Название, адрес или ИНН»).
3. **Слои** — три чипа с глифом метки (СУЗ / Вузы / Компании), высота 36, радиус 999; включён — tint цвета типа (`#FEF2DA` / `#EEFBD9` / `#EBEBFE`) + граница цветом типа 1.5px + графитовый текст; выключен — белый, граница `#E4E4E4`, текст muted. Ниже checkbox «Скрыть чужой тип…» (small).
4. **Территория**: Округ → Субъект → Населённый пункт (каскад, 3 селекта).
5. **Образование** (expander): Вид, Учредитель, Форма собственности, Статус организации (multiselect), Головная/филиал (segmented: все/головная/филиал).
6. **Компании** (expander): Выручка от–до, Прибыль от–до, Численность от–до (пары полей в 2 колонки, разделитель «—», суффикс «млн руб.»/«чел.»), «Только отрицательная прибыль», «Только заполненная прибыль». Показывать только включённые `show_*`.
7. **Низ панели:** строка «Активные фильтры (N)» — чипы с «×» (радиус 999, bg `#EEFBD9`, граница `#E0F7BA`, текст графит 13px) и кнопка secondary «Сбросить всё».
**Элементы:** инпут/select высота 44, радиус 12, граница `1px #8B9293` (3.17:1), фон `#FFFFFF`, hover граница графит, focus — граница `#5858F8` + focus-ring; label 13/500 графит; expander: summary 14/700, высота 48, внутри padding 12/0, разделитель hairline, справа бейдж числа активных полей (лайм-100, 12/700). Теги multiselect: bg `#EEFBD9`, граница `#E0F7BA`, графит.
**Ошибка границы:** «Границу показателя не разобрали…» — алерт-warning (§7).

---

## 4. Таблица компаний

**Важно:** `st.dataframe` рисуется на canvas (glide-data-grid) — CSS не стилизует ячейки. Стилизуем обёртку (`[data-testid="stDataFrame"]`) CSS-ом, содержимое — `config.toml` и `column_config`. Выбор строки (single-row) сохраняем, поэтому HTML-таблицу вместо `st.dataframe` не рекомендую.
**Обёртка:** радиус 16, граница `#E4E4E4`, тень xs, `overflow:hidden`, фон белый.
**Над таблицей** (flex, gap 12): заголовок h3 «Компании» + счётчик «Показано N из M» (small muted); справа — «Файл» (download, лайм).
**Вкладки** (СУЗы · Вузы · Компании · Территории · Качество адресов): подчёркнутые; таб высота 44, padding 0 16, 14/500 muted; активный — графит 700 + линия 3px `#B1EC52` (скруглённая), hover — графит; нижняя линия панели `#E4E4E4`; счётчик в табе — маленький чип `#F1F2F2`.
**Параметры:** `row_height=40`, шапка 40, текст ячейки 13/1.4 графит, шапка 12/700 uppercase muted на `#F1F2F2`; выбранная строка — стандартное выделение Streamlit (primaryColor лайм — поэтому текст остаётся графитом).
**config.toml (проверить поддержку в 1.50.0):** `dataframeHeaderBackgroundColor="#F1F2F2"`, `dataframeBorderColor="#E4E4E4"`, `baseRadius="0.75rem"`, `borderColor="#E4E4E4"`, `baseFontSize=15`.
**Шрифт в canvas:** сейчас canvas использует системный sans — подключить Manrope через `enableStaticServing=true` + `static/Manrope.ttf` + `[[theme.fontFaces]]` и `font="Manrope"` (проверить синтаксис веса в 1.50).
**Колонки компаний (ширины):** Наименование (large, min 260) · ИНН (130, tabular) · Субъект (160) · Населённый пункт (150) · Адрес (large, 280) · Статус (170) · Выручка, млн руб. (130, справа) · Прибыль, млн руб. (130, справа) · Численность (110, справа) · Участие (150). Колонки Прибыль/Численность — новые (данные есть). Показатели — за выбранный год; пусто = пустая ячейка, не 0 (строки «< 0,1» и «не определено» оставлять текстом). Сортировка по умолчанию — выручка по убыванию, пустые в конце. Статус текстом с префиксом «● » (цвет в canvas недоступен): «● На карте» / «○ метки нет: …».
**Пустая таблица:** §7 (пустое состояние), не голый текст.

---

## 5. Карточка организации (компании/СУЗа/вуза)

Размещение: под картой в правой колонке (как сейчас) либо `st.dialog`; контейнер `border=True`, радиус 16→20, padding 24, тень sm. Закрытие — ghost-кнопка «×» (40×40).
**Шапка:** глиф метки 40×40 (форма/цвет типа) · чип типа («Компания», радиус 999, tint цвета типа, графит 12/700) · h2 название (20/700) · короткое наименование (14 muted) · справа чип статуса: «На карте» — bg `#EEFBD9` + точка `#4F7F0F`; «метки нет: {причина}» — bg `#FEF2DA` + точка `#9A6400`; текст графит.
**Поля (сетка 2 колонки, gap 16/24; на <768 — 1; label kicker 12 muted над значением 15/500; пустые скрывать, кроме ИНН/Адрес/Сайт — «не указано» muted):**
- Идентификация: Наименование, Краткое наименование, ИНН, ОГРН, Тип.
- Образование: Вид, Учредитель, Форма собственности, Статус организации, Головная/филиал (+ «Головная организация: …» по `parent_row_id`).
- Деятельность (компании): ОКВЭД / вид деятельности, Сегмент.
- Расположение: Адрес, Субъект, Населённый пункт.
- Контакты: Сайт (ссылка `#15408B`, подчёркивание на hover), Телефон.
- Реестр: Статус метки (`label(status)`), Участие в сумме (учтена / повтор того же ИНН / нет значения / конфликт / выручка требует подтверждения / принята без ИНН), Причина исключения (если есть).
- Технический блок (свёрнут): широта, долгота, точность (`precision`), источник координаты (`coord_source`) — моноширинные не нужны, tabular.
- «В том же контуре»: чипы до 12 + «ещё N» (радиус 999, bg `#F1F2F2`, small).
**Показатели по годам** (для компаний; блок под полями):
1. Таблица-сетка: строки Выручка (млн руб.) / Чистая прибыль (млн руб.) / Численность (чел.), столбцы — годы из данных (2021…2025). Ячейка 13/500 tabular, справа; шапка 12/700 muted; выбранный год — столбец с фоном `#EEFBD9` и значением 700. Пусто — «—» muted с `title="нет значения (не ноль)"`. Конфликт — чип «конфликт» на `#FEF2DA`. Неподтверждённая отрицательная выручка — чип «требует подтверждения». Отрицательное значение — «−12,4» + «▼».
2. Опционально Δ к прошлому году (чип small, «▲ +12,4 %» / «▼ −5,0 %») только когда оба значения > 0 (иначе процент вводит в заблуждение). **(предположение: считается во фронте.)**
3. Под таблицей — три мини-графика по §6 (режим «организация»).
Для СУЗ/вуза блока показателей нет (в данных нет денег для образования).

---

## 6. Блок графиков по годам

**Показатели (из данных):** выручка, чистая прибыль, численность. Блок генерируется по списку `indicator` из `MoneyCell`, чтобы новые показатели добавлялись автоматически.
**Режимы:** «Срез» (сумма по организациям N+U по годам через `aggregate(..., year=y)`, подпись «вошло N организаций») и «Организация» (если выбрана). Переключатель — segmented над блоком.
**Раскладка:** `grid-template-columns: repeat(3, 1fr)`, gap 16 (≥1200); 1 колонка (<1200). Каждый график — своя карточка (`st.container(border=True)`): h3 название + small muted единица («млн руб.», «чел.»), график высотой 240px (margin l 48, r 16, t 8, b 32). Ниже — small caption правила («пропуск = нет значения, не ноль»).
**Серии (цвета):** выручка — индиго `#5858F8` (столбцы); прибыль — тёмный лайм `#4F7F0F` (столбцы; отрицательные — `#9A6400` с узором-штриховкой `/` + подпись «−»); численность — циан `#5FC9E5` заливка + линия `#237F99` с маркерами 8px (линия). Для сравнения нескольких организаций (если появится): `#5858F8`, `#4F7F0F`, `#237F99`, `#9A6400`, `#4D5759` + разные dash/маркеры (не только цвет). Фиолетовый не использовать. Контраст линий на белом: 5.04 / 4.8 / 4.6 / 5.0.
**Оси и сетка:** только горизонтальная сетка `rgba(77,87,89,.12)`, 1px; вертикальной нет; нулевая линия `#4D5759` 1px (для прибыли обязательна); подписи осей Manrope 12 `#666F70`; ось X — категории-годы строками («2021»); ось Y: `tickformat=",.1f"` для денег, `",.0f"` для численности; `separators=", "` (запятая, пробел).
**Подписи значений:** над столбцами 12/700 графит (при ≤6 точек), формат как `format_millions`.
**Выбранный год:** полупрозрачная полоса `rgba(177,236,82,.22)` за годом (shape layer=below); остальные столбцы opacity .55, выбранный 1.
**Пропуски:** столбец не рисуется, линия не соединяется (`connectgaps=False`), на месте года подпись «нет данных» 12 muted; ноль не подставлять.
**Tooltip (plotly hoverlabel):** bg `#4D5759`, текст `#FFFFFF` 13px Manrope, граница нет, радиус наследует baseRadius; шаблон «**2024** · 123,4 млн руб.» + 2-я строка «вошло 85 организаций» (режим «срез») или «учтена» (организация). Контраст белого на графите 7.44.
**Конфиг plotly:** `displayModeBar=False`, `paper_bgcolor/plot_bgcolor` прозрачные, `font.family="Manrope, sans-serif"`, `font.color="#4D5759"`, `bargap=.35`. Существующий график «Компании по субъектам/НП»: цвет индиго оставить, привести к тем же осям/tooltip, высота `max(220, 36·N+24)`.
**Легенда графиков:** не нужна (один показатель на график); при мультисерии — снизу по центру, 12px, маркеры 10px.

---

## 7. Карта: легенда и подсказки; пустые состояния; загрузка

**Файл:** стили карты лежат в `map_component/frontend/index.html` (iframe) — theme.css туда не попадает. Нужно: положить `Manrope.ttf` рядом (или base64) и подключить `@font-face`; цвета `#F7F6F2`/`#F4F1EA` заменить на `#F6F7F4`.
**Легенда:** слева снизу, отступ 16px; bg `rgba(255,255,255,.92)` + `backdrop-filter: blur(6px)`, граница `#E4E4E4`, радиус 12, padding 10/14, тень sm. Заголовок kicker «Обозначения» (12px). Элементы: глифы 16px (круг `#FCBC48`, ромб `#9CD83C`, скруглённый квадрат `#5858F8`, обводка 2px `#4D5759`) + подпись 13/500 + (опц.) счётчик «на карте / в реестре» muted; строка «Кластер — число точек» с образцом круга; «© OpenStreetMap» 11px `#666F70` (атрибуцию сохранить). На <768 — легенда сворачивается в одну строку/иконку «i».
**Метки и кластеры:** сохранить формы/цвета/обводку 2px графит; кластеры — добавить внешнее кольцо (отдельный circle-слой, тот же цвет, opacity .25, радиус +6); счётчик 14/700 (в iframe шрифт глифов Noto Sans — оставить). **Выбранная метка** (сейчас не подсвечивается): кольцо 3px `#4D5759` + halo `rgba(88,88,248,.35)` радиус +8.
**Hover-тултип метки** (`maplibregl.Popup`, closeButton=false, offset 14): карточка bg `#FFFFFF`, граница `#E4E4E4`, радиус 12, тень md, padding 8/12, max-width 280; строка 1 — глиф + тип (12 muted), строка 2 — название 14/700 (clamp 2 строки), строка 3 — «Населённый пункт · Субъект» 12 muted. Сейчас в properties точек есть только `row_id` и `name` — тултип с названием возможен сразу; тип известен по слою; НП/выручка требуют добавить поля в `_points()` **(предположение/изменение Python)**. Тултип кластера: «N организаций · клик — приблизить». Задержка 80ms, скрытие на mouseleave и при zoom.
**Элементы MapLibre:** `.maplibregl-ctrl-group` радиус 12, граница `#E4E4E4`, тень sm; кнопки 36×36.
**Плашка «Подложка недоступна»:** bg `#FEF2DA`, граница `#FCBC48`, радиус 12, 13/700 графит, значок «!».

**Пустые состояния (`.ak-empty`):** по центру, padding 32/24, граница `1px dashed rgba(77,87,89,.25)`, радиус 16, фон `rgba(255,255,255,.6)`; иконка 48px в круге `#EEFBD9` (линейная, графит 1.5px); заголовок h3, текст 14 muted (max 48ch), опц. secondary-кнопка. Тексты:
- Таблица/срез пуст: «В срезе нет организаций» / «Смените территорию или ослабьте фильтры» / «Сбросить фильтры».
- Контур пуст: «В контуре нет строк реестра».
- Нет точек на карте: «На карте нет точек» / «Показаны только организации с проверенной меткой дома».
- Версия не опубликована: «Версия не опубликована» / «Рабочая версия ещё не опубликована, точек нет».
- Сигналов нет: позитивный вариант — чип `#EEFBD9` с галочкой «Сигналов по порогам нет», без пунктирной рамки.
- Нет данных показателя: «не определено» (в KPI), «нет данных» (в графике).
**Алерты (st.warning/info/error):** `[data-testid="stAlert"]` — радиус 12, padding 12/16, `border-left: 4px solid`, текст графит. warning — bg `#FEF2DA`, полоса `#FCBC48`; info — bg `#F5F5FF`, полоса `#5858F8`; error — bg `#F1F2F2`, полоса `#4D5759` + kicker «Ошибка» жирным (красного в палитре нет; если нужен красный — это расширение палитры, решает владелец).
**Загрузка:**
- Тонкая полоса прогресса 3px вверху окна во время rerun: градиент `#B1EC52 → #5858F8` бегущий; триггер `[data-testid="stApp"][data-test-script-state="running"]` **(проверить селектор на 1.50.0)**. Статус-виджет Streamlit скрыт вместе с header — этот индикатор его заменяет.
- Устаревшие элементы: `[data-stale="true"]{opacity:.5; transition: opacity 160ms}`.
- Skeleton `.ak-skel`: фон `linear-gradient(90deg,#F1F2F2 0%,#E6E7E8 50%,#F1F2F2 100%)`, `background-size:200% 100%`, анимация 1.4s linear infinite, радиус 8. Формы: карточка KPI (те же 16 радиус, строки 12px/32px/12px шириной 40/60/80%), график (240px), таблица (шапка 40 + 6 строк по 40 с зазором 1px). Выводить через `st.empty()` до тяжёлых расчётов (`build_slice`, `build_workbook`).
- Карта: оверлей bg `#F6F7F4` в iframe, по центру три глифа (круг/ромб/квадрат), пульсация opacity .4↔1, текст «Загрузка карты…» 13 muted; снимать по `map.on("load")` с fade 200ms.
- `st.spinner` — кольцо 20px, граница `#E4E4E4`, верх `#5858F8`.

---

## 8. Доступность (расчёт WCAG 2.x по реальным парам)

| Пара (текст/фон) | Контраст | Вердикт |
|---|---|---|
| #4D5759 на #F6F7F4 | 6.92 | AA ✔ (AAA ≈ 7 — почти) |
| #4D5759 на #FFFFFF | 7.44 | AAA ✔ |
| #4D5759 на #B1EC52 (кнопки) | 5.31 | AA ✔ |
| #4D5759 на #9CD83C | **4.36** | ✘ для текста <18.7px bold (на 0.14); ок как графика |
| #4D5759 на #FCBC48 | **4.40** | ✘ для обычного текста (на 0.10) |
| #4D5759 на #5FC9E5 | **3.89** | ✘ для текста; циан — только заливка/акцент без текста |
| #FFFFFF на #5858F8 | 5.04 | AA ✔ (буква «К» метки) |
| #4D5759 на #5858F8 | 1.48 | ✘ — не ставить графитовый текст на индиго |
| #5858F8 на #FFFFFF / #F6F7F4 | 5.04 / 4.69 | ✔ (линии, focus-ring, ссылки-акценты) |
| #15408B на #FFFFFF / #F6F7F4 | 9.82 / 9.13 | ✔ ссылки |
| #9430FC на #FFFFFF | 5.14 | ✔ (зарезервирован) |
| #666F70 (muted) на #FFFFFF / #F6F7F4 / #F1F2F2 / #EEFBD9 | 5.16 / 4.92 / 4.60 / 4.77 | ✔ |
| #4D5759 на tint #EEFBD9 / #F2F2FE / #FEF2DA / #E2F5FA | 6.88 / 6.7 / 6.7 / 6.62 | ✔ — текст чипов только графит |
| #FFFFFF на #4D5759 (tooltip) | 7.44 | ✔ |
| Границы #E4E4E4 на #FFFFFF | 1.27 | допустимо только для декоративных границ карточек; для инпутов `#8B9293` = 3.17 (≥3:1, 1.4.11) |
| Графики на белом: #5858F8 5.04, #4F7F0F 4.80, #237F99 4.60, #9A6400 5.00 | ≥3:1 ✔ | сырые #9CD83C (1.71), #FCBC48 (1.69), #5FC9E5 (1.91), #B1EC52 (1.40) как линии/текст **нельзя** |
| #4F7F0F / #237F99 / #5858F8 на tint-100 | 4.44 / 4.09 / 4.28 | текст на tint — только графит; цветные — как значки |

**Решения:** (1) счётчики кластеров на янтаре/лайме (4.40/4.36) — 14px/700 + обводка графит; формально ниже 4.5, краевой случай, зафиксировать как известное отклонение брендовых цветов. (2) Белая галочка чекбокса на лайме (1.4:1) — перекрасить галочку в графит. (3) Кнопка лайм на фоне `#F6F7F4` отличается слабо (1.3:1), но текст 5.31:1 и добавляется inset-граница `rgba(77,87,89,.12)`. (4) Фокус: `:focus-visible` — 2px `#5858F8` + offset 2px на всех интерактивных; удалить `* {box-shadow:none !important}`. (5) Цвет не единственный носитель: метки различаются формой и буквами С/В/К (уже есть), статусы — текстом/символом, отрицательные значения — «−» и «▼», графики — подписи значений/узор. (6) Цели нажатия ≥40×40 (WCAG 2.2 ≥24). (7) `prefers-reduced-motion`: отключить shimmer/пульс/бегущую полосу (статично). (8) `aria-label`/`alt` у логотипа сохранить; `lang="ru"` в iframe есть.

## 9. Адаптивность

| Диапазон | Раскладка |
|---|---|
| ≥1280 | панель 360px sticky + контент; KPI ряд A — 5 колонок, ряд B — 3; графики 3 колонки; карта 640px |
| 768–1279 | панель сверху (expander «Фильтры», год всегда виден над ним); KPI 3 колонки; графики 1 колонка (или 2); карта `clamp(480px, 62vh, 640px)` |
| <768 | одна колонка (Streamlit колонки схлопываются на ≤640px); KPI 2 колонки, gap 12; карта 420px, легенда свёрнута; таблица — горизонтальный скролл, закрепить колонку «Наименование»; поля ввода 16px; поля карточки в 1 колонку; панель фильтров — `st.popover`/expander, чип «Фильтры (N)» sticky |
Высоту карты задаёт Python (`height` в spec = 640) — сделать зависимой от ширины окна (передавать через JS/CSS `clamp` внутри iframe).

---

## 10. CSS-сниппет (токены и ключевые классы)

Селекторы Streamlit 1.50: подтверждённые в текущем theme.css — `stAppViewContainer`, `stApp`, `stHeader`, `stToolbar`, `stSidebar`, `stBaseButton-primary/secondary`, `stVerticalBlockBorderWrapper`, `.stDownloadButton`, `stMetricValue`. Остальные (`stMainBlockContainer`, `stExpander`, `stTabs`, `stAlert`, `stDataFrame`, `stButtonGroup`, `data-baseweb`, `data-stale`, `data-test-script-state`, `.st-key-<key>`) — из знания DOM Streamlit, **проверить на 1.50.0**.

```css
:root{
  /* бренд (текущие) */
  --ak-bg:#F6F7F4; --ak-surface:#FFFFFF; --ak-text:#4D5759; --ak-border:#E4E4E4;
  --ak-lime:#B1EC52; --ak-lime-marker:#9CD83C; --ak-indigo:#5858F8; --ak-cyan:#5FC9E5;
  --ak-amber:#FCBC48; --ak-purple:#9430FC; --ak-link:#15408B;
  /* производные */
  --ak-text-muted:#666F70; --ak-border-strong:#8B9293;
  --ak-lime-hover:#A6E247; --ak-lime-050:#F4FCE7; --ak-lime-100:#EEFBD9; --ak-lime-200:#E0F7BA; --ak-lime-700:#4F7F0F;
  --ak-indigo-hover:#4747D6; --ak-indigo-050:#F5F5FF; --ak-indigo-100:#EBEBFE;
  --ak-amber-100:#FEF2DA; --ak-amber-700:#9A6400;
  --ak-cyan-100:#E2F5FA; --ak-cyan-700:#237F99;
  --ak-gray-050:#F1F2F2; --ak-gray-100:#E6E7E8;
  /* типографика */
  --ak-font:"Manrope",sans-serif;
  --ak-fs-display:2rem; --ak-fs-h1:1.75rem; --ak-fs-h2:1.25rem; --ak-fs-h3:1rem;
  --ak-fs-body:.9375rem; --ak-fs-small:.8125rem; --ak-fs-kicker:.75rem;
  /* spacing */
  --ak-s1:4px; --ak-s2:8px; --ak-s3:12px; --ak-s4:16px; --ak-s5:20px; --ak-s6:24px; --ak-s8:32px; --ak-s10:40px;
  /* радиусы */
  --ak-r-chip:6px; --ak-r-sm:8px; --ak-r-md:12px; --ak-r-lg:16px; --ak-r-xl:20px; --ak-r-pill:999px;
  /* тени */
  --ak-sh-xs:0 1px 2px rgba(77,87,89,.06);
  --ak-sh-sm:0 1px 2px rgba(77,87,89,.06),0 4px 12px rgba(77,87,89,.06);
  --ak-sh-md:0 2px 4px rgba(77,87,89,.06),0 12px 28px rgba(77,87,89,.12);
  --ak-focus:0 0 0 3px rgba(88,88,248,.35);
  --ak-ease:cubic-bezier(.2,.7,.2,1); --ak-dur:160ms;
}

/* УДАЛИТЬ: * { box-shadow:none !important }  (ломает focus-ring и тени) */
html,body,[data-testid="stApp"],[data-testid="stAppViewContainer"]{background:var(--ak-bg);color:var(--ak-text);font-family:var(--ak-font);font-size:var(--ak-fs-body);line-height:1.5}
[data-testid="stMainBlockContainer"]{max-width:1440px;padding:24px 24px 64px}
h1{font-size:var(--ak-fs-h1);font-weight:700;letter-spacing:-.02em;line-height:1.2}
h2{font-size:var(--ak-fs-h2);font-weight:700;letter-spacing:-.01em;line-height:1.3}
h3{font-size:var(--ak-fs-h3);font-weight:700;line-height:1.4}
.ak-num,[data-testid="stMetricValue"]{font-variant-numeric:tabular-nums lining-nums}
a{color:var(--ak-link)}
:focus-visible{outline:2px solid var(--ak-indigo);outline-offset:2px;border-radius:var(--ak-r-sm)}

/* кнопки */
[data-testid="stBaseButton-primary"],.stDownloadButton button{background:var(--ak-lime)!important;color:var(--ak-text)!important;border:0!important;border-radius:var(--ak-r-md)!important;font-weight:700!important;min-height:40px;box-shadow:inset 0 0 0 1px rgba(77,87,89,.12)!important;transition:background var(--ak-dur) var(--ak-ease),transform var(--ak-dur) var(--ak-ease)}
[data-testid="stBaseButton-primary"]:hover,.stDownloadButton button:hover{background:var(--ak-lime-hover)!important;transform:translateY(-1px)}
[data-testid="stBaseButton-secondary"]{background:var(--ak-surface)!important;color:var(--ak-text)!important;border:1px solid var(--ak-border-strong)!important;border-radius:var(--ak-r-md)!important;font-weight:500!important;min-height:40px}
[data-testid="stBaseButton-secondary"]:hover{border-color:var(--ak-text)!important;background:var(--ak-gray-050)!important}

/* контейнеры, карточки */
[data-testid="stVerticalBlockBorderWrapper"]{background:var(--ak-surface);border:1px solid var(--ak-border)!important;border-radius:var(--ak-r-lg)!important;box-shadow:var(--ak-sh-xs)}
.st-key-filters{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto}
.ak-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:var(--ak-s4);margin:var(--ak-s2) 0 var(--ak-s6)}
.ak-grid--money{grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
.ak-card{background:var(--ak-surface);border:1px solid var(--ak-border);border-radius:var(--ak-r-lg);box-shadow:var(--ak-sh-xs);padding:16px 20px;transition:box-shadow var(--ak-dur) var(--ak-ease),transform var(--ak-dur) var(--ak-ease)}
.ak-card:hover{box-shadow:var(--ak-sh-sm);transform:translateY(-1px)}
.ak-card__head{display:flex;justify-content:space-between;align-items:center;gap:8px}
.ak-kicker{font-size:var(--ak-fs-kicker);font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:var(--ak-text-muted)}
.ak-value{font-size:var(--ak-fs-display);font-weight:700;letter-spacing:-.03em;line-height:1.1;font-variant-numeric:tabular-nums}
.ak-unit{font-size:14px;font-weight:500;color:var(--ak-text-muted);margin-left:6px}
.ak-sub{font-size:var(--ak-fs-small);color:var(--ak-text-muted);line-height:1.4;margin-top:6px}
.ak-track{height:4px;border-radius:4px;background:var(--ak-gray-050);margin-top:12px;overflow:hidden}
.ak-track>i{display:block;height:100%;border-radius:4px}
.ak-suz{--c:var(--ak-amber)} .ak-vuz{--c:var(--ak-lime-marker)} .ak-company{--c:var(--ak-indigo)} .ak-ratio{--c:var(--ak-cyan)}
.ak-track>i{background:var(--c,var(--ak-cyan))}
.ak-card--money{border-top:3px solid var(--c)}
.ak-rev{--c:var(--ak-indigo)} .ak-profit{--c:var(--ak-lime-700)} .ak-head{--c:var(--ak-cyan-700)}
.ak-chip{display:inline-flex;align-items:center;gap:6px;padding:2px 10px;border-radius:var(--ak-r-pill);background:var(--ak-gray-050);color:var(--ak-text);font-size:var(--ak-fs-small);font-weight:500}
.ak-chip--ok{background:var(--ak-lime-100)} .ak-chip--warn{background:var(--ak-amber-100)} .ak-chip--info{background:var(--ak-indigo-100)}
.ak-glyph{display:inline-block;width:20px;height:20px;border:1.5px solid var(--ak-text);background:var(--c)}
.ak-glyph.ak-suz{border-radius:50%} .ak-glyph.ak-vuz{transform:rotate(45deg) scale(.78)} .ak-glyph.ak-company{border-radius:4px}

/* бренд, мета, предупреждение */
.ak-brand{display:flex;gap:12px;align-items:center}
.ak-brand img{width:56px;height:56px;object-fit:contain}
.ak-sk{font-weight:700;font-size:22px;line-height:1.1} .ak-name{font-weight:400;font-size:22px;line-height:1.1}
.ak-meta{font-size:var(--ak-fs-small);color:var(--ak-text-muted);margin-top:4px}
.ak-warn{font-size:var(--ak-fs-small);color:var(--ak-text-muted);margin:4px 0 8px}

/* поля, expander, теги */
[data-baseweb="input"],[data-baseweb="select"]>div{background:var(--ak-surface)!important;border:1px solid var(--ak-border-strong)!important;border-radius:var(--ak-r-md)!important;min-height:44px}
[data-baseweb="input"]:hover,[data-baseweb="select"]>div:hover{border-color:var(--ak-text)!important}
[data-baseweb="input"]:focus-within,[data-baseweb="select"]>div:focus-within{border-color:var(--ak-indigo)!important;box-shadow:var(--ak-focus)!important}
[data-baseweb="tag"]{background:var(--ak-lime-100)!important;border:1px solid var(--ak-lime-200);border-radius:var(--ak-r-chip)!important;color:var(--ak-text)!important}
[data-testid="stExpander"] details{border:1px solid var(--ak-border);border-radius:var(--ak-r-md);background:var(--ak-surface)}
[data-testid="stExpander"] summary{font-weight:700;min-height:48px}
label,[data-testid="stWidgetLabel"] p{font-size:var(--ak-fs-small);font-weight:500;color:var(--ak-text)}

/* вкладки */
[data-testid="stTabs"] button[role="tab"]{min-height:44px;padding:0 16px;font-weight:500;color:var(--ak-text-muted)}
[data-testid="stTabs"] button[role="tab"][aria-selected="true"]{color:var(--ak-text);font-weight:700}
[data-baseweb="tab-highlight"]{background:var(--ak-lime)!important;height:3px!important;border-radius:3px}
[data-baseweb="tab-border"]{background:var(--ak-border)!important}

/* таблица (обёртка canvas) */
[data-testid="stDataFrame"]{border:1px solid var(--ak-border);border-radius:var(--ak-r-lg);overflow:hidden;box-shadow:var(--ak-sh-xs);background:var(--ak-surface)}

/* алерты */
[data-testid="stAlert"]{border-radius:var(--ak-r-md);border-left:4px solid var(--ak-text);background:var(--ak-gray-050);color:var(--ak-text)}
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]){background:var(--ak-amber-100);border-left-color:var(--ak-amber)}
[data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]){background:var(--ak-indigo-050);border-left-color:var(--ak-indigo)}

/* пустые состояния */
.ak-empty{text-align:center;padding:32px 24px;border:1px dashed rgba(77,87,89,.25);border-radius:var(--ak-r-lg);background:rgba(255,255,255,.6)}
.ak-empty__icon{width:48px;height:48px;border-radius:50%;background:var(--ak-lime-100);margin:0 auto 12px;display:grid;place-items:center}
.ak-empty h3{margin:0 0 4px} .ak-empty p{margin:0 auto 12px;max-width:48ch;color:var(--ak-text-muted);font-size:14px}

/* загрузка */
[data-stale="true"]{opacity:.5;transition:opacity var(--ak-dur)}
[data-testid="stApp"][data-test-script-state="running"]::before{content:"";position:fixed;inset:0 0 auto 0;height:3px;z-index:9999;background:linear-gradient(90deg,var(--ak-lime),var(--ak-indigo),var(--ak-lime));background-size:200% 100%;animation:ak-run 1.2s linear infinite}
.ak-skel{border-radius:var(--ak-r-sm);background:linear-gradient(90deg,var(--ak-gray-050) 0%,var(--ak-gray-100) 50%,var(--ak-gray-050) 100%);background-size:200% 100%;animation:ak-shimmer 1.4s linear infinite}
.ak-skel--card{height:112px;border-radius:var(--ak-r-lg)} .ak-skel--chart{height:240px;border-radius:var(--ak-r-lg)} .ak-skel--row{height:40px;margin-bottom:1px}
@keyframes ak-shimmer{to{background-position:-200% 0}} @keyframes ak-run{to{background-position:200% 0}}
@media (prefers-reduced-motion:reduce){.ak-skel,[data-testid="stApp"]::before,.ak-card{animation:none!important;transition:none!important}}

/* адаптивность */
@media (max-width:1279px){.st-key-filters{position:static;max-height:none}[data-testid="stMainBlockContainer"]{padding:16px 16px 48px}}
@media (max-width:767px){[data-testid="stMainBlockContainer"]{padding:12px 12px 40px}.ak-grid{grid-template-columns:repeat(2,1fr);gap:12px}.ak-value{font-size:1.625rem}input,[data-baseweb="select"]{font-size:16px}}
```

**Фрагмент для iframe карты (`index.html`, вместо текущих `#legend`, `.swatch`):**
```css
html,body{background:#F6F7F4;font-family:"Manrope",sans-serif}
#legend{left:16px;bottom:28px;background:rgba(255,255,255,.92);backdrop-filter:blur(6px);border:1px solid #E4E4E4;border-radius:12px;padding:10px 14px;box-shadow:0 1px 2px rgba(77,87,89,.06),0 4px 12px rgba(77,87,89,.06);font-size:13px;font-weight:500;color:#4D5759}
.maplibregl-popup-content{border-radius:12px;padding:8px 12px;border:1px solid #E4E4E4;box-shadow:0 2px 4px rgba(77,87,89,.06),0 12px 28px rgba(77,87,89,.12);font:500 13px "Manrope",sans-serif;color:#4D5759;max-width:280px}
.maplibregl-popup-tip{display:none}
.maplibregl-ctrl-group{border-radius:12px!important;border:1px solid #E4E4E4;box-shadow:0 1px 2px rgba(77,87,89,.06),0 4px 12px rgba(77,87,89,.06)!important}
#basemap{background:#FEF2DA;border-color:#FCBC48}
```
В JS: маска `fill-color: "#F6F7F4"`; фон blankStyle `#F6F7F4`.

**config.toml (дополнить `[theme]`, проверить ключи на 1.50.0):**
```toml
baseRadius = "0.75rem"
borderColor = "#E4E4E4"
dataframeBorderColor = "#E4E4E4"
dataframeHeaderBackgroundColor = "#F1F2F2"
baseFontSize = 15
headingFontWeights = [700, 700, 700, 700, 700, 700]
```
Примечание реализации: правило `h1,h2,h3,p,label,span {font-family: Manrope}` в текущем theme.css лучше заменить наследованием от корня (иконки Material Symbols в expander/селектах могут ломаться из-за `span`).

---

## 11. Факты из кода vs предположения

**Взято из кода (факты):** палитра, радиусы 12/16/4, шрифт Manrope и начертания 400/500/700, отсутствие теней (`box-shadow:none !important`), токены theme.css и config.toml; все метрики, фильтры, колонки таблиц, поля `Org`, показатели `revenue/profit/headcount` и годы 2021–2025, статусы меток, формат чисел и правила «пусто ≠ 0», легенда/кластеры/маска/подложка в index.html, отсутствие тултипов и подсветки выбранной метки, текущие пустые состояния и отсутствие индикатора загрузки, версии Streamlit 1.50.0 / plotly 6.3.1, правило «фиолетовый не на метки и главную кнопку», «циан — только акцент показателей».
**Предположено / предложено мной:** все новые значения (размеры, тени, производные оттенки, тинты), распределение цветов по показателям (индиго/лайм/циан), порядок и состав панели фильтров, год сегментом сверху, слои чипами, колонки Прибыль/Численность/Субъект в таблице, блок «показатели по годам» и Δ, режим «Срез/Организация» графиков с `aggregate` по годам, тултип карты (НП/выручка потребуют новых properties), подсветка выбранной метки, статусы-алерты без красного, пользовательская полоса загрузки; наличие в Streamlit 1.50.0 селекторов (`stMainBlockContainer`, `stExpander`, `stTabs`, `stAlert*`, `stDataFrame`, `data-baseweb`, `data-test-script-state`, `.st-key-*`) и ключей config.toml (`dataframeHeaderBackgroundColor`, `baseRadius`, `fontFaces`) — проверить при реализации; то, что в SPARK-выгрузке нет других числовых показателей по годам (загрузчик читает только выручку, чистую прибыль, среднесписочную численность; сам xlsx я не открывал); логотип не просматривался (цвет «лайм-скругление» взят из описания брендбука); расчёт контрастов выполнен мной по формуле WCAG 2.x.
