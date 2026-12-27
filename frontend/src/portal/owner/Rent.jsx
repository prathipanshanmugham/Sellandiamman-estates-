import { useState } from "react";
import { FileDown } from "lucide-react";
import { openFile } from "../../shared/api";
import { fmtDate, fmtMonth, inr, nth, payMethod, plural, rentFor } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Badge, DataTable, Facts, Load, Section } from "../../shared/view";
import { Empty, Title } from "../parts";

function Lease({ l }) {
  const [all, setAll] = useState(false);
  const rows = all ? l.payments : l.payments.slice(0, 6);
  return (
    <Section title={l.property_title} note={`${l.tenant_name} · lease ${l.code}`} actions={<Badge v={l.status} text={l.status === "active" ? "Running" : "Ended"} />}>
      <Facts items={[["Rent", `${inr(l.rent)}, by the ${nth(l.due_day)}`], ["From", fmtDate(l.start_date)], ["Until", fmtDate(l.end_date)], ["Goes up", l.escalation_pct > 0 ? `${l.escalation_pct}% every ${l.escalation_every_months === 12 ? "year" : plural(l.escalation_every_months, "month")}` : "No"], ["Deposit we hold", inr(l.deposit_held)], ["Late", l.arrears > 0 ? <b key="a" className="text-red-700">{inr(l.arrears)}{l.oldest_period ? `, since ${fmtMonth(l.oldest_period)}` : ""}</b> : "Nothing"], ["Our fee", l.mgmt_fee_pct ? `${l.mgmt_fee_pct}% of the rent` : "-"]]} />
      <div className="mt-4"><DataTable testid={`owner-payments-${l.code}`} rows={rows} empty="No rent received yet." columns={[{ key: "period", label: "Month", m: "title", render: rentFor }, { key: "date", label: "Date", render: (p) => fmtDate(p.date) }, { key: "method", label: "How", render: (p) => payMethod(p.method) }, { key: "amount", label: "Amount", right: true, render: (p) => inr(p.amount) }, { key: "x", label: "", render: (p) => p.method !== "moved" && <button type="button" className="btn-line btn-sm" onClick={() => openFile(`/portal/rent-receipts/${p.id}/pdf`, null, `Rent receipt ${p.receipt_no}`)}><FileDown size={14} />Receipt</button> }]} />
        {rows.length < l.payments.length && <button type="button" className="tap mt-2 text-sm text-slate-600 underline" onClick={() => setAll(true)}>All {l.payments.length} payments</button>}</div>
    </Section>
  );
}
export default function OwnerRent() {
  const g = useGet("/portal/leases");
  return <div><Title sub="Who rents your homes and shops, and what they paid">Rent</Title><Load of={g} what="Your leases">{(rows) => (rows.length ? <div className="space-y-4 sm:space-y-6">{rows.map((l) => <Lease key={l.id} l={l} />)}</div> : <Empty>None of your homes is let through us yet.</Empty>)}</Load></div>;
}
