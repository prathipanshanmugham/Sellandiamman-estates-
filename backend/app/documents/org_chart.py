"""Organisation chart and team directory as a PDF."""

from app.documents.pdf import INK, MUTED, RULE, draw_mark


def layout(people):
    """Positions for a top-down tree: returns {id: (x_center, level)} in 'slot' units and the total width."""
    kids = {}
    for p in people:
        kids.setdefault(p.get("reports_to"), []).append(p)
    for v in kids.values():
        v.sort(key=lambda p: (p.get("designation") or "", p["name"]))
    pos, cursor = {}, [0.0]

    def place(p, level):
        ch = kids.get(p["id"], [])
        if not ch:
            pos[p["id"]] = (cursor[0] + 0.5, level)
            cursor[0] += 1
            return pos[p["id"]][0]
        xs = [place(c, level + 1) for c in ch]
        pos[p["id"]] = ((xs[0] + xs[-1]) / 2, level)
        return pos[p["id"]][0]
    for root in kids.get(None, []):
        place(root, 0)
    return pos, cursor[0], kids


def org_pdf_bytes(company, people, branches):
    from io import BytesIO

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas
    bname = {b["id"]: b["name"] for b in branches}
    W, H = landscape(A3)
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle(f"Organisation chart · {company.get('name') or 'Sellandiamman Estates'}")

    def header(title):
        draw_mark(c, 15 * mm, H - 22 * mm, 9 * mm)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 15)
        c.drawString(40 * mm, H - 17 * mm, title)
        c.setFont("Helvetica", 8.5)
        c.setFillColor(MUTED)
        c.drawString(40 * mm, H - 22 * mm, f"{company.get('name') or ''} · {company.get('phone') or ''} · {company.get('email') or ''}")
        c.drawRightString(W - 15 * mm, H - 17 * mm, f"{len(people)} people · {len(branches)} branches")
    header("Organisation chart")
    pos, width, kids = layout(people)
    levels = max([lv for _, lv in pos.values()] or [0]) + 1
    # narrow cards so a wide team still prints at a readable size on A3
    box_w, box_h, gap_x, gap_y = 49 * mm, 24 * mm, 3.5 * mm, 12 * mm
    slot = box_w + gap_x
    scale = min(1.0, (W - 30 * mm) / max(1, width * slot), (H - 45 * mm) / max(1, levels * (box_h + gap_y)))
    ox = (W - width * slot * scale) / 2
    oy = H - 32 * mm

    def xy(pid):
        x, lv = pos[pid]
        return ox + x * slot * scale, oy - lv * (box_h + gap_y) * scale
    c.setStrokeColor(RULE)
    c.setLineWidth(0.8)
    for p in people:
        if p.get("reports_to") and p["id"] in pos and p["reports_to"] in pos:
            x1, y1 = xy(p["reports_to"])
            x2, y2 = xy(p["id"])
            mid = y1 - box_h * scale - (gap_y * scale) / 2
            c.line(x1, y1 - box_h * scale, x1, mid)
            c.line(x1, mid, x2, mid)
            c.line(x2, mid, x2, y2)
    for p in people:
        if p["id"] not in pos:
            continue
        cx, top = xy(p["id"])
        w, h = box_w * scale, box_h * scale
        c.setFillColor(colors.white)
        c.setStrokeColor(colors.HexColor("#94A3B8"))
        c.rect(cx - w / 2, top - h, w, h, fill=1, stroke=1)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.rect(cx - w / 2, top - 1.4 * mm * scale, w, 1.4 * mm * scale, fill=1, stroke=0)
        fs = 8.6 * scale

        def fit(text, y, font, size, color):
            """Centred text, made smaller when it would run past the card's edges."""
            text = str(text or "")[:60]
            room = w - 2.4 * mm * scale
            width = stringWidth(text, font, size)
            c.setFont(font, size * min(1.0, room / width) if width else size)
            c.setFillColor(color)
            c.drawCentredString(cx, top - y * mm * scale, text)
        fit(p["name"], 6, "Helvetica-Bold", fs, colors.HexColor("#0F172A"))
        fit(p.get("designation") or p.get("role_label"), 10, "Helvetica", fs * 0.86, MUTED)
        fit(", ".join(bname.get(b, "") for b in (p.get("branch_ids") or [])) or "All branches", 13.6, "Helvetica", fs * 0.86, MUTED)
        fit(p.get("phone"), 17.4, "Helvetica", fs * 0.86, INK)
        fit(p.get("email"), 21, "Helvetica", fs * 0.86, INK)
    c.setFont("Helvetica", 7)
    c.setFillColor(MUTED)
    c.drawString(15 * mm, 9 * mm, "Organisation chart · internal contact list, do not share outside the company")
    c.showPage()
    # Page 2: directory by branch
    header("Team directory")
    y = H - 34 * mm
    cols = [15 * mm, 75 * mm, 140 * mm, 200 * mm, 250 * mm, 300 * mm]
    groups = [(b["id"], b["name"]) for b in branches] + [(None, "All branches / head office")]
    for bid, title in groups:
        members = [p for p in people if (bid in (p.get("branch_ids") or [])) or (bid is None and not p.get("branch_ids"))]
        if not members:
            continue
        if y < 30 * mm:
            c.showPage()
            header("Team directory")
            y = H - 34 * mm
        c.setFont("Helvetica-Bold", 10.5)
        c.setFillColor(INK)
        c.drawString(cols[0], y, title)
        y -= 6 * mm
        c.setFont("Helvetica-Bold", 7.5)
        c.setFillColor(MUTED)
        for x, t in zip(cols, ["Name", "Designation", "Department", "Phone", "WhatsApp", "Email"], strict=True):
            c.drawString(x, y, t.upper())
        y -= 5 * mm
        c.setFont("Helvetica", 8.6)
        c.setFillColor(INK)
        for p in sorted(members, key=lambda p: p["name"]):
            vals = [p["name"], p.get("designation") or p.get("role_label") or "", p.get("department") or "",
                    p.get("phone") or "", p.get("whatsapp") or "", p.get("email") or ""]
            for x, v in zip(cols, vals, strict=True):
                c.drawString(x, y, str(v)[:40])
            y -= 5.2 * mm
            if y < 20 * mm:
                c.showPage()
                header("Team directory")
                y = H - 34 * mm
                c.setFont("Helvetica", 8.6)
        y -= 4 * mm
    c.save()
    return buf.getvalue()
