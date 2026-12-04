"""Case report: a finished case's audit packet rendered as a designed PDF.

The packet is what the interface exports as JSON (run, model, graph and prompt versions, note SHA-256, each code
with its path, evidence, rules and sources, the codes not reported, the surgeon's answers, the signed addendum).
The note itself is included only when the request carries it, with the evidence spans highlighted per code; by
default a report holds quotes only.

Type is IBM Plex Sans and Mono (the interface's typefaces, Latin subset, bundled in assets/fonts under the SIL
Open Font License). `story_text` returns the report's text in reading order, for tests and accessibility checks.
"""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from pydantic import BaseModel, model_validator
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (BaseDocTemplate, Flowable, Frame, KeepTogether, NextPageTemplate, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

ASSETS = Path(__file__).parent / "assets"


# ---------------------------------------------------------------- request model (mirrors frontend audit.ts)

class ReportCase(BaseModel):
    run_id: str | None
    model: str | None
    prompt_version: str | None
    graph_version: str | None
    note_sha256: str
    procedures: str
    navigation_steps: int


class ReportCode(BaseModel):
    code: str
    descriptor: str
    units: int
    modifiers: list[str] = []
    confidence: str
    rationale: str
    path: list[str] = []
    evidence: list[str] = []
    rules: list[str] = []
    sources: list[str] = []


class ReportRejected(BaseModel):
    code: str
    descriptor: str | None = None
    reason: str
    kind: str | None = None


class ReportAnswer(BaseModel):
    id: str
    question: str
    answer: str
    value: Any = None
    answered_at: str


class ReportAddendum(BaseModel):
    text: str
    signed_by: str
    signed_at: str


class OpenQuestion(BaseModel):
    id: str
    question: str


class AuditPacket(BaseModel):
    tool: str
    exported_at: str
    case: ReportCase
    codes: list[ReportCode]
    not_reported: list[ReportRejected] = []
    answers: list[ReportAnswer] = []
    open_questions: list[OpenQuestion] = []     # raised but not yet answered
    addendum: ReportAddendum | None = None


class Highlight(BaseModel):
    start: int          # Unicode code-point offsets into the note, end exclusive
    end: int
    code: str


class ReportRequest(BaseModel):
    packet: AuditPacket
    note: str | None = None
    highlights: list[Highlight] = []

    @model_validator(mode="after")
    def _highlights_fit_the_note(self) -> "ReportRequest":
        if self.highlights and self.note is None:
            raise ValueError("highlights need the note")
        for h in self.highlights:
            if not 0 <= h.start < h.end <= len(self.note or ""):
                raise ValueError(f"highlight {h.start}-{h.end} is outside the note")
        return self


# ---------------------------------------------------------------- design

NAVY = colors.HexColor("#122E45")
INK = colors.HexColor("#1B2B3A")
MUTED = colors.HexColor("#5E6E7C")
FAINT = colors.HexColor("#8A98A5")
TEAL = colors.HexColor("#0B7E8C")
TEAL_SOFT = colors.HexColor("#E7F4F5")
GOLD = colors.HexColor("#E89A3A")
RULE = colors.HexColor("#DCE4EA")
PANEL = colors.HexColor("#F5F8FA")
WHITE = colors.white
CONFIDENCE = {"high": ("#2E8B57", "#E5F4EC"), "moderate": ("#B7791F", "#FBF1DF"), "medium": ("#B7791F", "#FBF1DF"),
              "low": ("#C0503F", "#FBE6E2")}
# One color per reported code: a strong tone for strips and labels, a soft tone for highlighted evidence.
CODE_COLORS = [("#0B7E8C", "#D7EEF0"), ("#C77A1C", "#FBE7CC"), ("#3D5FC4", "#DFE6FA"), ("#3E8E41", "#E0F1DD"),
               ("#B2457A", "#F7DDEA"), ("#6B4FB8", "#E8E1F7"), ("#A07A00", "#FFF1BF"), ("#2B8A7E", "#D6F0EA")]

PAGE_W, PAGE_H = letter
MARGIN = 18 * mm
BAND_H = 30 * mm             # first-page header band
TITLE_MAX = 48

_FONTS_READY = False


def _fonts() -> None:
    """IBM Plex Sans and Mono (SIL Open Font License, assets/fonts/OFL.txt), the interface's typefaces."""
    global _FONTS_READY
    if _FONTS_READY:
        return
    base = ASSETS / "fonts"
    for name, file in (("Plex", "IBMPlexSans-Regular"), ("Plex-Italic", "IBMPlexSans-Italic"),
                       ("Plex-Medium", "IBMPlexSans-Medium"), ("Plex-SemiBold", "IBMPlexSans-SemiBold"),
                       ("Plex-Bold", "IBMPlexSans-Bold"), ("Plex-BoldItalic", "IBMPlexSans-BoldItalic"),
                       ("PlexMono", "IBMPlexMono-Regular"), ("PlexMono-Medium", "IBMPlexMono-Medium")):
        pdfmetrics.registerFont(TTFont(name, str(base / f"{file}.ttf")))
    pdfmetrics.registerFontFamily("Plex", normal="Plex", bold="Plex-SemiBold", italic="Plex-Italic",
                                  boldItalic="Plex-BoldItalic")
    _FONTS_READY = True


def _styles() -> dict[str, ParagraphStyle]:
    def ps(name: str, **kw) -> ParagraphStyle:
        base = {"fontName": "Plex", "fontSize": 9, "leading": 13.4, "textColor": INK}
        return ParagraphStyle(name, **{**base, **kw})
    return {
        "body": ps("body"),
        "small": ps("small", fontSize=8, leading=11.2, textColor=MUTED),
        "tiny": ps("tiny", fontSize=7, leading=9.4, textColor=FAINT),
        "title": ps("title", fontName="Plex-Bold", fontSize=21, leading=25, textColor=NAVY),
        "subtitle": ps("subtitle", fontSize=9.4, leading=13.6, textColor=MUTED),
        "section": ps("section", fontName="Plex-SemiBold", fontSize=8, leading=10, textColor=TEAL),
        "code": ps("code", fontName="PlexMono-Medium", fontSize=12.5, leading=15, textColor=NAVY),
        "codebig": ps("codebig", fontName="PlexMono-Medium", fontSize=16, leading=19),
        "desc": ps("desc", fontName="Plex-SemiBold", fontSize=10, leading=13.4, textColor=NAVY),
        "quote": ps("quote", fontName="Plex-Italic", fontSize=8.9, leading=12.8),
        "stat": ps("stat", fontName="Plex-SemiBold", fontSize=19, leading=22, textColor=NAVY),
        "statlabel": ps("statlabel", fontSize=7.6, leading=9.6, textColor=MUTED),
        "label": ps("label", fontName="Plex-Medium", fontSize=6.8, leading=9, textColor=FAINT),
        "note": ps("note", fontSize=8.8, leading=13.4),
        "answer": ps("answer", fontName="Plex-SemiBold", fontSize=9, leading=12, textColor=TEAL),
    }


def _t(text: Any) -> str:
    """Escape text for reportlab's paragraph markup and keep line breaks."""
    return escape(str(text)).replace("\n", "<br/>")


def _when(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%b %d, %Y · %H:%M UTC")
    except ValueError:      # an unparseable time is still shown, as given, rather than dropped
        return iso


def case_title(p: AuditPacket) -> str:
    """The case's title: the guideline area most reported codes belong to (the first element of their path), or
    the procedure summary's first clause when no code has a path."""
    areas = [c.path[0] for c in p.codes if c.path]
    if areas:
        return max(dict.fromkeys(areas), key=areas.count)
    return short_title(p.case.procedures)


def short_title(summary: str, limit: int = TITLE_MAX) -> str:
    """A title for the report: the first clause of the procedure summary, cut at a word boundary."""
    text = " ".join((summary or "").split()) or "Coding case"
    first = text.split(";")[0].split(":")[0].strip()
    # Prefer the procedure name before its qualifiers ("... of the aortic arch", "... with selective ...").
    heads = [first.split(sep)[0].strip() for sep in (",", " of the ", " with ", " via ", " and ")]
    heads = [h for h in heads if 12 <= len(h) < len(first)]
    if heads:
        first = min(heads, key=len)
    if len(first) <= limit:
        return first
    cut = first[:limit - 1].rsplit(" ", 1)[0].rstrip(",")
    return f"{cut}…"


# ---------------------------------------------------------------- small drawn elements

class Pill(Flowable):
    """A rounded label (confidence, status)."""

    def __init__(self, text: str, fg: str, bg: str, size: float = 7.2) -> None:
        super().__init__()
        self.text, self.fg, self.bg, self.size = text, colors.HexColor(fg), colors.HexColor(bg), size
        self.width = pdfmetrics.stringWidth(text, "Plex-SemiBold", size) + 12
        self.height = size + 6

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(self.bg)
        c.roundRect(0, 0, self.width, self.height, self.height / 2, stroke=0, fill=1)
        c.setFillColor(self.fg)
        c.setFont("Plex-SemiBold", self.size)
        c.drawCentredString(self.width / 2, 3.2, self.text)


class NumberDot(Flowable):
    """A small filled circle with a number."""

    def __init__(self, number: int, color, size: float = 13) -> None:
        super().__init__()
        self.number, self.color, self.width, self.height = number, color, size, size

    def draw(self) -> None:
        r = self.width / 2
        self.canv.setFillColor(self.color)
        self.canv.circle(r, r, r, stroke=0, fill=1)
        self.canv.setFillColor(WHITE)
        self.canv.setFont("Plex-SemiBold", 7)
        self.canv.drawCentredString(r, r - 2.4, str(self.number))


class GradientRule(Flowable):
    """A thin rule shading from teal to gold."""

    def __init__(self, width: float, height: float = 2) -> None:
        super().__init__()
        self.width, self.height = width, height

    def draw(self) -> None:
        steps = 80
        for i in range(steps):
            t = i / (steps - 1)
            self.canv.setFillColor(colors.Color(TEAL.red + (GOLD.red - TEAL.red) * t,
                                                TEAL.green + (GOLD.green - TEAL.green) * t,
                                                TEAL.blue + (GOLD.blue - TEAL.blue) * t))
            self.canv.rect(self.width * i / steps, 0, self.width / steps + 0.4, self.height, stroke=0, fill=1)


class SectionHead(Flowable):
    """An uppercase section label with a number and a hairline to the right edge."""

    def __init__(self, number: int, text: str, width: float) -> None:
        super().__init__()
        self.number, self.text, self.width, self.height = number, text, width, 16

    def wrap(self, aw, ah):
        return self.width, self.height + 8

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(TEAL)
        c.circle(6, 7, 6, stroke=0, fill=1)
        c.setFillColor(WHITE)
        c.setFont("Plex-SemiBold", 7)
        c.drawCentredString(6, 4.6, str(self.number))
        c.setFillColor(NAVY)
        c.setFont("Plex-SemiBold", 9.5)
        label = self.text.upper()
        c.drawString(18, 3.8, label)
        x = 18 + pdfmetrics.stringWidth(label, "Plex-SemiBold", 9.5) + 8
        c.setStrokeColor(RULE)
        c.setLineWidth(0.7)
        c.line(x, 7, self.width, 7)


def _first_page(title: str, prepared: str, ref: str):
    def draw(c: rl_canvas.Canvas, doc) -> None:
        c.saveState()
        c.setFillColor(NAVY)
        c.rect(0, PAGE_H - BAND_H, PAGE_W, BAND_H, stroke=0, fill=1)
        # A white disc behind the mark keeps its colours true on the navy band.
        c.setFillColor(WHITE)
        c.circle(MARGIN + 9 * mm, PAGE_H - BAND_H / 2, 10.5 * mm, stroke=0, fill=1)
        c.drawImage(str(ASSETS / "mark.png"), MARGIN, PAGE_H - BAND_H / 2 - 9 * mm, 18 * mm, 18 * mm, mask="auto")
        c.setFillColor(WHITE)
        c.setFont("Plex-SemiBold", 16)
        c.drawString(MARGIN + 22 * mm, PAGE_H - BAND_H / 2 + 1.2 * mm, "MedNav")
        c.setFillColor(colors.HexColor("#9FD3D9"))
        c.setFont("Plex", 8.5)
        c.drawString(MARGIN + 22 * mm, PAGE_H - BAND_H / 2 - 4.2 * mm, "Procedure coding report")
        c.setFillColor(colors.HexColor("#C9D6E0"))
        c.setFont("Plex", 7.6)
        c.drawRightString(PAGE_W - MARGIN, PAGE_H - BAND_H / 2 + 1.6 * mm, f"Prepared {prepared}")
        c.drawRightString(PAGE_W - MARGIN, PAGE_H - BAND_H / 2 - 3 * mm, f"Case reference {ref}")
        # Teal-to-gold edge under the band.
        steps = 120
        for i in range(steps):
            t = i / (steps - 1)
            c.setFillColor(colors.Color(TEAL.red + (GOLD.red - TEAL.red) * t, TEAL.green + (GOLD.green - TEAL.green) * t,
                                        TEAL.blue + (GOLD.blue - TEAL.blue) * t))
            c.rect(PAGE_W * i / steps, PAGE_H - BAND_H - 1.6, PAGE_W / steps + 0.4, 1.6, stroke=0, fill=1)
        c.restoreState()
    return draw


def _later_pages(title: str):
    def draw(c: rl_canvas.Canvas, doc) -> None:
        c.saveState()
        c.drawImage(str(ASSETS / "mark.png"), MARGIN, PAGE_H - 14 * mm, 6 * mm, 6 * mm, mask="auto")
        c.setFont("Plex-SemiBold", 8)
        c.setFillColor(NAVY)
        c.drawString(MARGIN + 8 * mm, PAGE_H - 12 * mm, "MedNav")
        c.setFont("Plex", 8)
        c.setFillColor(MUTED)
        c.drawString(MARGIN + 21 * mm, PAGE_H - 12 * mm, f"·  {title}")
        c.setStrokeColor(RULE)
        c.setLineWidth(0.6)
        c.line(MARGIN, PAGE_H - 16 * mm, PAGE_W - MARGIN, PAGE_H - 16 * mm)
        c.restoreState()
    return draw


class _NumberedCanvas(rl_canvas.Canvas):
    """Adds the footer with 'Page x of y' once the page count is known."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._pages: list[dict] = []

    def showPage(self) -> None:
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self.setStrokeColor(RULE)
            self.setLineWidth(0.6)
            self.line(MARGIN, 14 * mm, PAGE_W - MARGIN, 14 * mm)
            self.setFont("Plex", 6.8)
            self.setFillColor(FAINT)
            self.drawString(MARGIN, 10 * mm, "Codes are recommendations for review by a certified coder. "
                                             "MedNav does not submit claims.")
            self.drawRightString(PAGE_W - MARGIN, 10 * mm, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


# ---------------------------------------------------------------- sections

def _table(data: list, widths: list[float], style: list) -> Table:
    t = Table(data, colWidths=widths)
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), *style]))
    return t


def _title_block(p: AuditPacket, st: dict, width: float) -> list:
    summary = " ".join((p.case.procedures or "").split())
    title = case_title(p)
    out: list = [Paragraph(_t(title), st["title"])]
    if summary and summary != title:
        out += [Spacer(1, 3), Paragraph(_t(summary), st["subtitle"])]
    return out + [Spacer(1, 10)]


def _stats(p: AuditPacket, st: dict, width: float) -> list:
    tiles = [(str(len(p.codes)), "codes reported", TEAL),
             (f"{len(p.answers)}" + (f" / {len(p.answers) + len(p.open_questions)}" if p.open_questions else ""),
              "surgeon answers", GOLD),
             (str(len(p.not_reported)), "considered, not reported", colors.HexColor("#7C8A96")),
             ("Signed" if p.addendum else "Not signed", "surgeon addendum",
              colors.HexColor("#2E8B57") if p.addendum else colors.HexColor("#C0503F"))]
    cells = [[Paragraph(_t(v), st["stat"]), Spacer(1, 2), Paragraph(_t(label), st["statlabel"])] for v, label, _ in tiles]
    gap = 6
    w = (width - gap * 3) / 4
    row, widths, style = [], [], []
    for i, cell in enumerate(cells):
        row.append(cell)
        widths.append(w)
        col = 2 * i
        style += [("BACKGROUND", (col, 0), (col, 0), PANEL), ("LINEABOVE", (col, 0), (col, 0), 2.4, tiles[i][2]),
                  ("LEFTPADDING", (col, 0), (col, 0), 9), ("TOPPADDING", (col, 0), (col, 0), 8),
                  ("BOTTOMPADDING", (col, 0), (col, 0), 8)]
        if i < 3:
            row.append("")
            widths.append(gap)
    return [_table([row], widths, style), Spacer(1, 14)]


def _confidence_pill(level: str) -> Pill:
    fg, bg = CONFIDENCE.get(level, ("#5E6E7C", "#EEF2F5"))
    return Pill(level.capitalize(), fg, bg)


def _billing_summary(p: AuditPacket, colors_of: dict, st: dict, width: float) -> list:
    head = [Paragraph(h, st["label"]) for h in ("CODE", "DESCRIPTION", "UNITS", "MODIFIERS", "CONFIDENCE")]
    rows = [head]
    for c in p.codes:
        strong = colors_of[c.code][0]
        rows.append([Paragraph(f"<font color='{strong}'>{_t(c.code)}</font>", st["code"]),
                     Paragraph(_t(c.descriptor), st["body"]), Paragraph(str(c.units), st["body"]),
                     Paragraph(_t(", ".join(c.modifiers)) or "<font color='#8A98A5'>none</font>", st["body"]),
                     _confidence_pill(c.confidence)])
    widths = [22 * mm, width - 22 * mm - 14 * mm - 22 * mm - 26 * mm, 14 * mm, 22 * mm, 26 * mm]
    style = [("LINEBELOW", (0, 0), (-1, 0), 0.9, NAVY), ("TOPPADDING", (0, 1), (-1, -1), 6),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("LEFTPADDING", (0, 0), (-1, -1), 5),
             ("VALIGN", (0, 1), (-1, -1), "MIDDLE")]
    for r in range(1, len(rows)):
        if r % 2 == 0:
            style.append(("BACKGROUND", (0, r), (-1, r), PANEL))
        style.append(("LINEBELOW", (0, r), (-1, r), 0.4, RULE))
    if not p.codes:
        rows.append([Paragraph("No codes were reported.", st["small"]), "", "", "", ""])
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle(style))
    return [t]


def _code_detail(c: ReportCode, strong: str, soft: str, st: dict, width: float) -> Flowable:
    inner_w = width - 10 * mm
    parts: list = [_table([[Paragraph(f"<font color='{strong}'>{_t(c.code)}</font>", st["codebig"]),
                            Paragraph(_t(c.descriptor), st["desc"])]], [24 * mm, inner_w - 24 * mm],
                          [("VALIGN", (0, 0), (-1, -1), "MIDDLE")])]
    if c.path:
        crumbs = "  <font color='#C2CCD4'>›</font>  ".join(_t(x) for x in c.path)
        parts += [Spacer(1, 4), Paragraph(f"<font color='#8A98A5'>Guideline path</font>   {crumbs}", st["small"])]
    if c.rationale:
        parts += [Spacer(1, 6), Paragraph("WHY THIS CODE", st["label"]), Spacer(1, 2), Paragraph(_t(c.rationale), st["body"])]
    if c.evidence:
        parts += [Spacer(1, 6), Paragraph("EVIDENCE IN THE NOTE", st["label"]), Spacer(1, 3)]
        for q in c.evidence:
            parts += [_table([[Paragraph(f"“{_t(q)}”", st["quote"])]], [inner_w],
                             [("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(soft)),
                              ("LINEBEFORE", (0, 0), (0, -1), 2.4, colors.HexColor(strong)),
                              ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 4),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 6)]),
                      Spacer(1, 3)]
    if c.rules or c.sources:
        parts += [Spacer(1, 3)]
        for r in c.rules:
            parts.append(Paragraph(f"<font name='Plex-SemiBold' color='#E89A3A'>RULE</font>   {_t(r)}", st["small"]))
        if c.sources:
            parts.append(Paragraph(f"<font name='Plex-SemiBold' color='#8A98A5'>SOURCE</font>   {_t('; '.join(c.sources))}",
                                   st["small"]))
    box = _table([[parts]], [width], [("BOX", (0, 0), (-1, -1), 0.6, RULE),
                                       ("LINEBEFORE", (0, 0), (0, -1), 4, colors.HexColor(strong)),
                                       ("LEFTPADDING", (0, 0), (-1, -1), 5 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 5 * mm),
                                       ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)])
    return KeepTogether([box, Spacer(1, 7)])


def _surgeon_answers(p: AuditPacket, st: dict, width: float) -> list:
    if not p.answers and not p.open_questions:
        return [Paragraph("The note documented every deciding fact; no questions were needed.", st["small"])]
    out: list = []
    if p.open_questions:
        items = [[NumberDot(i, colors.HexColor("#C0503F")), Paragraph(_t(q.question), st["body"])]
                 for i, q in enumerate(p.open_questions, 1)]
        box = [Paragraph(f"<font name='Plex-SemiBold' color='#C0503F'>Awaiting the surgeon</font>  ·  "
                         f"{len(p.open_questions)} question{'s' if len(p.open_questions) != 1 else ''} still open; the "
                         "affected codes are withheld until answered.", st["small"]), Spacer(1, 5),
               _table(items, [6 * mm, width - 6 * mm - 16 * mm], [("LEFTPADDING", (1, 0), (1, -1), 8),
                                                                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5)])]
        out += [_table([[box]], [width], [("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FDF1EE")),
                                          ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#C0503F")),
                                          ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 8),
                                          ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]), Spacer(1, 8)]
    if not p.answers:
        return out
    rows = []
    for i, a in enumerate(p.answers, 1):
        rows.append([NumberDot(i, GOLD), [Paragraph(_t(a.question), st["body"]), Spacer(1, 3),
                           Pill(f"Answer: {a.answer}", "#0B7E8C", "#E7F4F5", size=7.6)],
                     Paragraph(_t(_when(a.answered_at)), st["tiny"])])
    style = [("LEFTPADDING", (1, 0), (1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
             ("LINEBELOW", (1, 0), (-1, -2), 0.4, RULE), ("TOPPADDING", (0, 1), (-1, -1), 7)]
    return out + [_table(rows, [6 * mm, width - 6 * mm - 36 * mm, 36 * mm], style)]


def _addendum(p: AuditPacket, st: dict, width: float) -> list:
    if not p.addendum:
        return [Paragraph("The surgeon has not signed an addendum for this case.", st["small"])]
    a = p.addendum
    sig = _table([[Paragraph(f"<font name='Plex-BoldItalic' size='11' color='#122E45'>{_t(a.signed_by)}</font>",
                             st["body"]),
                   Paragraph(_t(_when(a.signed_at)), st["small"])],
                  [Paragraph("Electronically signed by", st["tiny"]), Paragraph("Date and time", st["tiny"])]],
                 [width * 0.55, width * 0.45 - 16 * mm],
                 [("LINEBELOW", (0, 0), (-1, 0), 0.8, NAVY), ("BOTTOMPADDING", (0, 0), (-1, 0), 3),
                  ("TOPPADDING", (0, 1), (-1, 1), 3), ("VALIGN", (0, 0), (-1, -1), "BOTTOM")])
    return [_table([[[Paragraph(_t(a.text), st["body"]), Spacer(1, 14), sig]]], [width],
                   [("BACKGROUND", (0, 0), (-1, -1), PANEL), ("LINEBEFORE", (0, 0), (0, -1), 3, TEAL),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 8 * mm),
                    ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)])]


def _not_reported(p: AuditPacket, st: dict, width: float) -> list:
    rows = [[Paragraph(h, st["label"]) for h in ("CODE", "DESCRIPTION", "WHY IT WAS NOT REPORTED")]]
    for r in p.not_reported:
        rows.append([Paragraph(f"<font name='Plex-SemiBold' color='#5E6E7C'><strike>{_t(r.code)}</strike></font>", st["body"]),
                     Paragraph(_t(r.descriptor or ""), st["small"]), Paragraph(_t(r.reason), st["body"])])
    style = [("LINEBELOW", (0, 0), (-1, 0), 0.9, NAVY), ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
             ("TOPPADDING", (0, 1), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
             ("LEFTPADDING", (0, 0), (-1, -1), 5)]
    t = Table(rows, colWidths=[22 * mm, 58 * mm, width - 80 * mm], repeatRows=1)
    t.setStyle(TableStyle(style))
    return [t]


def _note(req: ReportRequest, colors_of: dict, st: dict, width: float) -> list:
    note = req.note or ""
    marks = sorted(req.highlights, key=lambda h: (h.start, -h.end))
    out, pos = [], 0
    for h in marks:
        if h.end <= pos:
            continue                    # nested in a span already highlighted
        start = max(h.start, pos)
        out.append(_t(note[pos:start]))
        soft = colors_of.get(h.code, CODE_COLORS[0])[1]
        out.append(f"<span backColor='{soft}'>{_t(note[start:h.end])}</span>")
        pos = h.end
    out.append(_t(note[pos:]))
    legend = "   ".join(f"<span backColor='{colors_of[c][1]}'>&nbsp;<font color='{colors_of[c][0]}'><b>{_t(c)}</b></font>"
                        "&nbsp;</span>" for c in colors_of)
    # A bordered paragraph (not a one-cell table) so a long note flows across pages instead of jumping to the next.
    framed = ParagraphStyle("note-framed", parent=st["note"], borderColor=RULE, borderWidth=0.6, borderPadding=9,
                            borderRadius=4, leftIndent=9, rightIndent=9, spaceBefore=9, spaceAfter=9)
    box = Paragraph("".join(out), framed)
    return [Paragraph("Included at export. Highlights mark the evidence for each code:   " + legend, st["small"]),
            Spacer(1, 5), box]


def _about(req: ReportRequest, st: dict, width: float) -> list:
    p, c = req.packet, req.packet.case
    rows = [[Paragraph("PREPARED", st["label"]), Paragraph("MODEL", st["label"]), Paragraph("CASE REFERENCE", st["label"])],
            [Paragraph(_t(_when(p.exported_at)), st["body"]), Paragraph(_t(c.model or "—"), st["body"]),
             Paragraph(_t(c.run_id or "—"), st["body"])]]
    note_line = ("The operative note is included above at the exporter's request."
                 if req.note is not None else "The operative note's text is not part of this report.")
    return [_table(rows, [width / 3] * 3, [("TOPPADDING", (0, 1), (-1, 1), 3)]), Spacer(1, 8),
            Paragraph("Codes are recommendations for review by a certified coder; each follows from documented or "
                      f"answered facts through encoded coding rules. {note_line}", st["small"])]


def build_story(req: ReportRequest, width: float) -> list:
    _fonts()
    st = _styles()
    p = req.packet
    colors_of = {c.code: CODE_COLORS[i % len(CODE_COLORS)] for i, c in enumerate(p.codes)}
    story = _title_block(p, st, width) + _stats(p, st, width)
    n = 0

    def section(title: str, content: list) -> list:
        """A numbered section; its heading never stays behind at the foot of a page."""
        nonlocal n
        n += 1
        head = [Spacer(1, 4), SectionHead(n, title, width), Spacer(1, 2)]
        first = content[:1]
        if first and isinstance(first[0], KeepTogether):        # nested KeepTogether makes reportlab skip a page
            first = list(first[0]._content)
        return [KeepTogether(head + first)] + content[1:]

    story += section("Billing summary", _billing_summary(p, colors_of, st, width))
    if p.codes:
        story += section("Code details", [_code_detail(c, *colors_of[c.code], st, width) for c in p.codes])
    story += section("Answers from the surgeon", _surgeon_answers(p, st, width))
    story += section("Signed addendum", _addendum(p, st, width))
    if p.not_reported:
        story += section("Considered, not reported", _not_reported(p, st, width))
    if req.note is not None:
        story += section("Operative note", _note(req, colors_of, st, width))
    story += section("About this report", _about(req, st, width))
    return story


def _flatten(flowables: list) -> list[str]:
    out: list[str] = []
    for f in flowables:
        if isinstance(f, Paragraph):
            out.append(f.getPlainText())
        elif isinstance(f, SectionHead):
            out.append(f.text)
        elif isinstance(f, Pill):
            out.append(f.text)
        elif isinstance(f, Table):
            for row in f._cellvalues:
                for cell in row:
                    out += _flatten(cell if isinstance(cell, list) else [cell])
        elif isinstance(f, KeepTogether):
            out += _flatten(f._content)
        elif isinstance(f, list):
            out += _flatten(f)
    return out


def story_text(req: ReportRequest) -> str:
    """The report's text in reading order (no layout)."""
    return "\n".join(_flatten(build_story(req, PAGE_W - 2 * MARGIN)))


def render_pdf(req: ReportRequest) -> bytes:
    buf = io.BytesIO()
    title = case_title(req.packet)
    width = PAGE_W - 2 * MARGIN
    bottom = 20 * mm
    first_top = PAGE_H - BAND_H - 10 * mm
    later_top = PAGE_H - 22 * mm
    doc = BaseDocTemplate(buf, pagesize=letter, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=BAND_H + 10 * mm,
                          bottomMargin=bottom, title=f"MedNav coding report: {title}", author="MedNav")
    doc.addPageTemplates([
        PageTemplate(id="first", frames=[Frame(MARGIN, bottom, width, first_top - bottom, id="f1", leftPadding=0,
                                               rightPadding=0, topPadding=0, bottomPadding=0)],
                     onPage=_first_page(title, _when(req.packet.exported_at), req.packet.case.run_id or "—")),
        PageTemplate(id="later", frames=[Frame(MARGIN, bottom, width, later_top - bottom, id="f2", leftPadding=0,
                                               rightPadding=0, topPadding=0, bottomPadding=0)],
                     onPage=_later_pages(title)),
    ])
    doc.build([NextPageTemplate("later")] + build_story(req, width), canvasmaker=_NumberedCanvas)
    return buf.getvalue()
