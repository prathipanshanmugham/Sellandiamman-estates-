// Calculators for talking with buyers, owners, tenants and investors. One on the screen at a time.
import { useMemo, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Fields } from "../../shared/form";
import { inr as money, inrShort, num, options, plural, today } from "../../shared/format";
import { useFilters } from "../../shared/load";
import { PageHeader, Pick } from "../../shared/view";
import { affordability, amortization, AREA_UNITS, capitalGains, CII, commissionCalc, convertArea, fyOf, leaseSchedule, propertyTds, rentalYield, rentVsBuy, shortStayEstimate, tnPurchaseCosts, TN_RATES, xirr } from "./calc";

const inr = (v) => money(Math.round(v));
const less = (v) => `− ${inr(v)}`;
const rupee = (name, label, hint) => ({ name, label, type: "money", min: 0, hint });
const no = (name, label, hint) => ({ name, label, type: "number", min: 0, hint });
const back = (years) => `${Number(today().slice(0, 4)) - years}${today().slice(4)}`;

function Bars({ rows, value, text }) {
  const most = Math.max(1, ...rows.map(value));
  return <ul className="mt-4 space-y-1.5">{rows.map((r) => <li key={r.year} className="flex items-center gap-3 text-xs"><span className="w-12 shrink-0 text-slate-500">Year {r.year}</span><span className="h-3.5 flex-1 rounded-sm bg-slate-100"><span className="block h-full rounded-sm bg-slate-800" style={{ width: `${(value(r) / most) * 100}%` }} /></span><span className="w-24 shrink-0 text-right tabular">{text(r)}</span></li>)}</ul>;
}

