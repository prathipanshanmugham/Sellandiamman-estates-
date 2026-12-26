import { Link } from "react-router-dom";
import { fmtDate, fmtMonth, inr, label, plural, priceLabel } from "../../shared/format";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { PayoutBadge } from "../../shared/statement";
import { Badge, Kpi, Kpis, Line, Load, Section } from "../../shared/view";
import { Empty, Pic, Title } from "../parts";

const LIVE = ["published", "under_offer"];
const stand = (p) => (p.occupancy === "occupied" ? ["green", "Let"] : p.status === "under_offer" ? ["amber", "Under offer"] : p.status === "published" ? ["blue", "On the website"] : p.closed_as ? ["grey", label(p.closed_as)] : ["grey", p.transaction === "short_stay" ? "Short stay" : "Not on the website"]);

export default function OwnerHome() {
  const { user } = useAuth();
  const g = useGet("/portal/overview");
  return (
    <div>
      <Title sub="Your property with Sellandiamman Estates">Hello, {user.name}</Title>
      <Load of={g} what="Your property">{(d) => {
        const m = d.this_month;
        const s = d.last_statement;
        return (
          <div className="space-y-4 sm:space-y-6">
            <Kpis><Kpi title={`Rent received in ${fmtMonth(d.month)}`} value={inr(m.rent_collected)} to="/owner/rent" testid="owner-kpi-rent" /><Kpi title="For you so far" value={inr(Math.max(0, m.net_payable))} hint={`after our fee${m.expenses > 0 ? " and repairs" : ""}`} to="/owner/statements" testid="owner-kpi-net" /><Kpi title="Late rent" value={inr(d.arrears)} tone={d.arrears > 0 ? "red" : undefined} hint={d.arrears > 0 ? "we are reminding them" : "nobody is late"} to="/owner/rent" testid="owner-kpi-arrears" /><Kpi title="Open requests" value={d.open_tickets} to="/owner/requests" testid="owner-kpi-requests" /></Kpis>
            <div className="grid items-start gap-4 sm:gap-6 lg:grid-cols-2">
              {s && <Section title={`Statement for ${fmtMonth(s.month)}`} actions={<PayoutBadge s={s} />}><p className="font-heading text-2xl font-semibold tabular">{inr(Math.max(0, s.net_payable))}</p><p className="mt-0.5 text-sm text-slate-600">{s.payout_status === "paid" ? `Paid to you${s.payout_reference ? `, bank reference ${s.payout_reference}` : ""}` : s.net_payable < 0 ? "The costs were more than the rent. The rest is taken from the next statement." : "We pay it to your bank account and send you the reference."}</p><Link to={`/owner/statements?month=${s.month}`} className="btn-line btn-sm mt-3">See every line</Link></Section>}
              {(d.ending_soon.length > 0 || d.rent_due.length > 0) && <Section title="Coming up">{d.ending_soon.map((x) => <Line key={x.lease_code} title={`Lease ends on ${fmtDate(x.end_date)}`} sub={x.property_title} right={<Link className="underline" to="/owner/requests?new=1">Tell us what you want</Link>} />)}{d.rent_due.slice(0, 4).map((x) => <Line key={x.lease_code + x.period} title={`Rent for ${fmtMonth(x.period)} by ${fmtDate(x.due_date)}`} sub={`${x.property_title} · ${x.tenant_name}`} right={inr(x.balance)} />)}{d.upcoming_stays > 0 && <Line to="/owner/stays" title={`${plural(d.upcoming_stays, "short stay", "short stays")} booked`} />}</Section>}
            </div>
            <section><h2 className="mb-3 font-heading text-base font-semibold">Your properties</h2>
              {!d.properties.length && <Empty>We have no property of yours yet. <Link to="/owner/requests?new=1" className="underline">Tell us about one</Link>.</Empty>}
              <div className="grid gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-3">{d.properties.map((p) => { const [tone, text] = stand(p); return (
                <div key={p.id} className="panel overflow-hidden" data-testid={`owner-prop-${p.code}`}><Pic src={p.images?.[0]} className="aspect-[16/9] w-full" /><div className="p-4"><div className="flex items-start justify-between gap-2"><p className="min-w-0 break-words font-heading font-semibold">{p.title}</p><Badge v="x" tone={tone} text={text} /></div><p className="mt-0.5 text-xs text-slate-500">{p.locality}, {p.city} · {p.code}</p><p className="mt-2 text-sm">{priceLabel(p)}{p.mgmt_fee_pct ? <span className="text-slate-500"> · our fee {p.mgmt_fee_pct}%</span> : ""}</p>{p.listing_id && LIVE.includes(p.status) && <Link to={`/properties/${p.listing_id}`} className="tap mt-1 text-sm text-slate-600 underline">See it on the website</Link>}</div></div>); })}</div>
            </section>
          </div>);
      }}</Load>
    </div>
  );
}
