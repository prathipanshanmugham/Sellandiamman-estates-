"""Agreements as Word and PDF files laid out for stamp paper."""
import re
from io import BytesIO

from app.domain.agreements import initials_line

PAPER = {"legal": (215.9, 355.6), "a4": (210.0, 297.0)}  # mm


def to_docx(blocks, tpl_key, paper="legal", stamp_top_mm=100, stamp_line=None):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt
    doc = Document()
    w, h = PAPER.get(paper, PAPER["legal"])
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(w), Mm(h)
    sec.left_margin, sec.right_margin, sec.top_margin, sec.bottom_margin = Mm(32), Mm(22), Mm(22), Mm(28)
    st = doc.styles["Normal"]
    st.font.name = "Times New Roman"
    st.font.size = Pt(12)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    st.paragraph_format.space_after = Pt(6)
    st.paragraph_format.line_spacing = 1.3

    def field(run, code):
        for tag, text in (("begin", None), (None, code), ("end", None)):
            if tag:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), tag)
            else:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = text
            run._r.append(el)
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r = fp.add_run(initials_line(tpl_key) + "        Page ")
    r.font.size = Pt(9)
    r2 = fp.add_run()
    r2.font.size = Pt(9)
    field(r2, "PAGE")
    r3 = fp.add_run(" of ")
    r3.font.size = Pt(9)
    r4 = fp.add_run()
    r4.font.size = Pt(9)
    field(r4, "NUMPAGES")
    # blank top of the first page, for the stamp paper's printed stamp / e-stamp
    first = doc.paragraphs[0] if doc.paragraphs else doc.add_paragraph()
    first.paragraph_format.space_before = Mm(max(0, float(stamp_top_mm or 0)))
    if stamp_line:
        first.add_run(stamp_line).font.size = Pt(9)
    else:
        first.paragraph_format.space_after = Pt(0)
    for b in blocks:
        if b["t"] in ("title", "subtitle", "heading", "center"):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(b["text"])
            run.bold = b["t"] != "subtitle"
            run.underline = b["t"] in ("title", "heading")
            run.font.size = Pt(15 if b["t"] == "title" else 12)
            if b["t"] == "heading":
                p.paragraph_format.space_before = Pt(12)
        elif b["t"] == "para":
            p = doc.add_paragraph(b["text"])
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        elif b["t"] == "clause":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Mm(9)
            p.paragraph_format.first_line_indent = Mm(-9)
            m = re.match(r"^([A-Z][A-Z ,'&/-]{2,40}):\s*(.*)$", b["text"], re.S)
            p.add_run(f"{b['n']}.\t")
            if m:
                p.add_run(m.group(1) + ": ").bold = True
                p.add_run(m.group(2))
            else:
                p.add_run(b["text"])
        elif b["t"] == "signatures":
            doc.add_paragraph()
            tbl = doc.add_table(rows=4, cols=len(b["parties"]))
            for i, s in enumerate(b["parties"]):
                tbl.cell(0, i).text = ""
                tbl.cell(1, i).text = "\n\n______________________________"
                tbl.cell(2, i).text = s["label"]
                tbl.cell(3, i).text = f"{s['name']}\n{s['sub']}".strip()
                tbl.cell(2, i).paragraphs[0].runs[0].bold = True
        elif b["t"] == "witnesses":
            doc.add_paragraph()
            p = doc.add_paragraph()
            p.add_run("WITNESSES:").bold = True
            for n in (1, 2):
                doc.add_paragraph(f"{n}. Signature: ______________________   Name: ______________________\n"
                                  f"    Address: ________________________________________________")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def to_pdf(blocks, tpl_key, title, paper="legal", stamp_top_mm=100, stamp_line=None):
    from xml.sax.saxutils import escape

    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    w, h = PAPER.get(paper, PAPER["legal"])
    W, H = w * mm, h * mm
    initials = initials_line(tpl_key)

    class Numbered(rl_canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for st in self._pages:
                self.__dict__.update(st)
                self.setFont("Times-Roman", 8.5)
                self.setFillGray(0.3)
                self.drawString(32 * mm, 12 * mm, initials)
                self.drawRightString(W - 22 * mm, 12 * mm, f"Page {self._pageNumber} of {total}")
                super().showPage()
            super().save()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=(W, H), leftMargin=32 * mm, rightMargin=22 * mm, topMargin=22 * mm,
                            bottomMargin=24 * mm, title=title, author="Sellandiamman Estates")
    base = ParagraphStyle("b", fontName="Times-Roman", fontSize=11.5, leading=16, alignment=TA_JUSTIFY, spaceAfter=6)
    center = ParagraphStyle("c", parent=base, alignment=TA_CENTER)
    ttl = ParagraphStyle("t", parent=center, fontName="Times-Bold", fontSize=15, leading=20, spaceAfter=4)
    clause = ParagraphStyle("cl", parent=base, leftIndent=9 * mm, firstLineIndent=-9 * mm)
    small = ParagraphStyle("s", parent=base, fontSize=9, leading=12)
    els = [Spacer(1, max(0, float(stamp_top_mm or 0)) * mm)]
    if stamp_line:
        els.append(Paragraph(escape(stamp_line), small))
    for b in blocks:
        tx = escape(b.get("text") or "")
        if b["t"] == "title":
            els.append(Paragraph(f"<u>{tx}</u>", ttl))
        elif b["t"] == "subtitle":
            els.append(Paragraph(f"({tx})", center))
        elif b["t"] == "heading":
            els += [Spacer(1, 6), Paragraph(f"<b><u>{tx}</u></b>", center)]
        elif b["t"] == "center":
            els.append(Paragraph(f"<b>{tx}</b>", center))
        elif b["t"] == "para":
            els.append(Paragraph(tx, base))
        elif b["t"] == "clause":
            m = re.match(r"^([A-Z][A-Z ,'&/-]{2,40}):\s*(.*)$", b["text"], re.S)
            body = f"<b>{escape(m.group(1))}:</b> {escape(m.group(2))}" if m else tx
            els.append(Paragraph(f"{b['n']}.&nbsp;&nbsp;&nbsp;{body}", clause))
        elif b["t"] == "signatures":
            cells = [[Paragraph("<br/><br/>______________________________", base) for _ in b["parties"]],
                     [Paragraph(f"<b>{escape(s['label'])}</b><br/>{escape(s['name'] or '')}<br/>{escape(s['sub'] or '')}", base) for s in b["parties"]]]
            t = Table(cells, colWidths=[(W - 54 * mm) / len(b["parties"])] * len(b["parties"]))
            t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
            els += [Spacer(1, 12), KeepTogether(t)]
        elif b["t"] == "witnesses":
            els += [Spacer(1, 14), KeepTogether([Paragraph("<b>WITNESSES:</b>", base)] + [
                Paragraph(f"{n}. Signature: ______________________ &nbsp; Name: ______________________<br/>"
                          f"&nbsp;&nbsp;&nbsp;&nbsp;Address: _______________________________________________", base) for n in (1, 2)])]
    doc.build(els, canvasmaker=Numbered)
    return buf.getvalue()