// Each one: name, what it is for, the values it starts with, the fields, and what it works out:
// { big: [text, value], lines: [[text, value, note]], note, more }
const CALCULATORS = {
  emi: { name: "Loan EMI", about: "What a home loan costs each month, and how much of it is interest.", start: { amount: 5000000, rate: 8.5, years: 20 },
    fields: [rupee("amount", "Loan"), no("rate", "Interest a year, %"), no("years", "Years")],
    run: (v) => { const a = amortization(v.amount, v.rate, Number(v.years) * 12); return { big: ["Each month", inr(a.emi)], lines: [["Interest in all", inr(a.totalInterest)], ["Paid in all", inr(a.totalPaid)]], more: a.years.length <= 40 && <><p className="lbl mt-4">Still owed at the end of each year</p><Bars rows={a.years} value={(y) => y.balance} text={(y) => inrShort(y.balance)} /></> }; } },
  afford: { name: "What can I afford?", about: "Banks keep all EMIs within about half of the money taken home, lend 75 to 90% of the price, and do not pay for stamp duty.", start: { income: 120000, existingEmi: 0, savings: 1500000, ratePct: 8.5, years: 20, foirPct: 50 },
    fields: [rupee("income", "Money taken home each month"), rupee("existingEmi", "EMIs already running"), rupee("savings", "Savings for this"), no("ratePct", "Interest a year, %"), no("years", "Years"), no("foirPct", "Part of the income for EMIs, %", "Banks use 40 to 60")],
    run: (v) => { const a = affordability(v); return { big: ["A home of up to", inr(a.price)], lines: [["Loan", inr(a.loan), `the bank may lend ${inrShort(a.maxLoan)} on this income`], ["Own money for the price", inr(a.downPayment)], ["Stamp duty and registration, about 9%", inr(a.fees)], ["EMI", inr(a.emi)]], note: a.limitedBy === "savings" ? "The savings set the limit here, not the income." : "The income sets the limit here, not the savings." }; } },
  stamp: { name: "Stamp duty", about: "For a sale deed in Tamil Nadu. It is charged on the price or the guideline value, whichever is higher.", start: { price: 6500000, guideline: 5200000, stampPct: TN_RATES.stampPct, registrationPct: TN_RATES.registrationPct, legal: 25000, brokeragePct: 1, womenOnly: false },
    fields: [rupee("price", "Price agreed"), rupee("guideline", "Guideline value", "From tnreginet.gov.in"), no("stampPct", "Stamp duty, %"), no("registrationPct", "Registration, %"), rupee("legal", "Lawyer and papers"), no("brokeragePct", "Our commission, %"), { name: "womenOnly", label: "Only women are buying", type: "checkbox", hint: "1% registration when the value is up to ₹10 lakh" }],
    run: (v) => { const c = tnPurchaseCosts(v); return { big: ["On top of the price", inr(c.total)], lines: [["Charged on", inr(c.basis), c.basisIsGuideline ? "the guideline value, which is higher" : "the price"], ["Stamp duty", inr(c.stamp)], [`Registration, ${c.regPct}%`, inr(c.registration), c.womenConcession ? "with the women's concession" : v.womenOnly ? "the concession ends at ₹10 lakh" : null], ["Lawyer and papers", inr(c.legal)], ["Commission", inr(c.brokerage)], ["All in all", inr(c.allIn)]], note: "Rates change by government order. The sub-registrar has the last word." }; } },
  commission: { name: "Commission and GST", about: "What to bill for a deal, and what stays with us.", start: { basis: "percent", value: 7000000, pct: 2, months: 1, gstPct: 18, coBrokerPct: 0, payerDeductsTds: false },
    fields: [{ name: "basis", label: "Charged as", type: "select", required: true, options: options([["percent", "Part of the price"], ["months", "Months of rent"], ["fixed", "One amount"]]) }, (v) => rupee("value", { months: "Rent a month", fixed: "Commission" }[v.basis] || "Price"), { ...no("pct", "Commission, %"), when: (v) => v.basis === "percent" }, { ...no("months", "How many months"), when: (v) => v.basis === "months" }, no("gstPct", "GST, %", "18 when we are registered"), no("coBrokerPct", "Co-broker's part, %"), { name: "payerDeductsTds", label: "The customer is a business and takes off 2% TDS", type: "checkbox" }],
    run: (v) => { const c = commissionCalc(v); return { big: ["Commission", inr(c.commission)], lines: [["GST", inr(c.gst)], ["On the invoice", inr(c.invoice)], c.tds > 0 && ["TDS they take off", less(c.tds), "we get it back with our tax return"], ["Into our bank", inr(c.received)], c.coBroker > 0 && ["For the co-broker", less(c.coBroker), "before GST"], ["Stays with us", inr(c.ours)]] }; } },
  tds: { name: "TDS", about: "Tax the payer takes off and pays to the government. Section 393 of the Income-tax Act, 2025.", start: { kind: "sale", amount: 6000000, months: 12 },
    fields: [{ name: "kind", label: "What is paid", type: "select", required: true, options: options([["sale", "The price of a property"], ["rent_individual", "Rent, by a family"], ["rent_business", "Rent, by a business"], ["commission", "Commission, by a business"]]) }, (v) => rupee("amount", { sale: "Price", commission: "Commission in the year" }[v.kind] || "Rent a month"), { ...no("months", "Months"), when: (v) => v.kind === "rent_individual" }],
    run: (v) => { const t = propertyTds(v); return { big: [t.due ? `TDS, ${t.rate}%` : "TDS", inr(t.tds)], lines: [], note: `${t.note}${v.kind === "sale" ? " A seller who lives abroad (NRI) is taxed differently: ask a chartered accountant." : ""}` }; } },
  gains: { name: "Capital gains tax", about: "For people and families who live in India and sell land or a building. With 4% cess, without surcharge.", start: { buyDate: "2015-06-01", sellDate: today(), cost: 2000000, sale: 6000000, expenses: 60000, improvement: 0, improvementDate: "", saleCii: "", slabRatePct: 30 },
    fields: [{ name: "buyDate", label: "Bought on", type: "date", required: true }, { name: "sellDate", label: "Sold on", type: "date", required: true }, (v) => rupee("cost", "Cost, with stamp duty", v.buyDate < "2001-04-01" ? "Bought before April 2001: use the value on 1 April 2001" : ""), rupee("sale", "Sold for", "Or the guideline value if that is higher"), rupee("expenses", "Cost of selling", "Commission, lawyer"), rupee("improvement", "Building work since"), { name: "improvementDate", label: "Building work done on", type: "date", when: (v) => Number(v.improvement) > 0 }, { ...no("saleCii", "Cost Inflation Index of the year sold", "Not in our table yet"), when: (v) => v.sellDate && !CII[fyOf(v.sellDate)] }, { ...no("slabRatePct", "Income tax slab, %"), when: (v) => { const g = capitalGains(v); return g && !g.longTerm; } }],
    run: (v) => { const g = capitalGains(v); if (!g) return { big: ["Tax", "–"], lines: [], note: "The day of sale must come after the day it was bought." };
      return { big: ["Tax", inr(g.tax)], lines: [["Owned for", plural(g.months, "month"), g.longTerm ? "long term" : "short term: taxed with the income"], ["Gain", inr(g.gainPlain)], g.longTerm && ["At 12.5%", inr(g.tax125)], g.tax20 != null && ["At 20%, with inflation taken off", inr(g.tax20), `cost becomes ${inr(g.indexedCost)} (${g.ciiBuy} to ${g.ciiSale})`]], note: g.tax20 != null ? "Bought before 23 July 2024, so the lower of the two applies." : g.longTerm ? "Tax can be saved by buying a house or capital-gains bonds in time. Ask a chartered accountant." : "" }; } },
  invest: { name: "Return on an investment", about: "The yearly return when money goes in and comes back on different days (XIRR).", custom: Returns },
  rentbuy: { name: "Rent or buy?", about: "Owning a home, against renting one and investing the money that is left.", start: { price: 6000000, rent: 15000, downPct: 20, ratePct: 8.5, years: 20, horizon: 10, growthPct: 5, rentGrowthPct: 5, investPct: 7, feesPct: 9 },
    fields: [rupee("price", "Price of the home"), rupee("rent", "Rent for one like it"), no("downPct", "Own money, % of the price"), no("ratePct", "Loan interest a year, %"), no("years", "Loan years"), no("horizon", "Years they will stay"), no("growthPct", "Home prices rise a year, %"), no("rentGrowthPct", "Rents rise a year, %"), no("investPct", "Savings earn a year, %")],
    run: (v) => { const r = rentVsBuy(v); return { big: [r.better === "buy" ? "Buying is ahead by" : "Renting is ahead by", inr(r.gap)], lines: [["The buyer then owns", inr(r.buyer), `a home worth ${inrShort(r.value)}, less ${inrShort(r.balance)} of loan`], ["The renter then has", inr(r.renter)], ["EMI", inr(r.emi), `on a loan of ${inrShort(r.loan)}`]], note: `After ${plural(Number(v.horizon) || 1, "year")}. With 9% for stamp duty and registration and 0.5% a year for upkeep, without tax benefits.` }; } },
  area: { name: "Area", about: "Land is spoken of in cents and acres, plots in grounds and square feet.", start: { value: 10, unit: "cent" },
    fields: [no("value", "Area"), { name: "unit", label: "In", type: "select", required: true, options: options(AREA_UNITS.map(([k, name]) => [k, name])) }],
    run: (v) => { const rows = convertArea(v.value, v.unit); const show = (x) => num(x < 1 ? Number(x.toFixed(4)) : x); const top = rows.find((r) => r.unit === (v.unit === "sqft" ? "cent" : "sqft")); return { big: [top.name, show(top.value)], lines: rows.filter((r) => r !== top && r.unit !== v.unit).map((r) => [r.name, show(r.value)]), note: "1 cent is 435.6 sq.ft, 1 ground 2,400 sq.ft, 1 acre 100 cents." }; } },
  yield: { name: "Rent as income", about: "What a rented home brings its owner each year.", start: { price: 6800000, rent: 18000, vacancyMonths: 1, mgmtPct: 8, maintenance: 12000, tax: 4000 },
    fields: [rupee("price", "Worth of the home"), rupee("rent", "Rent a month"), no("vacancyMonths", "Empty months a year"), no("mgmtPct", "Our fee, % of the rent"), rupee("maintenance", "Repairs a year"), rupee("tax", "Property tax a year")],
    run: (v) => { const y = rentalYield(v); return { big: ["Left for the owner, a year", inr(y.net)], lines: [["That is", `${y.netYield}% of its worth`], ["Before costs", `${y.grossYield}%`], ["Rent received", inr(y.collected)], ["Our fee", less(y.fees)], ["A month", inr(y.netMonthly)]] }; } },
  lease: { name: "Lease with rises", about: "The rent of a shop, godown or factory over the years.", start: { rent: 180000, escalationPct: 5, everyMonths: 12, years: 5, depositMonths: 6 },
    fields: [rupee("rent", "Rent at the start"), no("escalationPct", "It rises by, %"), { name: "everyMonths", label: "Every", type: "select", required: true, options: options([[12, "year"], [24, "2 years"], [36, "3 years"]]) }, no("years", "Years"), no("depositMonths", "Deposit, months of rent")],
    run: (v) => { const s = leaseSchedule(v); return { big: ["Rent in all", inr(s.total)], lines: [["Deposit", inr(s.deposit)], ["Rent in the last year", `${inr(s.lastMonthly)} a month`]], more: s.rows.length <= 40 && <Bars rows={s.rows} value={(r) => r.monthly} text={(r) => inr(r.monthly)} /> }; } },
  stay: { name: "Short stay or tenant?", about: "What a furnished home may bring in a month from guests, against one tenant.", start: { nightly: 3200, occupancyPct: 55, avgStay: 2.5, cleaning: 600, platformPct: 15, mgmtPct: 20, fixedMonthly: 3000, longTermRent: 18000 },
    fields: [rupee("nightly", "Price a night"), no("occupancyPct", "Nights sold, %"), no("avgStay", "Nights a guest stays"), rupee("cleaning", "Cleaning, each stay"), no("platformPct", "The platform takes, %"), no("mgmtPct", "Our fee, %"), rupee("fixedMonthly", "EB, Wi-Fi and so on, a month"), rupee("longTermRent", "Rent from a tenant")],
    run: (v) => { const e = shortStayEstimate(v); return { big: ["For the owner, a month", inr(e.owner)], lines: [[`Guests pay for ${num(e.nights)} nights`, inr(e.room)], ["The platform", less(e.platform)], ["Our fee", less(e.fee)], [`Cleaning, ${num(e.stays)} stays`, less(e.cleaning)], ["Running costs", less(e.fixed)]], note: e.vsLongTerm >= 0 ? `${inr(e.vsLongTerm)} a month more than a tenant. Festivals and weekends fill first; other weeks can stay empty.` : `${inr(-e.vsLongTerm)} a month less than a tenant.` }; } },
};

