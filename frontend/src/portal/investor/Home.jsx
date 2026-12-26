import { lazy, Suspense } from "react";
import { Link } from "react-router-dom";
import { fmtDate, inrShort } from "../../shared/format";
import { useGet } from "../../shared/load";
import { pct, PROJECT_KINDS, word } from "../../shared/projects";
import { useAuth } from "../../shared/session";
import { Badge, Kpi, Kpis, Line, Load, Section, Waiting } from "../../shared/view";
import { Empty, Person, Pic, Title } from "../parts";

const ValueChart = lazy(() => import("../../shared/ValueChart"));
export default function InvestorHome() {
  const { user } = useAuth();
  const g = useGet("/investor/overview");
  return (
    <div>
      <Title sub="Your money in our projects">Hello, {user.name}</Title>
      <Load of={g} what="Your investments">{(d) => {
        const t = d.totals;
        return (
          <div className="space-y-4 sm:space-y-6">
            <Kpis cols="grid-cols-2 lg:grid-cols-4"><Kpi title="Invested" value={inrShort(t.active_invested)} testid="inv-kpi-invested" /><Kpi title="Worth now" value={inrShort(t.current_value)} testid="inv-kpi-value" /><Kpi title="Paid to you" value={inrShort(t.net_distributions)} hint={t.tds > 0 ? `after ${inrShort(t.tds)} TDS` : undefined} to="/investor/payouts" testid="inv-kpi-payouts" /><Kpi title="Return a year" value={pct(t.xirr)} hint={`gain so far ${inrShort(t.gain)}`} testid="inv-kpi-xirr" /></Kpis>
            {!d.holdings.length && <Empty>We have no investment in your name yet.</Empty>}
            {d.holdings.length > 0 && <section><h2 className="mb-3 font-heading text-base font-semibold">Your projects</h2><div className="grid gap-3 sm:gap-4 md:grid-cols-2">{d.holdings.map((h) => (
              <Link key={h.id} to={`/investor/holdings/${h.id}`} className="panel block overflow-hidden hover:border-slate-400" data-testid={`holding-${h.code}`}><Pic src={h.project?.cover_image} className="aspect-[16/7] w-full" /><div className="p-4"><div className="flex items-start justify-between gap-2"><p className="min-w-0 break-words font-heading font-semibold">{h.project_name}</p>{h.status !== "active" && <Badge v="x" tone="grey" text="Paid back" />}</div><p className="mt-0.5 text-xs text-slate-500">{[word(PROJECT_KINDS, h.project?.kind), h.project?.locality, h.project?.city].filter(Boolean).join(" · ")}</p>
                <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">{[["Put in", inrShort(h.amount)], h.status === "active" ? ["Worth now", inrShort(h.current_value)] : ["Paid back", inrShort(h.exit_amount)], ["Return a year", pct(h.xirr)]].map(([k, v]) => <div key={k}><dt className="text-xs text-slate-500">{k}</dt><dd className="font-medium tabular">{v}</dd></div>)}</dl></div></Link>))}</div></section>}
            {d.series.length > 1 && <Section title="Over time"><Suspense fallback={<Waiting />}><ValueChart series={d.series} /></Suspense></Section>}
            <div className="grid items-start gap-4 sm:gap-6 lg:grid-cols-2">
              <Section title="Latest payouts" actions={d.recent_payouts.length > 0 && <Link to="/investor/payouts" className="tap text-sm text-slate-600 underline">All</Link>}>{d.recent_payouts.length ? d.recent_payouts.map((x) => <Line key={x.id} title={x.project_name} sub={[fmtDate(x.date), x.period].filter(Boolean).join(" · ")} right={<b className="tabular">{inrShort(x.net)}</b>} />) : <p className="text-sm text-slate-500">No payouts yet.</p>}</Section>
              <div className="space-y-4 sm:space-y-6"><Section title="News" actions={d.updates.length > 0 && <Link to="/investor/updates" className="tap text-sm text-slate-600 underline">All</Link>}>{d.updates.length ? d.updates.slice(0, 3).map((u) => <Line key={u.id} to="/investor/updates" title={u.title} sub={`${u.project_name} · ${fmtDate(u.at)}`} />) : <p className="text-sm text-slate-500">No news yet.</p>}</Section><Person p={d.rm} title="Who looks after you" text="Hello, I have a question about my investment." /></div>
            </div>
          </div>);
      }}</Load>
    </div>
  );
}
