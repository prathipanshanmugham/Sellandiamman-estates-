import { Droplet, FileDown, Receipt, Zap } from "lucide-react";
import { openFile } from "../../shared/api";
import { fmtDate, inr, num } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Badge, Load } from "../../shared/view";
import { Empty, Title } from "../parts";
import { usePay } from "./pay";

const ICON = { electricity: Zap, water: Droplet };
const STATE = { due: ["amber", "To pay"], partly_paid: ["amber", "Partly paid"], paid: ["green", "Paid"], waived: ["grey", "Not to pay"] };

export default function TenantBills() {
  const g = useGet("/tenant/bills");
  const pay = usePay(g.reload);
  const card = (b) => {
    const Icon = ICON[b.kind] || Receipt;
    const open = ["due", "partly_paid"].includes(b.status);
    const [tone, text] = b.overdue ? ["red", "Late"] : STATE[b.status] || ["grey", b.status];
    const t = { lease_id: b.lease_id, kind: "charge", charge_id: b.id };
    return (
      <li key={b.id} className="panel p-4" data-testid={`bill-${b.code}`}>
        <div className="flex items-start gap-3"><Icon size={18} className="mt-0.5 shrink-0 text-slate-500" />
          <div className="min-w-0 flex-1"><p className="break-words font-medium">{b.label}</p><p className="mt-0.5 text-xs text-slate-500">{[b.code, `by ${fmtDate(b.due_date)}`, b.consumer_no && `service number ${b.consumer_no}`].filter(Boolean).join(" · ")}</p>
            {b.units != null && b.rate != null && <p className="mt-1 text-xs text-slate-600" data-testid="bill-meter">Meter {num(b.reading_prev)} to {num(b.reading_curr)}: {num(b.units)} units at {inr(b.rate)}{b.fixed ? `, and ${inr(b.fixed)} fixed` : ""}</p>}
            {open && b.mode === "direct" && <p className="mt-1 text-xs text-amber-800">Pay this one to the provider yourself, then tell us.</p>}</div>
          <div className="shrink-0 text-right"><p className="font-semibold tabular">{inr(b.amount)}</p><div className="mt-1"><Badge v="x" tone={tone} text={text} /></div></div></div>
        {(open || b.payments?.length > 0) && <div className="mt-3 flex flex-wrap items-center gap-2 pl-7">
          {open && b.mode === "collect" && <button type="button" className="btn-dark btn-sm" onClick={() => pay.pay(t)}>Pay {inr(b.balance)}</button>}
          {open && <button type="button" className="btn-line btn-sm" onClick={() => pay.paid({ ...t, amount: b.balance, label: b.label })} data-testid={`bill-paid-${b.code}`}>I have paid</button>}
          {(b.payments || []).map((p) => (p.receipt_no ? <button key={p.id} type="button" className="btn-line btn-sm" onClick={() => openFile(`/tenant/bill-receipts/${p.id}/pdf`, null, `Receipt ${p.receipt_no}`)}><FileDown size={14} />Receipt, {inr(p.amount)}</button> : <span key={p.id} className="text-xs text-slate-500">{inr(p.amount)} paid on {fmtDate(p.date)}</span>))}</div>}
      </li>);
  };
  return (
    <div>
      <Title sub="EB, water, maintenance and so on">Bills</Title>
      <Load of={g} what="Your bills">{(rows) => {
        const open = rows.filter((b) => ["due", "partly_paid"].includes(b.status));
        const done = rows.filter((b) => !open.includes(b));
        return (
          <div className="space-y-6" data-testid="tenant-bills">
            {open.length ? <><p className="text-sm text-slate-700">Together <b className="tabular" data-testid="bills-due">{inr(open.reduce((t, b) => t + b.balance, 0))}</b> to pay</p><ul className="space-y-3">{open.map(card)}</ul></> : <Empty>No bills to pay.</Empty>}
            {done.length > 0 && <section><h2 className="mb-3 font-heading text-base font-semibold">Earlier</h2><ul className="space-y-3">{done.map(card)}</ul></section>}
          </div>);
      }}</Load>
      {pay.windows}
    </div>
  );
}
