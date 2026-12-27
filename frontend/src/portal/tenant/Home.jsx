import { Link } from "react-router-dom";
import { MessageSquarePlus } from "lucide-react";
import { addDays, fmtDate, fmtMonth, inr, plural, today } from "../../shared/format";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Do, Load, Section } from "../../shared/view";
import { Empty, Person, Pic, Title } from "../parts";
import { usePay } from "./pay";

function Lease({ l, bills, pay }) {
  const due = l.due_now;
  const over = l.status !== "active";
  const late = l.arrears > 0;
  const direct = bills.filter((b) => b.mode === "direct");
  const next = l.next_due;
  return (
    <section className="panel overflow-hidden" data-testid={`tenant-lease-${l.code}`}>
      <div className="flex items-center gap-3 border-b border-slate-100 p-3 sm:p-4"><Pic src={l.property?.images?.[0]} className="h-14 w-20 rounded-sm" /><div className="min-w-0"><p className="font-heading font-semibold">{l.property_title}</p><p className="text-xs text-slate-500">{[l.property?.locality, l.property?.city].filter(Boolean).join(", ")}{over && " · you have moved out"}</p></div></div>
      <div className="p-4 sm:p-5">
        {due.total > 0 ? <>
          <p className="text-sm text-slate-600">To pay now</p><p className={`font-heading text-4xl font-semibold tabular ${late ? "text-red-700" : ""}`} data-testid="tenant-due">{inr(due.total)}</p>
          <p className="mt-1 text-sm text-slate-600">{[due.rent > 0 && `Rent ${inr(due.rent)}${late && l.oldest_period ? `, open since ${fmtMonth(l.oldest_period)}` : ""}`, due.bills > 0 && `${due.rent > 0 ? "bills" : "Bills"} ${inr(due.bills)}`].filter(Boolean).join(" and ")}</p>
        </> : <><p className="font-heading text-xl font-semibold" data-testid="tenant-due">Nothing to pay now</p>{next && <p className="mt-1 text-sm text-slate-600">Next: rent for {fmtMonth(next.period)}, {inr(next.balance)}, on {fmtDate(next.due_date)}</p>}</>}
        {l.checking > 0 && <p className="mt-3 rounded-sm bg-blue-50 p-3 text-sm text-blue-900" data-testid="tenant-checking">You told us that you paid {inr(l.checking)}. We are checking it; you do not have to do anything.</p>}
        <div className="mt-4 flex flex-wrap gap-2">
          {due.total > 0 ? <button type="button" className="btn-dark" onClick={() => pay.pay({ lease_id: l.id, kind: "all" })} data-testid="pay-btn">Pay {inr(due.total)}</button> : next && <button type="button" className="btn-line" onClick={() => pay.pay({ lease_id: l.id, kind: "rent", period: next.period })} data-testid="pay-btn">Pay early</button>}
          {(due.total > 0 || next) && <Do className="btn-line" onClick={() => pay.paid({ lease_id: l.id, kind: "all" })} data-testid="paid-btn">I have paid</Do>}
        </div>
        {direct.length > 0 && <ul className="mt-4 divide-y divide-slate-100 border-t border-slate-100">{direct.map((b) => <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm"><span className="min-w-0"><span className="block">{b.label}: <b className="tabular">{inr(b.balance)}</b></span><span className="block text-xs text-slate-500">Pay it to the provider by {fmtDate(b.due_date)}{b.consumer_no ? `, service number ${b.consumer_no}` : ""}</span></span><button type="button" className="btn-line btn-sm" onClick={() => pay.paid({ lease_id: l.id, kind: "charge", charge_id: b.id, amount: b.balance, label: b.label })}>I have paid it</button></li>)}</ul>}
        {over && l.to_refund > 0 && <p className="mt-3 text-sm text-slate-700">We owe you {inr(l.to_refund)} from the rent you paid ahead.</p>}
      </div>
    </section>
  );
}

export default function TenantHome() {
  const { user } = useAuth();
  const g = useGet("/tenant/overview");
  const pay = usePay(g.reload);
  return (
    <div>
      <Title sub="Your rented home, rent and bills">Hello, {user.name}</Title>
      <Load of={g} what="Your home">{(d) => {
        const now = d.leases.filter((l) => l.status === "active" || l.due_now.total > 0 || l.deposit_held > 0);
        const managers = [...new Map(d.leases.filter((l) => l.manager && l.status === "active").map((l) => [l.manager.phone, l.manager])).values()];
        return (
          <div className="grid items-start gap-4 sm:gap-6 lg:grid-cols-[1.6fr_1fr]">
            <div className="min-w-0 space-y-4 sm:space-y-6">
              {!d.leases.length && <Empty>We have no lease in your name yet. If you have just moved in, the person who looks after your home adds it soon.</Empty>}
              {now.map((l) => <Lease key={l.id} l={l} bills={d.bills_due.filter((b) => b.lease_id === l.id)} pay={pay} />)}
              {now.filter((l) => l.status === "active" && l.end_date <= addDays(today(), 60)).map((l) => <p key={l.id} className="rounded-sm bg-amber-50 p-4 text-sm text-amber-900" data-testid="lease-ending">Your lease ends on {fmtDate(l.end_date)}. <Link to="/tenant/requests?new=1" className="font-semibold underline">Tell us</Link> if you want to stay on or move out.</p>)}
            </div>
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Section title="Something broken, or a question?"><p className="text-sm text-slate-600">Repairs, cleaning, keys, papers or anything else.</p><Link to="/tenant/requests?new=1" className="btn-dark mt-3 w-full"><MessageSquarePlus size={16} />Ask us</Link>{d.open_requests > 0 && <Link to="/tenant/requests" className="tap mt-3 text-sm text-slate-700 underline" data-testid="tenant-kpi-requests">{plural(d.open_requests, "open request")}</Link>}</Section>
              {managers.map((m) => <Person key={m.phone} p={m} title="Who looks after your home" text="Hello, this is about my rented home." />)}
            </div>
          </div>);
      }}</Load>
      {pay.windows}
    </div>
  );
}