function Result({ r }) {
  return (
    <div className="panel p-4 sm:p-5" data-testid="calc-result">
      <p className="text-sm text-slate-600">{r.big[0]}</p><p className="font-heading text-3xl font-semibold tabular" data-testid="calc-big">{r.big[1]}</p>
      <dl className="mt-3">{r.lines.filter(Boolean).map(([k, v, note]) => <div key={k} className="flex items-baseline justify-between gap-4 border-t border-slate-100 py-2.5 text-sm"><dt className="text-slate-600">{k}{note && <span className="block text-xs text-slate-500">{note}</span>}</dt><dd className="shrink-0 text-right font-medium tabular">{v}</dd></div>)}</dl>
      {r.note && <p className="mt-2 text-sm text-slate-700">{r.note}</p>}{r.more}
    </div>
  );
}
function Calculator({ c }) {
  const [v, setV] = useState(c.start);
  const r = useMemo(() => c.run(v), [c, v]);
  return <div className="grid items-start gap-4 lg:grid-cols-2"><div className="panel p-4 sm:p-5"><Fields fields={c.fields.map((f) => (typeof f === "function" ? f(v) : f))} values={v} set={(k, x) => setV((s) => ({ ...s, [k]: x }))} /></div><Result r={r} /></div>;
}
function Returns() {
  const [rows, setRows] = useState([{ date: back(3), out: 2500000, in: "" }, { date: back(2), out: "", in: 200000 }, { date: back(1), out: "", in: 210000 }, { date: today(), out: "", in: 3100000 }]);
  const set = (i, change) => setRows(rows.map((x, j) => (j === i ? { ...x, ...change } : x)));
  const sum = (k) => rows.reduce((t, x) => t + (Number(x[k]) || 0), 0);
  const y = xirr(rows.map((x) => ({ date: x.date, amount: (Number(x.in) || 0) - (Number(x.out) || 0) })));
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <div className="panel space-y-3 p-4 sm:p-5">{rows.map((x, i) => (
        <div key={i} className="grid grid-cols-2 gap-2 border-b border-slate-100 pb-3 sm:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)_minmax(0,1fr)_auto] sm:border-0 sm:pb-0"><input type="date" className="inp" value={x.date} onChange={(e) => set(i, { date: e.target.value })} aria-label="Day" /><button type="button" className="justify-self-end p-2 text-slate-500 hover:text-red-700 sm:order-last" onClick={() => setRows(rows.filter((_, j) => j !== i))} aria-label="Remove"><Trash2 size={15} /></button><input type="number" className="inp" min="0" placeholder="Paid out" value={x.out} onChange={(e) => set(i, { out: e.target.value, in: "" })} aria-label="Money paid out" /><input type="number" className="inp" min="0" placeholder="Received" value={x.in} onChange={(e) => set(i, { in: e.target.value, out: "" })} aria-label="Money received" /></div>))}
        <button type="button" className="btn-line btn-sm" onClick={() => setRows([...rows, { date: today(), out: "", in: "" }])}><Plus size={14} />Another day</button></div>
      <Result r={{ big: ["Return a year", y == null ? "–" : `${num(y)}%`], lines: [["Paid out", inr(sum("out"))], ["Received", inr(sum("in"))], ["Gain", inr(sum("in") - sum("out"))]], note: y == null ? "Enter money paid out and money received." : "" }} />
    </div>
  );
}

export default function Calculators() {
  const [f, set] = useFilters({ c: "emi" });
  const key = CALCULATORS[f.c] ? f.c : "emi";
  const c = CALCULATORS[key];
  const list = Object.entries(CALCULATORS);
  return (
    <div data-testid="tools-page">
      <PageHeader title="Calculators" sub="Good enough to talk about. The bank, the lawyer or the accountant has the exact figure." />
      <div className="mb-4 sm:hidden"><Pick value={key} onChange={(x) => set({ c: x })} name="Calculator" className="!w-full" options={list.map(([value, x]) => ({ value, label: x.name }))} /></div>
      <div className="mb-5 hidden flex-wrap gap-2 sm:flex">{list.map(([k, x]) => <button key={k} type="button" className={`chip ${k === key ? "chip-on" : ""}`} aria-pressed={k === key} onClick={() => set({ c: k })} data-testid={`tools-nav-${k}`}>{x.name}</button>)}</div>
      <h2 className="font-heading text-xl font-semibold">{c.name}</h2><p className="mb-4 mt-1 max-w-2xl text-sm text-slate-600">{c.about}</p>
      {c.custom ? <c.custom key={key} /> : <Calculator key={key} c={c} />}
    </div>
  );
}
