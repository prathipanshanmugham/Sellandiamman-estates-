import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDownRight, ArrowUpRight, ChevronDown } from "lucide-react";
import { Bar, CartesianGrid, ComposedChart, Legend, Line as Curve, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { openFile } from "../../shared/api";
import { fmtDate, fmtMonth, inr, inrShort, num, plural } from "../../shared/format";
import { useFilters, useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, DataTable, Do, Filters, Kpi, Kpis, Load, PageHeader, Pick, Section } from "../../shared/view";
import { serviceName, Shares } from "./Business";
import { Period, startOf } from "./period";

const LOOK = { healthy: ["#047857", "green", "Good"], attention: ["#b45309", "amber", "Keep an eye on it"], critical: ["#b91c1c", "red", "Act now"], no_data: ["#94a3b8", "grey", "No figures"] };
const look = (s) => LOOK[s] || LOOK.no_data;
const points = (s) => (s == null ? "–" : Math.round(s));
const amount = (m) => (m.value == null ? "–" : m.unit === "%" ? `${num(m.value)}%` : m.unit === "hours" ? (m.value < 1 ? "under 1 hour" : plural(Math.round(m.value), "hour")) : `${num(m.value)} ${m.unit || ""}`);

function Gauge({ score, status }) {
  const r = 54; const c = 2 * Math.PI * r; const v = Math.max(0, Math.min(100, score || 0));
  return (
    <svg viewBox="0 0 140 140" className="h-36 w-36" role="img" aria-label={`${points(score)} out of 100`}>
      <circle cx="70" cy="70" r={r} fill="none" stroke="#e2e8f0" strokeWidth="12" /><circle cx="70" cy="70" r={r} fill="none" stroke={look(status)[0]} strokeWidth="12" strokeDasharray={`${(v / 100) * c} ${c}`} transform="rotate(-90 70 70)" />
      <text x="70" y="78" textAnchor="middle" className="fill-slate-900 font-heading" style={{ fontSize: 34, fontWeight: 600 }}>{points(score)}</text><text x="70" y="96" textAnchor="middle" className="fill-slate-500" style={{ fontSize: 11 }}>out of 100</text>
    </svg>
  );
}
/** How a figure moved against the time before. `down`: less is better. */
function Moved({ now, before, down }) {
  if (!before) return null;
  const c = ((now - before) / Math.abs(before)) * 100;
  const Arrow = c >= 0 ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center ${(down ? c <= 0 : c >= 0) ? "text-emerald-700" : "text-red-700"}`}><Arrow size={12} />{num(Math.abs(Math.round(c)))}%</span>;
}
function Pillar({ p }) {
  const [open, setOpen] = useState(false);
  const [color] = look(p.status);
  return (
    <section className="panel p-4">
      <button type="button" className="w-full text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="flex items-center justify-between gap-2"><span className="font-heading font-semibold">{p.label}</span><ChevronDown size={16} className={`text-slate-400 transition-transform ${open ? "rotate-180" : ""}`} /></span>
        <span className="mt-2 flex items-center gap-3"><span className="w-9 font-heading text-2xl font-semibold tabular">{points(p.score)}</span><span className="h-2 flex-1 rounded-sm bg-slate-100"><span className="block h-2 rounded-sm" style={{ width: `${p.score || 0}%`, background: color }} /></span></span>
      </button>
      <ul className={`mt-3 space-y-1.5 ${open ? "" : "hidden sm:block"}`}>{p.metrics.map((m) => <li key={m.key} className="flex items-start justify-between gap-3 text-xs"><span className="text-slate-600">{m.label}{open && <span className="block text-slate-500">{[m.raw, `aim: ${m.target}`].filter(Boolean).join(" · ")}</span>}</span><span className="shrink-0 font-semibold tabular" style={{ color: look(m.status)[0] }}>{amount(m)}</span></li>)}</ul>
    </section>
  );
}

export default function Health() {
  const { can } = useAuth();
  const [f, set] = useFilters({ ...startOf("days90"), city: "", locality: "" });
  const towns = useShared("/locations", []);
  const town = towns.find((t) => t.name === f.city);
  const ask = { frm: f.frm, to: f.to, city: f.city, locality: f.locality };
  const g = useGet("/ceo/dashboard", ask);
  const allowed = (link) => link && can({ leads: "leads", visits: "leads", deals: "deals", expenses: "finance", finance: "finance", collections: "leases", properties: "properties", "short-stay": "shortstay", maintenance: "maintenance", settings: "settings", investors: "investors", business: "dashboard" }[link.split("/")[2]?.split("?")[0]] || "dashboard");
  return (
    <div data-testid="ceo-dashboard">
      <PageHeader title="Company health" sub="Six parts of the company, each worth points.">
        {can("ceo", "e") && <><Do className="btn-line" onClick={() => openFile("/ceo/report.pdf", ask, `Company health ${f.frm} to ${f.to}`)} data-testid="ceo-pdf-btn">Report (PDF)</Do><Do className="btn-line" onClick={() => openFile("/ceo/report.csv", ask, "Company health")} data-testid="ceo-csv-btn">Excel (CSV)</Do></>}
      </PageHeader>
      <Filters><Period frm={f.frm} to={f.to} onChange={set} />
        <Pick all="Every town" value={f.city} onChange={(city) => set({ city, locality: "" })} options={towns.map((t) => ({ value: t.name, label: t.name }))} testid="ceo-town" />
        {town?.localities?.length > 0 && <Pick all="Every area" value={f.locality} onChange={(locality) => set({ locality })} options={town.localities.map((l) => ({ value: l.name, label: l.name }))} />}</Filters>
      <Load of={g}>{(d) => {
        const k = d.kpis;
        const [, tone, word] = look(d.status);
        return (
          <div className={`space-y-4 sm:space-y-6 ${g.stale ? "opacity-50" : ""}`}>
            <div className="grid gap-4 lg:grid-cols-[minmax(0,17rem)_1fr]">
              <section className="panel flex flex-col items-center justify-center p-5 text-center" data-testid="health-score">
                <Gauge score={d.score} status={d.status} /><p className="mt-1"><Badge v={d.status} tone={tone} text={word} /></p>
                {d.prev_score != null && d.score != null && <p className="mt-2 text-sm text-slate-600">{points(d.prev_score)} in the {d.period.days} days before</p>}
                <p className="mt-2 text-xs text-slate-500">{fmtDate(d.period.from)} to {fmtDate(d.period.to)}. Parts without figures do not count.</p>
              </section>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" data-testid="pillars">{d.pillars.map((p) => <Pillar key={p.key} p={p} />)}</div>
            </div>
            {d.fix_first.length > 0 && <Section title="Do these first" testid="fix-first"><ol className="divide-y divide-slate-100">{d.fix_first.map((m, i) => (
              <li key={m.key} className="flex flex-wrap items-start gap-x-3 gap-y-2 py-3 text-sm"><span className="w-5 font-heading text-lg font-semibold leading-tight text-slate-400">{i + 1}</span><span className="min-w-0 flex-1 basis-56"><span className="font-medium">{m.label}: {amount(m)}</span><span className="block text-slate-700">{m.fix}</span><span className="block text-xs text-slate-500">{[m.raw, `aim: ${m.target}`].filter(Boolean).join(" · ")}</span></span>{allowed(m.link) && <Link to={m.link} className="btn-line btn-sm ml-8 sm:ml-0">Open</Link>}</li>))}</ol></Section>}
            <Kpis cols="grid-cols-2 lg:grid-cols-4 xl:grid-cols-6">
              <Kpi title="Income" value={inrShort(k.revenue)} hint={<Moved now={k.revenue} before={k.prev.revenue} />} /><Kpi title="Expenses" value={inrShort(k.expenses)} hint={<Moved now={k.expenses} before={k.prev.expenses} down />} /><Kpi title="Profit" value={inrShort(k.net)} tone={k.net < 0 ? "red" : undefined} hint={k.revenue ? `${Math.round((k.net / k.revenue) * 100)}% of income` : undefined} />
              {k.collected != null && <Kpi title="Money received" value={inrShort(k.collected)} hint={`${inrShort(k.receivables)} to come`} />}<Kpi title="Rent for owners" value={inrShort(k.rent_collected)} hint={k.arrears > 0 ? `${inrShort(k.arrears)} late` : "none late"} /><Kpi title="Commission" value={inrShort(k.commission)} hint={<Moved now={k.commission} before={k.prev.commission} />} />
              <Kpi title="New enquiries" value={num(k.new_leads)} hint={<Moved now={k.new_leads} before={k.prev.new_leads} />} /><Kpi title="Deals won" value={num(k.deals_won)} hint={`${k.deals_new} new, ${plural(k.visits_done, "visit")}`} /><Kpi title="Managed homes let" value={k.managed ? `${k.occupied} of ${k.managed}` : "–"} /><Kpi title="Paid by guests" value={inrShort(k.ss_gross)} hint={`${k.ss_nights} of ${k.ss_available} nights`} /><Kpi title="On the website" value={num(k.published)} hint={`${k.stale} older than 90 days`} />
              {d.investors && <Kpi title="Investors' money" value={inrShort(d.investors.capital)} hint={`${inrShort(d.investors.payouts)} paid out`} />}</Kpis>
            <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[1.3fr_1fr]">
              <Section title="The last six months"><ResponsiveContainer width="100%" height={260}><ComposedChart data={d.trend.map((x) => ({ ...x, m: fmtMonth(x.month) }))} margin={{ left: 0, right: 4 }}><CartesianGrid stroke="#f1f5f9" vertical={false} /><XAxis dataKey="m" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={inrShort} width={64} /><Tooltip formatter={(v) => inr(v)} /><Legend wrapperStyle={{ fontSize: 12 }} /><Bar dataKey="revenue" name="Income" fill="#1e293b" isAnimationActive={false} /><Bar dataKey="expenses" name="Expenses" fill="#cbd5e1" isAnimationActive={false} /><Curve dataKey="net" name="Profit" stroke="#15803d" strokeWidth={2} dot={false} isAnimationActive={false} /></ComposedChart></ResponsiveContainer></Section>
              <Section title="Where our income comes from"><Shares total={k.revenue} items={Object.entries(k.by_service).filter((x) => x[1]).sort((a, b) => b[1] - a[1]).map(([s, v]) => [serviceName(s), v])} /></Section>
            </div>
            {d.league?.length > 1 && <Section title="Branches beside each other" testid="branch-league"><DataTable rows={d.league.map((r) => ({ ...r, id: r.branch_id }))} columns={[{ key: "branch", label: "Branch", m: "title" }, { key: "score", label: "Points", m: "badge", render: (r) => <b>{points(r.score)}</b> }, { key: "revenue", label: "Income", right: true, render: (r) => inrShort(r.revenue) }, { key: "net", label: "Profit", right: true, render: (r) => <span className={r.net < 0 ? "text-red-700" : ""}>{inrShort(r.net)}</span> }, { key: "new_leads", label: "Enquiries", right: true }, { key: "deals_won", label: "Deals won", right: true }, { key: "conversion", label: "Enquiries won", right: true, render: (r) => (r.conversion == null ? "–" : `${num(r.conversion)}%`) }, { key: "occupancy", label: "Homes let", right: true, render: (r) => (r.occupancy == null ? "–" : `${num(r.occupancy)}%`) }, { key: "arrears", label: "Late rent", right: true, render: (r) => inrShort(r.arrears) }]} /></Section>}
          </div>);
      }}</Load>
    </div>
  );
}
