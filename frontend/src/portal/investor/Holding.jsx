import { Link, useParams } from "react-router-dom";
import { ChevronLeft } from "lucide-react";
import { fmtDate, inr, inrShort, plural } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Markdown } from "../../shared/markdown";
import { BASIS, pct, PROJECT_KINDS, PROJECT_STATUS, word } from "../../shared/projects";
import { Facts, Kpi, Kpis, Line, Load, Section } from "../../shared/view";
import { Pic } from "../parts";
import { PayoutTable } from "./parts";

export default function Holding() {
  const { id } = useParams();
  const g = useGet(`/investor/holdings/${id}`);
  return (
    <Load of={g} what="This project" back="/investor">{(h) => {
      const p = h.project;
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="investor-holding">
          <div><Link to="/investor" className="tap inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900"><ChevronLeft size={14} />Home</Link><h1 className="mt-1 break-words font-heading text-2xl font-semibold">{p.name}</h1><p className="mt-1 text-sm text-slate-600">{[word(PROJECT_KINDS, p.kind), p.locality, p.city, word(PROJECT_STATUS, p.status)].filter(Boolean).join(" · ")}</p></div>
          <Pic src={p.cover_image} className="h-44 w-full rounded-sm sm:h-60" />
          <Kpis><Kpi title="You put in" value={inr(h.amount)} hint={fmtDate(h.date)} />{h.status === "active" ? <Kpi title="Worth now" value={inr(h.current_value)} hint={`your part is ${pct(h.share_pct)}`} /> : <Kpi title="Paid back" value={inr(h.exit_amount)} hint={fmtDate(h.exit_date)} />}<Kpi title="Paid to you" value={inr(h.net_distributions)} hint={h.tds > 0 ? `after ${inr(h.tds)} TDS` : undefined} /><Kpi title="Return a year" value={pct(h.xirr)} hint={p.target_irr_pct ? `planned ${pct(p.target_irr_pct)}` : undefined} /></Kpis>
          <Section title="About the project">{p.description && <p className="mb-4 whitespace-pre-line text-sm text-slate-700">{p.description}</p>}<Facts items={[["Started", fmtDate(p.start_date)], ["Runs for", plural(p.horizon_months, "month")], ["Expected payout", p.expected_yield_pct ? `${pct(p.expected_yield_pct)} a year` : "-"]]} /></Section>
          <div className="grid items-start gap-4 sm:gap-6 lg:grid-cols-2">
            <Section title="News">{p.updates?.length ? <ul className="space-y-4">{[...p.updates].reverse().map((u) => <li key={u.id}><p className="text-sm font-medium">{u.title}</p><Markdown text={u.body} className="prose-article !text-sm !leading-6 [&_p]:!my-1.5" /><p className="text-xs text-slate-500">{fmtDate(u.at)}</p></li>)}</ul> : <p className="text-sm text-slate-500">No news yet.</p>}</Section>
            <Section title="What the project was worth">{p.valuations?.length ? [...p.valuations].reverse().map((v, i) => <Line key={i} title={inrShort(v.value)} sub={`${fmtDate(v.date)} · ${word(BASIS, v.method)}`} />) : <p className="text-sm text-slate-500">Not valued yet, so it is shown at the money put in.</p>}</Section>
          </div>
          <Section title="Payouts"><PayoutTable rows={h.payouts} project={false} /></Section>
        </div>);
    }}</Load>
  );
}
