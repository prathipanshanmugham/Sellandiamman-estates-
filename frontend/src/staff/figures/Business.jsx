import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtMonth, inr, inrShort, label, num, plural } from "../../shared/format";
import { useFilters, useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { DataTable, Filters, Kpi, Kpis, Load, PageHeader, Section } from "../../shared/view";
import { INVOICE_FOR, STAGES } from "../parts/choices";
import { Period, startOf } from "./period";

const SIX = "grid-cols-2 lg:grid-cols-3 xl:grid-cols-6";
export const serviceName = (k) => INVOICE_FOR.find((t) => t.value === k)?.label || label(k);
export function Shares({ items, total }) {
  if (!items.length) return <p className="text-sm text-slate-500">Nothing in this time.</p>;
  return <ul className="space-y-2.5">{items.map(([name, v]) => <li key={name}><p className="flex justify-between gap-3 text-sm"><span>{name}</span><span className="tabular">{inr(v)}</span></p><span className="mt-1 block h-1.5 rounded-sm bg-slate-100"><span className="block h-1.5 rounded-sm bg-slate-900" style={{ width: `${total > 0 ? Math.max(0, Math.min(100, (v / total) * 100)) : 0}%` }} /></span></li>)}</ul>;
}

export default function Business() {
  const { can } = useAuth();
  const [f, set] = useFilters(startOf("month"));
  const g = useGet("/dashboard", { frm: f.frm, to: f.to });
  const link = (module, to) => (can(module) ? to : undefined);
  return (
    <div data-testid="dashboard">
      <PageHeader title="Business figures" sub="What you see depends on your role and branch." />
      <Filters><Period frm={f.frm} to={f.to} onChange={set} /></Filters>
      <Load of={g}>{({ leads, site_visits: visits, deals, finance: m, pm, shortstay: ss, customers, investors, staff }) => (
        <div className={`space-y-4 sm:space-y-6 ${g.stale ? "opacity-50" : ""}`}>
          {m && <Section title="Money" note="Only our own income. Prices of homes, owners' rent, deposits and what guests pay are not in it." testid="revenue-section">
            <Kpis cols={SIX}><Kpi title="Income" value={inrShort(m.revenue)} hint={m.revenue_before != null ? `before: ${inrShort(m.revenue_before)}` : undefined} testid="kpi-revenue" /><Kpi title="Expenses" value={inrShort(m.expenses)} to={link("finance", "/erp/expenses")} testid="kpi-expenses" /><Kpi title="Profit" value={inrShort(m.net)} tone={m.net < 0 ? "red" : undefined} /><Kpi title="Money received" value={inrShort(m.collected)} testid="kpi-collected" /><Kpi title="Customers owe us" value={inrShort(m.receivables)} hint={m.overdue_receivables > 0 ? `${inrShort(m.overdue_receivables)} late` : undefined} to={link("finance", "/erp/finance")} testid="kpi-receivables" /><Kpi title="Tenants owe" value={inrShort(m.arrears)} hint="rent that is late" to={link("leases", "/erp/collections?tab=rent&status=overdue")} /></Kpis>
            <Kpis cols="grid-cols-2 lg:grid-cols-4"><Kpi title="Commission earned" value={inrShort(m.earned_commission)} hint="deals closed" testid="kpi-earned" /><Kpi title="Commission to come" value={inrShort(m.expected_commission)} hint="open deals, agreement signed" testid="kpi-expected" /><Kpi title="Commission offered" value={inrShort(m.quoted_commission)} hint="open deals, nothing signed" testid="kpi-quoted" /><Kpi title="Management fees" value={inrShort(m.monthly_recurring_mgmt)} hint="each month, from leases" testid="kpi-mrr" /></Kpis>
          </Section>}
          {leads && <Kpis cols={SIX}><Kpi title="New enquiries" value={num(leads.new)} to={link("leads", "/erp/leads")} testid="kpi-new-leads" /><Kpi title="Late follow-ups" value={num(leads.awaiting_followup)} tone={leads.awaiting_followup ? "amber" : undefined} to={link("leads", "/erp/leads?overdue=1")} testid="kpi-overdue" /><Kpi title="Serious enquiries" value={num(leads.qualified)} /><Kpi title="Visits planned" value={num(visits.scheduled)} hint={`${visits.requested} asked for, ${visits.completed} done`} to={link("leads", "/erp/visits")} testid="kpi-visits" />{deals && <Kpi title="Deals talking price" value={num(deals.negotiating)} to={link("deals", "/erp/deals")} testid="kpi-negotiating" />}{deals && <Kpi title="Deals closed" value={num(deals.closed)} testid="kpi-closed" />}</Kpis>}
          {pm && <Kpis><Kpi title="Leases running" value={num(pm.active_leases)} to={link("leases", "/erp/leases")} testid="kpi-leases" /><Kpi title="Ending in 60 days" value={num(pm.expiring_60d)} to={link("leases", "/erp/leases?status=ending")} testid="kpi-expiring" /><Kpi title="Rentals without a tenant" value={num(pm.vacant)} testid="kpi-vacant" /><Kpi title="Repairs open" value={num(pm.open_work_orders)} to={link("maintenance", "/erp/maintenance")} testid="kpi-workorders" /></Kpis>}
          {ss && <Kpis cols="grid-cols-2 lg:grid-cols-4"><Kpi title="Stays" value={num(ss.bookings)} hint={plural(ss.nights, "night")} to={link("shortstay", "/erp/short-stay")} testid="kpi-bookings" /><Kpi title="Paid by guests" value={inrShort(ss.gross)} hint="not our income" /><Kpi title="A night, on average" value={inrShort(ss.adr)} testid="kpi-adr" /><Kpi title="Need something" value={num(ss.requests + ss.conflicts + ss.needs_details)} hint={`${ss.requests} asked for, ${ss.conflicts} sold twice`} to={link("shortstay", "/erp/short-stay")} /></Kpis>}
          {(customers || investors) && <Kpis cols="grid-cols-2 lg:grid-cols-4">{customers && <><Kpi title="Customers" value={num(customers.total)} hint={`${customers.new_this_month} new this month`} to={link("customers", "/erp/customers")} testid="kpi-customers" /><Kpi title="May get offers" value={num(customers.with_consent)} hint="they agreed to messages" /></>}{investors && <><Kpi title="Investors" value={num(investors.investors)} to={link("investors", "/erp/investors")} /><Kpi title="Their money at work" value={inrShort(investors.capital)} testid="kpi-investor-capital" /></>}</Kpis>}
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-2">
            {m && <Section title="The last six months"><ResponsiveContainer width="100%" height={240}><BarChart data={m.trend.map((x) => ({ ...x, m: fmtMonth(x.month) }))} margin={{ left: 0, right: 4 }}><CartesianGrid stroke="#f1f5f9" vertical={false} /><XAxis dataKey="m" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 11 }} tickFormatter={inrShort} width={64} /><Tooltip formatter={(v) => inr(v)} /><Legend wrapperStyle={{ fontSize: 12 }} /><Bar dataKey="revenue" name="Income" fill="#1e293b" isAnimationActive={false} /><Bar dataKey="expenses" name="Expenses" fill="#94a3b8" isAnimationActive={false} /></BarChart></ResponsiveContainer></Section>}
            {m && <Section title="Where our income comes from"><Shares total={m.revenue} items={m.by_service.filter((x) => x.amount).sort((a, b) => b.amount - a.amount).map((x) => [serviceName(x.service), x.amount])} /></Section>}
            {leads && <Section title="Enquiries by step"><Steps by={leads.by_stage} /></Section>}
            {leads && <Section title="Where enquiries come from"><DataTable testid="lead-sources-table" rows={leads.by_source.map((x) => ({ ...x, id: x.source }))} empty="No enquiries in this time." columns={[{ key: "source", label: "From", m: "title", render: (x) => label(x.source) }, { key: "leads", label: "Enquiries", right: true }, { key: "won", label: "Won", right: true }]} /></Section>}
            {staff && <Section title="Who has what"><DataTable testid="staff-table" rows={staff} empty="Nobody has enquiries." columns={[{ key: "name", label: "Name", m: "title" }, { key: "open", label: "Open enquiries", right: true }, { key: "won", label: "Won", right: true }, { key: "conversion", label: "Won of those finished", right: true, render: (x) => `${x.conversion}%` }]} /></Section>}
          </div>
        </div>)}</Load>
    </div>
  );
}
function Steps({ by }) {
  const most = Math.max(1, ...STAGES.map((s) => by[s] || 0));
  return <ul className="space-y-2">{STAGES.map((s) => <li key={s} className="grid grid-cols-[7.5rem_1fr_2.5rem] items-center gap-2 text-sm"><span className="truncate">{label(s)}</span><span className="block h-4 rounded-sm bg-slate-100"><span className="block h-4 rounded-sm bg-slate-700" style={{ width: `${((by[s] || 0) / most) * 100}%` }} /></span><span className="text-right tabular">{by[s] || 0}</span></li>)}</ul>;
}
