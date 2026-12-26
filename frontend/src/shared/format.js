// How numbers, money, dates and names are written, everywhere. Dates are India time.
const money2 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money0 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const number = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const cut = (n) => String(Math.round(n * 100) / 100);

/** ₹1,25,500 or ₹18.50: the exact amount, paise only when there are any. */
export const inr = (v) => { const n = Math.round(Number(v || 0) * 100) / 100; return (Number.isInteger(n) ? money0 : money2).format(n); };
/** ₹1.26 L, ₹85 L, ₹1.2 Cr: for headline figures, never for an amount to pay. */
export function inrShort(v) {
  const n = Number(v || 0);
  const a = Math.abs(n);
  if (a >= 99.995e5) return `${n < 0 ? "-" : ""}₹${cut(a / 1e7)} Cr`;
  if (a >= 1e5) return `${n < 0 ? "-" : ""}₹${cut(a / 1e5)} L`;
  return a < 100 ? inr(n) : money0.format(Math.round(n));
}
export const num = (v) => number.format(Number(v || 0));

const day = { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric" };
const minute = { hour: "2-digit", minute: "2-digit" };
function moment(s) {
  if (!s) return null;
  const d = new Date(s.length === 10 ? `${s}T00:00:00+05:30` : s.length === 16 ? `${s}:00+05:30` : s);
  return Number.isNaN(d.getTime()) ? null : d;
}
export const fmtDate = (s) => { const d = moment(s); return d ? d.toLocaleDateString("en-IN", day) : s || "-"; };
export const fmtDateTime = (s) => { const d = moment(s); return d ? d.toLocaleString("en-IN", { ...day, ...minute }) : s || "-"; };
export const fmtTime = (s) => { const d = moment(s); return d ? d.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", ...minute }) : s || "-"; };
export const fmtDay = (s) => { const d = moment(s); return d ? d.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short" }) : "-"; };
/** "2026-11" -> "Nov 2026" */
export const fmtMonth = (m) => { const d = moment(m ? `${m.slice(0, 7)}-01` : ""); return d ? d.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", month: "short", year: "numeric" }) : "-"; };
/** When something happened: "10:42 am" today, "Yesterday", else the date. */
export function fmtWhen(s) {
  const d = moment(s);
  if (!d) return "-";
  const on = isoOf(d);
  return on === today() ? fmtTime(s) : on === addDays(today(), -1) ? "Yesterday" : fmtDate(s);
}

// ---------- Days and months as text ("2026-11-05", "2026-11"), so the phone's own time zone never matters ----------
const IST = 5.5 * 3600e3;
const isoOf = (d) => new Date(d.getTime() + IST).toISOString().slice(0, 10);
export const today = () => isoOf(new Date());
export const nowLocal = () => new Date(Date.now() + IST).toISOString().slice(0, 16);
const utc = (iso) => new Date(`${iso}T00:00:00Z`);
export const addDays = (iso, n) => { const d = utc(iso); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
export const daysBetween = (a, b) => Math.round((utc(b) - utc(a)) / 864e5);
export const addMonths = (month, n) => { const [y, m] = month.split("-").map(Number); const x = y * 12 + m - 1 + n; return `${Math.floor(x / 12)}-${String((x % 12) + 1).padStart(2, "0")}`; };
export const thisMonth = () => today().slice(0, 7);
export const monthEnd = (month) => addDays(`${addMonths(month, 1)}-01`, -1);
/** The same day n months later (31 Jan + 1 month = 28 Feb). */
export const shiftMonths = (iso, n) => { const m = addMonths(iso.slice(0, 7), n); return `${m}-${String(Math.min(Number(iso.slice(8)), Number(monthEnd(m).slice(8)))).padStart(2, "0")}`; };
export const isDay = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s || "") && s > "1900" && utc(s).toISOString().slice(0, 10) === s;

// ---------- Words ----------
const NAMES = { nri: "NRI", huf: "HUF", upi: "UPI", kyc: "KYC", gst: "GST", eb: "EB", id: "ID", ai: "AI", pan: "PAN", mfa: "2-step sign-in", cms: "Website", ceo: "CEO", shortstay: "Short stays",
  pending_manual_transfer: "To be paid", in_next_statement: "In the next statement", in_statement: "In a statement", carried_forward: "Carried forward", nothing_due: "Nothing due",
  partly_paid: "Partly paid", partially_paid: "Partly paid", no_show: "No-show", owner_funds: "Owners' money", commission_payable: "Shares to pay", shortstay_owner: "Owners' stay money",
  under_offer: "Under offer", ready_to_market: "Ready to publish", verification_pending: "To be verified", per_sqft: "per sq.ft", booking_com: "Booking.com", makemytrip: "MakeMyTrip", airbnb: "Airbnb", whatsapp: "WhatsApp", google_ads: "Google Ads" };
/** "partly_paid" -> "Partly paid" */
export const label = (s) => { if (s == null || s === "") return "-"; const t = String(s); if (NAMES[t]) return NAMES[t]; const w = t.replace(/_/g, " ").trim(); return w.charAt(0).toUpperCase() + w.slice(1); };
export const options = (list) => list.map((v) => (typeof v === "string" ? { value: v, label: label(v) } : Array.isArray(v) ? { value: v[0], label: v[1] } : v));
export const plural = (n, one, many = `${one}s`) => `${num(n)} ${Number(n) === 1 ? one : many}`;
/** 1st, 2nd, 5th, 21st */
export const nth = (n) => `${n}${["th", "st", "nd", "rd"][(n % 100 - 20) % 10] || ["th", "st", "nd", "rd"][n % 100] || "th"}`;
export const initials = (name) => (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
export const phoneText = (p) => { const m = /^\+91(\d{5})(\d{5})$/.exec(p || ""); return m ? `+91\u00a0${m[1]} ${m[2]}` : p || "-"; };

export const PAY_METHODS = { upi: "UPI", bank_transfer: "Bank transfer", cheque: "Cheque", cash: "Cash", card: "Card", deposit: "From the deposit", moved: "No money moved" };
export const payMethod = (m) => PAY_METHODS[m] || label(m);
/** What a rent receipt is for. Below zero it is money that went back, or was used for another month. */
export const rentFor = (p) => `${fmtMonth(p.period)}${p.method === "moved" ? (p.amount < 0 ? ", used for another month" : ", from another month") : p.amount < 0 ? ", given back" : ""}`;
export const payOptions = (...more) => options(["upi", "bank_transfer", "cheque", "cash", ...more].map((k) => [k, PAY_METHODS[k]]));

// ---------- Prices of listings ----------
const UNITS = { per_month: " a month", per_night: " a night", per_sqft: " per sq.ft", per_acre: " per acre", per_cent: " per cent" };
export function priceLabel(p) {
  if (p.price_on_request || !p.price) return "Price on request";
  const big = !p.price_unit || p.price_unit === "total" || p.price >= 1e7;
  return `${big ? inrShort(p.price) : inr(p.price)}${UNITS[p.price_unit] || ""}`;
}
export const CATEGORIES = { residential: "House", apartment: "Apartment / flat", villa: "Villa", land: "Plot / land", agricultural: "Farm land", commercial: "Commercial building", shop: "Shop / showroom",
  office: "Office", industrial: "Industrial building", warehouse: "Warehouse / godown", factory_shed: "Factory shed", other: "Other" };
export const FOR = { sale: "For sale", rent: "For rent", lease: "For lease", short_stay: "Short stay" };
/** "Thindal, Erode"; a town with a locality of the same name is said once. */
export const placeOf = (p) => [...new Set([p.locality, p.city].filter(Boolean))].join(", ");
export const areaLabel = (v, unit) => (v ? `${num(v)} ${unit || "sq.ft"}` : null);
