import { useState } from "react";
import { FileDown } from "lucide-react";
import { openFile } from "../../shared/api";
import { fmtDate, fmtMonth, inr, label, nth, payMethod, plural, rentFor, today } from "../../shared/format";
import { useFilters, useGet } from "../../shared/load";
import { Badge, DataTable, Do, Facts, Line, Load, Section } from "../../shared/view";
import { Empty, Title } from "../parts";
import { usePay } from "./pay";

const state = (s, now) => (s.paid >= s.amount ? ["green", "Paid"] : s.checking > 0 ? ["blue", "We are checking"] : s.due_date < now ? ["red", s.paid > 0 ? "Partly paid" : "Late"] : s.paid > 0 ? ["amber", "Partly paid"] : ["grey", "To come"]);

function Lease({ id }) {
  const g = useGet(`/tenant/leases/${id}`);
  const pay = usePay(g.reload);
  const [all, setAll] = useState(false);
  const now = today();
  return (
    <Load of={g} what="Your lease">{(l) => {
      // what is open and the next months first; the rest on request
      const open = l.schedule.filter((s) => s.paid < s.amount);
      const shown = all ? l.schedule : [...l.schedule.filter((s) => s.paid >= s.amount).slice(-1), ...open.slice(0, Math.max(3, open.filter((s) => s.due_date <= now).length + 2))];
      return (
        <div className="space-y-4 sm:space-y-6" data-testid={`rent-${l.code}`}>
          <Section title={l.property_title} note={`Lease ${l.code}`} actions={l.next_due && <><button type="button" className="btn-dark btn-sm" onClick={() => pay.pay({ lease_id: l.id, kind: "rent" })}>Pay rent</button><Do className="btn-line btn-sm" onClick={() => pay.paid({ lease_id: l.id, kind: "rent" })} data-testid="rent-paid-btn">I have paid</Do></>}>
            <Facts items={[["Rent", `${inr(l.rent)}, by the ${nth(l.due_day)} of the month`], ["From", fmtDate(l.start_date)], ["Until", fmtDate(l.end_date)], ["Rent goes up", l.escalation_pct > 0 ? `${l.escalation_pct}% every ${l.escalation_every_months === 12 ? "year" : plural(l.escalation_every_months, "month")}` : "No"], ["Deposit we hold", inr(l.deposit_held)], ["Late", l.arrears > 0 ? <b key="a" className="text-red-700">{inr(l.arrears)}</b> : "Nothing"]]} />
          </Section>
          {l.notices.some((n) => n.status !== "confirmed") && <Section title="Payments you told us about">{l.notices.filter((n) => n.status !== "confirmed").map((n) => <Line key={n.id} title={`${inr(n.amount)}, ${n.label}`} sub={[`paid ${fmtDate(n.date)}`, n.reference, n.reason].filter(Boolean).join(" · ")} right={<Badge v={n.status} tone={n.status === "pending" ? "blue" : "red"} text={n.status === "pending" ? "We are checking" : "Not found"} />} />)}</Section>}
          <Section title="Month by month">
            <DataTable testid={`tenant-schedule-${l.code}`} rows={shown.map((s) => ({ ...s, id: s.period }))} columns={[{ key: "period", label: "Month", m: "title", render: (s) => fmtMonth(s.period) }, { key: "due_date", label: "By", render: (s) => fmtDate(s.due_date) }, { key: "amount", label: "Rent", right: true, render: (s) => inr(s.amount) }, { key: "paid", label: "Paid", right: true, render: (s) => inr(s.paid) }, { key: "st", label: "", m: "badge", render: (s) => { const [tone, text] = state(s, now); return <Badge v="x" tone={tone} text={text} />; } }]} />
            {shown.length < l.schedule.length && <button type="button" className="tap mt-2 text-sm text-slate-600 underline" onClick={() => setAll(true)}>All {l.schedule.length} months</button>}
          </Section>
          <Section title="Receipts"><DataTable testid={`tenant-receipts-${l.code}`} rows={l.payments} empty="No rent received yet." columns={[{ key: "receipt_no", label: "Receipt", m: "top" }, { key: "period", label: "For", m: "title", render: (p) => `Rent ${rentFor(p)}` }, { key: "date", label: "Date", render: (p) => fmtDate(p.date) }, { key: "method", label: "How", render: (p) => payMethod(p.method) }, { key: "amount", label: "Amount", right: true, render: (p) => inr(p.amount) }, { key: "pdf", label: "", render: (p) => p.method !== "moved" && <button type="button" className="btn-line btn-sm" onClick={() => openFile(`/tenant/rent-receipts/${p.id}/pdf`, null, `Rent receipt ${p.receipt_no}`)} data-testid={`tenant-receipt-${p.receipt_no}`}><FileDown size={14} />PDF</button> }]} /></Section>
          {(l.deposit_movements.length > 0 || l.handovers.length > 0) && <Section title="Deposit and keys">{l.deposit_movements.map((m, i) => <Line key={i} title={`${m.direction === "in" ? "Deposit received" : "Deposit given back"}: ${inr(m.amount)}`} sub={[fmtDate(m.created_at), m.reason].filter(Boolean).join(" · ")} />)}{l.handovers.map((h, i) => <Line key={`h${i}`} title={label(h.kind)} sub={[fmtDate(h.date), h.meter_readings && `meters ${h.meter_readings}`, h.notes].filter(Boolean).join(" · ")} />)}</Section>}
          {pay.windows}
        </div>);
    }}</Load>
  );
}

export default function TenantRent() {
  const g = useGet("/tenant/overview");
  const [f, set] = useFilters({ lease: "" });
  return (
    <div>
      <Title>Rent</Title>
      <Load of={g} what="Your lease">{(d) => {
        if (!d.leases.length) return <Empty>We have no lease in your name yet.</Empty>;
        const id = d.leases.some((l) => l.id === f.lease) ? f.lease : d.leases[0].id;
        return <>{d.leases.length > 1 && <select className="inp mb-4 sm:!w-auto" value={id} onChange={(e) => set({ lease: e.target.value })} aria-label="Lease">{d.leases.map((l) => <option key={l.id} value={l.id}>{l.property_title}, {l.status === "active" ? "now" : `until ${fmtDate(l.end_date)}`}</option>)}</select>}<Lease key={id} id={id} /></>;
      }}</Load>
    </div>
  );
}
