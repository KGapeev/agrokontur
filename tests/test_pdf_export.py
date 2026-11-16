"""PDF среза: кириллица, фильтры, сводная таблица и снимок карты."""

from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw
from pypdf import PdfReader

from agrokontur.domain.analysis import TerritoryFacts
from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.models import Filters, Org, Selection
from agrokontur.export.pdf import build_pdf, decode_map_image, pdf_file_name
from agrokontur.export.report import SliceScope, assemble_report, parse_camera, pdf_control, pdf_ready, report_signature
from agrokontur.geo.contours import UNAPPROVED, catalog
from agrokontur.geo.population_filter import bands_covering
from agrokontur.ui.view import build_slice, focus_population, territory_table_rows

ROOT = Path(__file__).resolve().parents[1]
MOSCOW = ZoneInfo("Europe/Moscow")


def _png() -> bytes:
    image = Image.new("RGB", (120, 64), (246, 247, 244))
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 16, 28, 36), fill=(252, 188, 72), outline=(77, 87, 89))
    draw.rectangle((40, 18, 58, 36), fill=(88, 88, 248))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _text(payload: bytes) -> str:
    reader = PdfReader(BytesIO(payload))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _plain(payload: bytes) -> str:
    return _text(payload).replace("\u00a0", " ")


def _images(payload: bytes) -> int:
    reader = PdfReader(BytesIO(payload))
    return sum(len(page.images) for page in reader.pages)


def _russia_view():
    orgs = example_orgs()
    cells = example_financials()
    view = build_slice(
        orgs,
        cells,
        Selection(),
        Filters(),
        geoms=[],
        fit_token="russia",
        territory_name="Россия",
        contour_note="",
        show_revenue=True,
        show_profit=True,
        show_headcount=False,
    )
    scope = SliceScope(
        population_available=True,
        facts=TerritoryFacts(1_000.0, 40_000, 1, 1, ""),
    )
    return view, cells, scope


def test_pdf_filename_uses_territory_and_date():
    moment = datetime(2026, 11, 16, 12, 0, tzinfo=MOSCOW)
    name = pdf_file_name("Россия / Центральный федеральный округ", moment)
    assert name == "agrokontur_Россия_Центральный_федеральный_округ_20261116.pdf"


def test_pdf_russia_without_filters_keeps_cyrillic_table_and_map():
    view, cells, scope = _russia_view()
    moment = datetime(2026, 11, 16, 15, 0, tzinfo=MOSCOW)
    document = assemble_report(
        view,
        cells,
        login="analyst",
        version_id=7,
        scope=scope,
        formed_at=moment,
        map_image=_png(),
        disclaimer=UNAPPROVED,
    )
    payload = build_pdf(document)
    text = _plain(payload)
    assert "АгроКонтур" in text
    assert "analyst" in text
    assert "16.11.2026 15:00 МСК" in text
    assert "Россия" in text
    assert "не задан" in text
    assert "Поиск" in text
    assert "Численность населения" in text
    assert "Субъект" in text
    rows = territory_table_rows(view)
    assert rows == [
        {
            "Субъект": "Примерский край",
            "СУЗы": 2,
            "Вузы": 1,
            "Школы": 0,
            "Компании": 7,
            "На карте": 8,
            "Сигнал": "нет",
        }
    ]
    assert "Примерский край" in text
    assert "210,0" in text
    for row in rows:
        assert row["Субъект"] in text
        assert str(row["Компании"]) in text
        assert str(row["СУЗы"]) in text
    assert _images(payload) >= 1
    assert decode_map_image("data:image/png;base64,abc") is None


def test_pdf_district_and_population_under_50k_follows_the_filter():
    book = catalog()
    subjects = book.subjects_of("central")
    kept_subject = subjects[0]
    dropped_subject = subjects[1]
    kept = Org(
        row_id="in-range",
        type="company",
        name="В диапазоне",
        address="адрес",
        status="on_map",
        subject_code=kept_subject.code,
        subject_name=kept_subject.name,
        inn="7700000101",
    )
    dropped = Org(
        row_id="out-range",
        type="company",
        name="Вне диапазона",
        address="адрес",
        status="on_map",
        subject_code=dropped_subject.code,
        subject_name=dropped_subject.name,
        inn="7700000102",
    )
    district = book.districts["central"]
    codes = {item.code for item in subjects}
    view = build_slice(
        [kept, dropped],
        [],
        Selection(subject_codes=codes),
        Filters(),
        geoms=[],
        fit_token="district:central",
        territory_name=f"Россия / {district}",
        contour_note="",
        show_revenue=True,
        show_profit=True,
        show_headcount=False,
    )
    focus_population(view, {kept.row_id}, [])
    scope = SliceScope(
        district_name=district,
        population_available=True,
        population_active=True,
        population_lo=0,
        population_hi=50_000,
        population_bands=tuple(bands_covering(0, 50_000)),
        population_caption="Фильтр населения: до 50 тыс.",
        facts=TerritoryFacts(1_000.0, 40_000, 2, 2, ""),
    )
    document = assemble_report(
        view,
        [],
        login="analyst",
        version_id=3,
        scope=scope,
        map_image=_png(),
        disclaimer=UNAPPROVED,
    )
    payload = build_pdf(document)
    text = _plain(payload)
    rows = territory_table_rows(view)
    assert len(rows) == 1
    assert rows[0]["Субъект"] == kept_subject.name
    assert rows[0]["Компании"] == 1
    assert district in text
    assert "до 50 тыс." in text
    assert "не задан" in text
    assert kept_subject.name in text
    assert dropped_subject.name not in text
    assert "Вне диапазона" not in text
    assert "в реестре 2" in text
    assert "40 000 чел." in text
    assert _images(payload) >= 1


