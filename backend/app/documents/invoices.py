"""Tax invoices and the receipts for them."""
from app.core.settings import get_settings
from app.documents.pdf import inr, make_pdf
from app.domain.money import r2

TAMIL_NADU = "33"  # GST state code


async def invoice_pdf_bytes(inv):
    s = await get_settings()
    rows = [[ln["description"], f"{ln['qty']:g}", inr(ln["rate"]), inr(ln["amount"])] for ln in inv["lines"]]
    sums = [("Subtotal", inr(inv["subtotal"]))]
    if inv["tax"]:
        gstin, rate = inv.get("customer_gstin") or "", inv["tax_rate"]
        if gstin and gstin[:2].isdigit() and gstin[:2] != TAMIL_NADU:  # a customer registered in another state
            sums.append((f"IGST @ {rate:g}%", inr(inv["tax"])))
        else:
            half = r2(inv["tax"] / 2)
            sums += [(f"CGST @ {rate / 2:g}%", inr(half)), (f"SGST @ {rate / 2:g}%", inr(r2(inv["tax"] - half)))]
    sums.append(("Total", inr(inv["total"])))
    if inv.get("credited"):
        sums.append(("Credited", inr(-inv["credited"])))
    sums += [("Paid", inr(inv["paid"])), ("Balance due", inr(inv["total"] - inv["paid"] - inv.get("credited", 0)))]
    meta = [("Billed to", inv["customer_name"]), ("Issue date", inv["issue_date"]), ("Due date", inv["due_date"]),
            ("Status", inv["status"].replace("_", " "))]
    if inv.get("customer_gstin"):
        meta.insert(1, ("Customer GSTIN", inv["customer_gstin"]))
    if inv["tax"] and s.get("gstin"):
        meta.insert(1, ("Our GSTIN", s["gstin"]))
    return make_pdf(f"{'Tax Invoice' if inv['tax'] else 'Invoice'} {inv['number']}", s, meta, ["Description", "Qty", "Rate", "Amount"], rows, sums,
                    inv.get("notes") or "")


async def receipt_pdf_bytes(p, inv):
    meta = [("Received from", inv["customer_name"]), ("Invoice", p["invoice_number"]), ("Date", p["date"]),
            ("Method", p["method"].replace("_", " ").title()), ("Reference", p.get("reference") or "-")]
    if p.get("reversed"):
        meta.append(("Status", f"TAKEN BACK on {p['reversed_on']}: {p.get('reversed_reason') or ''}"))
    return make_pdf(f"Receipt {p['receipt_no']}", await get_settings(), meta, [], [],
                    [("Amount received", inr(p["amount"])), ("Balance on the invoice", inr(max(0, inv["total"] - inv["paid"] - inv.get("credited", 0))))])
