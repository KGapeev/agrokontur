"""PDF-отчёт среза. Кириллица вшита шрифтом DejaVu Sans из репозитория."""

from __future__ import annotations

import base64
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image as PilImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from agrokontur.export.book import MOSCOW, moscow_stamp
from agrokontur.export.report import PdfDocument

INK = colors.HexColor("#4D5759")
PAPER = colors.HexColor("#F6F7F4")
LINE = colors.HexColor("#E4E4E4")
_FONTS = False
_FONT_DIR = Path(__file__).resolve().parent / "fonts"


def pdf_file_name(territory: str, moment: datetime | None = None) -> str:
    """agrokontur_<территория>_<дата>.pdf. Слеши и пробелы становятся подчёркиваниями."""

    stamp = moscow_stamp(moment)
    raw = (territory or "территория").strip()
    chars = []
    for char in raw:
        if char.isalnum() or char in "-_":
            chars.append(char)
        else:
            chars.append("_")
    name = "".join(chars).strip("_")
    while "__" in name:
        name = name.replace("__", "_")
    if not name:
        name = "территория"
    if len(name) > 80:
        name = name[:80].rstrip("_")
    return f"agrokontur_{name}_{stamp}.pdf"


def decode_map_image(value: str) -> bytes | None:
    """data-URL снимка карты. Пустая строка и чужой формат сюда не проходят."""

    if not isinstance(value, str) or not value.startswith("data:image") or "," not in value:
        return None
    try:
        raw = base64.b64decode(value.split(",", 1)[1])
    except Exception:
        return None
    if not raw:
        return None
    try:
        with PilImage.open(BytesIO(raw)) as image:
            image.load()
    except Exception:
        return None
    return raw


def build_pdf(document: PdfDocument) -> bytes:
    _fonts()
    buffer = BytesIO()
    width = A4[0] - 28 * mm
    styles = _styles()
    story: list = []
    streams: list[BytesIO] = []
    story.append(Paragraph("АгроКонтур", styles["title"]))
    story.append(Paragraph("Отчёт по текущему срезу", styles["h"]))
    story.append(Spacer(1, 1.5 * mm))
    for line in (
        f"Сформирован: {_clock(document.formed_at)}",
        f"Пользователь: {document.login or 'недоступен'}",
        f"Территория: {document.territory or 'не задана'}",
        f"Версия: {document.version_id}",
    ):
        story.append(Paragraph(_xml(line), styles["body"]))
    if document.disclaimer:
        story.append(Spacer(1, 1 * mm))
        story.append(Paragraph(_xml(document.disclaimer), styles["note"]))
    if document.note:
        story.append(Paragraph(_xml(document.note), styles["note"]))
    _heading(story, "Фильтры и настройки", styles)
    story.append(_table([["Фильтр", "Значение"], *document.filters], [62 * mm, width - 62 * mm], styles))
    _heading(story, "Карта", styles)
    image = _map_image(document.map_image, width, streams)
    if image is None:
        story.append(Paragraph(_xml(document.map_note or "Снимок карты не получен."), styles["body"]))
    else:
        story.append(image)
        story.append(Spacer(1, 1.5 * mm))
        story.append(Paragraph(_xml(document.map_note), styles["note"]))
    if document.marker_legend:
        story.append(Spacer(1, 1.5 * mm))
        story.append(Paragraph("Маркеры организаций", styles["strong"]))
        story.append(
            _table(
                [["Тип", "Цвет"], *document.marker_legend],
                [50 * mm, width - 50 * mm],
                styles,
            )
        )
    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph(_xml(document.population_legend_title or "Население"), styles["strong"]))
    if document.population_legend:
        for line in document.population_legend:
            story.append(Paragraph(_xml(line), styles["body"]))
    else:
        story.append(Paragraph("не задана", styles["body"]))
    _heading(story, "Сводные показатели", styles)
    if document.cards:
        story.append(_table([["Показатель", "Значение", "Пояснение"], *document.cards], [58 * mm, 32 * mm, width - 90 * mm], styles))
    if document.money:
        story.append(Spacer(1, 2 * mm))
        story.append(_table([["Показатель", "Значение", "Пояснение"], *document.money], [40 * mm, 32 * mm, width - 72 * mm], styles))
    if document.bars:
        _heading(story, document.bars_title or "Компании реестра", styles)
        story.append(_table([["Группа", "Компаний"], *document.bars], [width - 30 * mm, 30 * mm], styles))
    _heading(story, "Показатели по годам", styles)
    if document.yearly_rows:
        story.append(Paragraph("Пропуск — нет значения, не ноль. Настоящий ноль остаётся нулём.", styles["note"]))
        story.append(Spacer(1, 1 * mm))
        story.append(
            _table(
                [document.yearly_headers, *document.yearly_rows],
                [width * 0.46, width * 0.16, width * 0.19, width * 0.19],
                styles,
            )
        )
    else:
        story.append(Paragraph("нет данных", styles["body"]))
    _heading(story, "Расчёты", styles)
    if document.calculations:
        story.append(
            _table(
                [["Показатель", "Значение", "Пояснение"], *document.calculations],
                [62 * mm, 40 * mm, width - 102 * mm],
                styles,
            )
        )
    else:
        story.append(Paragraph("нет данных", styles["body"]))
    if document.leaders:
        _heading(story, "Крупнейшие компании среза", styles)
        story.append(_table([["Компания", "Порядок"], *document.leaders], [width - 70 * mm, 70 * mm], styles))
    _heading(story, "Сигналы для разбора", styles)
    if document.signals_note:
        story.append(Paragraph(_xml(document.signals_note), styles["note"]))
    if document.signals:
        for line in document.signals:
            story.append(Paragraph(_xml(line), styles["body"]))
            story.append(Spacer(1, 1 * mm))
    else:
        story.append(Paragraph("Сигналов нет. По порогам этой территории разбирать нечего.", styles["body"]))
    _heading(story, "Сводная таблица", styles)
    story.append(Paragraph("Та же территориальная часть, что шапка и карта, с учётом фильтров.", styles["note"]))
    story.append(Spacer(1, 1 * mm))
    if document.table_rows:
        weights = (0.34, 0.09, 0.09, 0.10, 0.13, 0.13, 0.12)
        story.append(_table([document.table_headers, *document.table_rows], [width * item for item in weights], styles))
    else:
        story.append(Paragraph(_xml(document.table_empty or "В контуре нет строк реестра"), styles["body"]))
    if document.quality_note:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(_xml(document.quality_note), styles["body"]))
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title="AgroKontur",
        author="AgroKontur",
    )
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()