def test_long_summary_table_repeats_header_on_the_next_page():
    orgs = [
        Org(
            row_id=f"row-{index}",
            type="company",
            name=f"Компания {index}",
            address="адрес",
            status="on_map",
            subject_code=f"sub-{index}",
            subject_name=f"Субъект {index:02d}",
            inn=f"{7700001000 + index:010d}",
        )
        for index in range(100)
    ]
    view = build_slice(
        orgs,
        [],
        Selection(),
        Filters(),
        geoms=[],
        fit_token="russia",
        territory_name="Россия",
        contour_note="",
        show_revenue=False,
        show_profit=False,
        show_headcount=False,
    )
    document = assemble_report(
        view,
        [],
        login="analyst",
        version_id=1,
        scope=SliceScope(),
        map_image=_png(),
    )
    reader = PdfReader(BytesIO(build_pdf(document)))
    assert len(reader.pages) >= 2
    last = reader.pages[-1].extract_text() or ""
    assert "СУЗы" in last
    assert "На карте" in last
    assert "Сводная таблица" not in last
    assert "Субъект" in last


def test_missing_school_registry_is_an_off_layer_in_the_pdf():
    view, cells, scope = _russia_view()
    view.filters.types_on.add("school")
    scope.schools_present = False
    document = assemble_report(
        view,
        cells,
        login="analyst",
        version_id=7,
        scope=scope,
        formed_at=datetime(2026, 11, 16, 15, 0, tzinfo=MOSCOW),
        map_image=_png(),
    )
    assert ("Школы", "выключен") in document.filters
    assert ("Школы", "включён") not in document.filters
    assert ("Школы", "0", "на карте · в реестре 0") in document.cards
    text = _plain(build_pdf(document))
    assert "Школы" in text
    assert "выключен" in text
    assert "в реестре 0" in text


def test_map_move_retires_the_previous_snapshot():
    view, _cells, scope = _russia_view()
    sig = report_signature(view, scope, 1)
    taken = parse_camera({"event": "snapshot", "lng": 37.6173, "lat": 55.7558, "zoom": 4.2, "bearing": 0, "pitch": 0})
    moved = parse_camera({"event": "camera", "lng": 30.3, "lat": 59.9, "zoom": 6.5})
    assert taken == (37.6173, 55.7558, 4.2, 0.0, 0.0)
    assert pdf_ready("tok", "tok", sig, sig, taken, taken)
    assert not pdf_ready("tok", "tok", sig, sig, taken, moved)
    assert not pdf_ready("tok", "tok", sig, sig + "x", taken, taken)
    # Снимок уже пришёл. Сдвиг не должен оставлять вечное «Снимаем карту…».
    assert pdf_control("tok", "tok", sig, sig, taken, taken) == "ready"
    assert pdf_control("tok", "tok", sig, sig, taken, moved) == "ask"
    assert pdf_control("tok", "", sig, sig, None, None) == "waiting"


def test_map_component_can_capture_the_current_frame():
    html = (ROOT / "src" / "agrokontur" / "ui" / "map_component" / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "preserveDrawingBuffer: true" in html
    assert "snapshot_token" in html
    assert "composeSnapshot" in html
    assert 'map.on("moveend"' in html
    assert 'event: "camera"' in html
    font = ROOT / "src" / "agrokontur" / "export" / "fonts" / "DejaVuSans.ttf"
    bold = ROOT / "src" / "agrokontur" / "export" / "fonts" / "DejaVuSans-Bold.ttf"
    assert font.is_file() and font.stat().st_size > 100_000
    assert bold.is_file() and bold.stat().st_size > 100_000
