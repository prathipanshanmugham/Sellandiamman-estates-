"""The CEO report as a PDF."""

from app.documents.pdf import HEAD, INK, MUTED, RULE, _doc, _page, _styles, inr


def show_value(m):
    if m["value"] is None:
        return "No data"
    return f"{m['value']:g}{'%' if m['unit'] == '%' else ' ' + m['unit']}"


def report_pdf_bytes(d, company, scope_label):
    from io import BytesIO
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle
    buf = BytesIO()
    title = f"CEO report {d['period']['from']} to {d['period']['to']}"
    doc = _doc(buf, title)
    ss = _styles()
    tone = {"healthy": colors.HexColor("#047857"), "attention": colors.HexColor("#B45309"), "critical": colors.HexColor("#B91C1C"),
            "no_data": MUTED}

    def table(head, rows, widths, align_right_from=1):
        t = Table([head] + rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), HEAD), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.4),
                               ("GRID", (0, 0), (-1, -1), 0.25, RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("ALIGN", (align_right_from, 1), (-1, -1), "RIGHT")]))
        return t
    k = d["kpis"]
    els = [Paragraph(escape(title), ss["DocTitle"]), Paragraph(escape(scope_label), ss["Small"]), Spacer(1, 8)]
    sc = d["score"]
    from reportlab.lib.styles import ParagraphStyle
    big = ParagraphStyle("Score", parent=ss["Body"], fontName="Helvetica-Bold", fontSize=26, leading=30)
    head = Table([[Paragraph(f"{sc if sc is not None else '-'}", big),
                   Paragraph(f"<b>Company health score</b> (out of 100) · grade <b>{d['grade']}</b><br/>"
                             f"Previous period: {d['prev_score'] if d['prev_score'] is not None else '-'} · status: {d['status'].replace('_', ' ')}", ss["Body"])]],
                 colWidths=[30 * mm, 144 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOX", (0, 0), (-1, -1), 0.6, INK), ("TOPPADDING", (0, 0), (-1, -1), 8),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    els += [head, Spacer(1, 10), Paragraph("Key figures", ss["H3"])]
    figs = [["Revenue earned", inr(k["revenue"]), inr(k["prev"]["revenue"])], ["Expenses", inr(k["expenses"]), inr(k["prev"]["expenses"])],
            ["Net", inr(k["net"]), inr(k["prev"]["net"])], ["Brokerage commission", inr(k["by_service"]["brokerage"]), ""],
            ["Management fees", inr(k["by_service"]["management"]), ""], ["Short-stay fees", inr(k["by_service"]["shortstay"]), ""],
            ["Cash collected (company)", inr(k["collected"]) if k["collected"] is not None else "n/a for a town filter", ""],
            ["Money owed to us / overdue", f"{inr(k['receivables'])} / {inr(k['overdue'])}", ""],
            ["Rent collected for owners", inr(k["rent_collected"]), ""], ["Rent arrears today", inr(k["arrears"]), ""],
            ["New leads / deals won", f"{k['new_leads']} / {k['deals_won']}", f"{k['prev']['new_leads']} / {k['prev']['deals_won']}"],
            ["Short-stay bookings / nights / ADR", f"{k['ss_bookings']} / {k['ss_nights']} / {inr(k['ss_adr'])}", ""],
            ["Active leases / managed occupied", f"{k['active_leases']} / {k['occupied']} of {k['managed']}", ""]]
    if d.get("investors"):
        figs.append(["Investor capital / payouts in period", f"{inr(d['investors']['capital'])} / {inr(d['investors']['payouts'])}", ""])
    els.append(table(["Figure", "This period", "Previous period"], figs, [70 * mm, 60 * mm, 44 * mm]))
    els += [Spacer(1, 10), Paragraph("Health by pillar", ss["H3"])]
    rows = []
    for p in d["pillars"]:
        rows.append([Paragraph(f"<b>{escape(p['label'])}</b> (weight {p['weight']})", ss["Body"]), "", f"{p['score'] if p['score'] is not None else '-'}",
                     Paragraph(f"<font color='#{tone[p['status']].hexval()[2:]}'>{p['status'].replace('_', ' ')}</font>", ss["Body"])])
        for m in p["metrics"]:
            raw = escape(m.get("raw") or "").replace("₹", "Rs. ")  # the PDF font has no rupee sign
            rows.append([Paragraph(escape(m["label"]) + (f"<br/><font size=7 color='#64748B'>{raw}</font>" if raw else ""), ss["Body"]),
                         show_value(m), f"{m['score'] if m['score'] is not None else '-'}", Paragraph(escape(m["target"]), ss["Small"])])
    els.append(table(["Measure", "Value", "Score", "Target / status"], rows, [86 * mm, 30 * mm, 18 * mm, 40 * mm]))
    if d.get("fix_first"):
        els += [Spacer(1, 10), Paragraph("What to fix first", ss["H3"])]
        els += [Paragraph(f"<b>{escape(m['label'])}</b> ({show_value(m)}, score {m['score']}): {escape(m['fix'])}", ss["Body"]) for m in d["fix_first"]]
    if d.get("league"):
        els += [Spacer(1, 10), KeepTogether([Paragraph("Branches", ss["H3"]), table(
            ["Branch", "Score", "Revenue", "Net", "Leads", "Deals", "Won %", "Occupied %", "Arrears"],
            [[r["branch"], f"{r['score'] if r['score'] is not None else '-'} ({r['grade']})", inr(r["revenue"]), inr(r["net"]), r["new_leads"], r["deals_won"],
              f"{r['conversion']:g}" if r["conversion"] is not None else "-", f"{r['occupancy']:g}" if r["occupancy"] is not None else "-", inr(r["arrears"])]
             for r in d["league"]], [28 * mm, 18 * mm, 24 * mm, 24 * mm, 12 * mm, 12 * mm, 14 * mm, 18 * mm, 24 * mm])])]
    if d.get("trend"):
        els += [Spacer(1, 10), KeepTogether([Paragraph("Last 6 months", ss["H3"]), table(
            ["Month", "Revenue", "Expenses", "Net", "Leads", "Deals", "Rent collected", "Short-stay gross"],
            [[r["month"], inr(r["revenue"]), inr(r["expenses"]), inr(r["net"]), r["new_leads"], r["deals_won"], inr(r["rent_collected"]), inr(r["ss_gross"])]
             for r in d["trend"]], [16 * mm, 24 * mm, 22 * mm, 22 * mm, 12 * mm, 12 * mm, 30 * mm, 30 * mm])])]
    els += [Spacer(1, 12), Paragraph("Revenue is what the company earned: brokerage on deals closed, management fees on rent collected, "
                                     "short-stay fees on completed stays and other invoices paid. Rent, deposits, booking proceeds and investor money "
                                     "held for others are not revenue. Scores run from 0 to 100; measures without data are left out.", ss["Small"])]
    doc.build(els, onFirstPage=_page(company, "CEO report"), onLaterPages=_page(company, "CEO report"))
    return buf.getvalue()