def _fonts() -> None:
    global _FONTS
    if _FONTS:
        return
    pdfmetrics.registerFont(TTFont("DejaVu", str(_FONT_DIR / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVuBold", str(_FONT_DIR / "DejaVuSans-Bold.ttf")))
    _FONTS = True


def _styles() -> dict[str, ParagraphStyle]:
    common = {"fontName": "DejaVu", "textColor": INK, "alignment": TA_LEFT}
    return {
        "title": ParagraphStyle("ak-title", fontName="DejaVuBold", fontSize=16, leading=20, textColor=INK, spaceAfter=1 * mm),
        "h": ParagraphStyle("ak-h", fontName="DejaVuBold", fontSize=12, leading=15, textColor=INK, spaceBefore=1 * mm),
        "strong": ParagraphStyle("ak-strong", fontName="DejaVuBold", fontSize=9, leading=12, textColor=INK),
        "body": ParagraphStyle("ak-body", fontSize=9, leading=12, **common),
        "cell": ParagraphStyle("ak-cell", fontSize=8, leading=10, **common),
        "head": ParagraphStyle("ak-head", fontName="DejaVuBold", fontSize=8, leading=10, textColor=INK),
        "note": ParagraphStyle("ak-note", fontName="DejaVu", fontSize=8, leading=10, textColor=INK, alignment=TA_LEFT),
    }


def _heading(story: list, text: str, styles: dict[str, ParagraphStyle]) -> None:
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(_xml(text), styles["h"]))
    story.append(Spacer(1, 1.2 * mm))


def _table(rows: list, widths: list[float], styles: dict[str, ParagraphStyle]) -> Table:
    body = []
    for index, row in enumerate(rows):
        style = styles["head"] if index == 0 else styles["cell"]
        body.append([Paragraph(_xml(cell), style) for cell in row])
    table = Table(body, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), PAPER),
                ("TEXTCOLOR", (0, 0), (-1, -1), INK),
                ("FONTNAME", (0, 0), (-1, -1), "DejaVu"),
                ("GRID", (0, 0), (-1, -1), 0.3, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _map_image(data: bytes | None, width: float, streams: list[BytesIO]):
    if not data:
        return None
    try:
        stream = BytesIO(data)
        reader = ImageReader(stream)
        pixel_w, pixel_h = reader.getSize()
        stream.seek(0)
    except Exception:
        return None
    if pixel_w <= 0 or pixel_h <= 0:
        return None
    draw_w = width
    draw_h = draw_w * pixel_h / pixel_w
    max_h = 115 * mm
    if draw_h > max_h:
        draw_h = max_h
        draw_w = draw_h * pixel_w / pixel_h
    streams.append(stream)
    return Image(stream, width=draw_w, height=draw_h)


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("DejaVu", 8)
    canvas.setFillColor(INK)
    canvas.drawString(14 * mm, 8 * mm, "АгроКонтур")
    canvas.drawRightString(A4[0] - 14 * mm, 8 * mm, str(doc.page))
    canvas.restoreState()


def _clock(moment: datetime) -> str:
    current = moment
    if current.tzinfo is None:
        current = current.replace(tzinfo=MOSCOW)
    return current.astimezone(MOSCOW).strftime("%d.%m.%Y %H:%M") + " МСК"


def _xml(value: object) -> str:
    text = "" if value is None else str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br/>")
    )
