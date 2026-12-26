"""Rounding, GST invoices and amounts in words."""


def r2(x):
    return round(float(x or 0) + 0.0, 2)


def rupees(v):
    """₹1,23,456 or ₹1,23,456.50, for messages and lists. PDFs use pdf.inr, because their font has no ₹."""
    v = r2(v)
    whole, frac = f"{abs(v):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{'-' if v < 0 else ''}₹{f'{head},{tail}' if head else tail}{'' if frac == '00' else f'.{frac}'}"


def calc_invoice(lines, gst_rate=0, gst_enabled=False):
    out, sub = [], 0.0
    for ln in lines or []:
        qty = float(ln.get("qty") or 1)
        rate = float(ln.get("rate") or 0)
        if qty <= 0 or rate < 0:
            raise ValueError("Each line needs a quantity above zero, and a rate that is not below zero")
        amt = r2(qty * rate)
        sub += amt
        out.append({"description": str(ln.get("description", ""))[:300], "qty": qty, "rate": rate, "amount": amt})
    if not out:
        raise ValueError("Add at least one line to the invoice")
    sub = r2(sub)
    rate = float(gst_rate or 0) if gst_enabled else 0.0
    tax = r2(sub * rate / 100)
    return {"lines": out, "subtotal": sub, "tax_rate": rate, "tax": tax, "total": r2(sub + tax)}


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen",
         "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n):
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else ""))


def _three(n):
    h, rest = divmod(n, 100)
    return " ".join(x for x in [f"{_ONES[h]} Hundred" if h else "", _two(rest) if rest else ""] if x)


def amount_in_words(v):
    """12,34,567.50 -> 'Rupees Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven and Fifty Paise only'."""
    v = round(float(v or 0), 2)
    rupees, paise = int(v), int(round((v - int(v)) * 100))
    if rupees == 0 and paise == 0:
        return "Rupees Zero only"
    parts = []
    crore, rest = divmod(rupees, 10_000_000)
    lakh, rest = divmod(rest, 100_000)
    thousand, rest = divmod(rest, 1000)
    if crore:
        parts.append(f"{_three(crore) if crore < 1000 else amount_in_words(crore).replace('Rupees ', '').replace(' only', '')} Crore")
    if lakh:
        parts.append(f"{_two(lakh)} Lakh")
    if thousand:
        parts.append(f"{_two(thousand)} Thousand")
    if rest:
        parts.append(_three(rest))
    words = "Rupees " + " ".join(parts) if parts else "Rupees Zero"
    if paise:
        words += f" and {_two(paise)} Paise"
    return words + " only"


INV_TYPES = ["brokerage", "management", "shortstay", "marketing", "other"]


def fy(d):
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{(y + 1) % 100:02d}"
