import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { addDays, inr, inrShort, num, today } from "../../shared/format";
import { useFilters, useGet } from "../../shared/load";
import { DataTable, DateRange, Kpi, Kpis, Load, Section } from "../../shared/view";

export default function Performance() {
  const [f, set] = useFilters({ frm: addDays(today(), -90), to: today() });
  const g = useGet("/short-stay/performance", { frm: f.frm, to: f.to });
  return (
    <div data-testid="stay-performance">
      <div className="mb-4"><DateRange frm={f.frm} to={f.to} onChange={(r) => r.frm && r.to && set(r)} /></div>
      <Load of={g}>{(d) => {
        const sum = (k) => d.platforms.reduce((t, p) => t + p[k], 0);
        const gross = sum("gross");
        return <div className={`space-y-4 sm:space-y-6 ${g.stale ? "opacity-50" : ""}`}>
          <Kpis><Kpi title="Paid by guests" value={inrShort(gross)} hint="Not our income" /><Kpi title="Taken by platforms" value={inrShort(sum("commission"))} hint={gross ? `${num(Math.round((sum("commission") / gross) * 1000) / 10)}%` : undefined} /><Kpi title="Nights sold" value={num(sum("nights"))} /><Kpi title="Our fees" value={inrShort(sum("mgmt_fee"))} /></Kpis>
          {d.platforms.length > 1 && <Section title="Where the money comes from"><ResponsiveContainer width="100%" height={240}><BarChart data={d.platforms} margin={{ left: 4, right: 4 }}><CartesianGrid stroke="#f1f5f9" vertical={false} /><XAxis dataKey="label" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={inrShort} width={64} /><Tooltip formatter={(v) => inr(v)} /><Legend wrapperStyle={{ fontSize: 12 }} /><Bar dataKey="net" name="Left after the platform" stackId="a" fill="#1e293b" isAnimationActive={false} /><Bar dataKey="commission" name="Taken by the platform" stackId="a" fill="#94a3b8" isAnimationActive={false} /></BarChart></ResponsiveContainer></Section>}
          <DataTable testid="platform-table" rows={d.platforms.map((p) => ({ ...p, id: p.platform }))} empty="No stays between these days." columns={[{ key: "label", label: "Platform", m: "title" }, { key: "bookings", label: "Bookings", right: true }, { key: "nights", label: "Nights", right: true }, { key: "gross", label: "Paid by guests", right: true, render: (x) => inr(x.gross) }, { key: "commission", label: "They took", right: true, render: (x) => `${inr(x.commission)} (${x.commission_pct}%)` }, { key: "adr", label: "A night, on average", right: true, render: (x) => inr(x.adr) }, { key: "avg_lead_days", label: "Booked ahead", right: true, render: (x) => (x.avg_lead_days != null ? `${num(x.avg_lead_days)} days` : "-") }, { key: "cancelled", label: "Cancelled", right: true }]} />
          <DataTable testid="unit-table" rows={d.units} empty="No homes." columns={[{ key: "title", label: "Home", m: "title" }, { key: "bookings", label: "Bookings", right: true }, { key: "nights", label: "Nights", right: true }, { key: "occupancy_pct", label: "Full", right: true, render: (x) => `${x.occupancy_pct}%` }, { key: "adr", label: "A night, on average", right: true, render: (x) => inr(x.adr) }, { key: "revpar", label: "For each night open", right: true, render: (x) => inr(x.revpar) }, { key: "gross", label: "Paid by guests", right: true, render: (x) => inr(x.gross) }, { key: "fees", label: "Our fees", right: true, render: (x) => inr(x.fees) }]} />
          <p className="text-xs text-slate-500">A stay over the end of a month is shared between the two months, night by night.</p>
        </div>;
      }}</Load>
    </div>
  );
}
