// Paying rent and bills, and telling us that it is paid.
import { useState } from "react";
import { Copy } from "lucide-react";
import { get, post } from "../../shared/api";
import { act, toast } from "../../shared/dialogs";
import { FormDialog } from "../../shared/form";
import { fmtMonth, inr, payOptions, today } from "../../shared/format";
import { copyText } from "../../shared/links";
import { useGet, useMedia } from "../../shared/load";
import { Load, Modal } from "../../shared/view";

const partText = (p) => (p.kind === "rent" ? `Rent ${fmtMonth(p.period)}` : p.label);

function PayTo({ to }) {
  const copy = async (v) => { if (await copyText(v)) toast.success("Copied"); };
  const rows = [["UPI", to.upi_id], ["Name", to.account_name], ["Bank", to.bank_name], ["Account", to.account_no], ["IFSC", to.ifsc]].filter((r) => r[1]);
  if (!to.upi_id && !to.account_no) return <p className="text-sm text-slate-700">Pay at our office, or ask us for the account.</p>;
  return <div className="divide-y divide-slate-100 rounded-sm border border-slate-200 px-3">{rows.map(([k, v]) => <div key={k} className="flex items-center justify-between gap-3 py-1 text-sm"><span className="text-slate-500">{k}</span><span className="flex min-w-0 items-center gap-1 font-medium"><span className="text-right [overflow-wrap:anywhere]">{v}</span><button type="button" className="shrink-0 rounded-sm p-2 text-slate-500 hover:bg-slate-100" onClick={() => copy(v)} aria-label={`Copy ${k}`}><Copy size={14} /></button></span></div>)}</div>;
}

function PayWindow({ target, onClose, onPaid }) {
  const { lease_id, kind, period, charge_id } = target; // eslint-disable-line camelcase
  const g = useGet("/tenant/pay", { lease_id, kind, period, charge_id });
  const phone = useMedia("(max-width: 639px)");
  return (
    <Modal open onClose={onClose} title="Pay">
      <Load of={g} what="The amount" compact>{(p) => (
        <div className="space-y-4" data-testid="pay-dialog">
          <div><p className="font-heading text-3xl font-semibold tabular" data-testid="pay-amount">{inr(p.amount)}</p>{p.parts.length > 1 ? <ul className="mt-2 text-sm text-slate-600">{p.parts.map((x, i) => <li key={i} className="flex justify-between gap-3"><span>{partText(x)}</span><span className="tabular">{inr(x.amount)}</span></li>)}</ul> : <p className="text-sm text-slate-600">{p.label}</p>}</div>
          {p.direct ? <p className="rounded-sm bg-amber-50 p-3 text-sm text-amber-900">{p.message}{p.consumer_no && ` Your service number is ${p.consumer_no}.`}</p> : <>
            {p.upi_uri && (phone ? <a className="btn-dark w-full" href={p.upi_uri} data-testid="upi-link">Open GPay, PhonePe or another UPI app</a> : <div className="flex items-center gap-4 rounded-sm border border-slate-200 p-4"><div className="h-36 w-36 shrink-0 [&>svg]:h-full [&>svg]:w-full" role="img" aria-label="UPI QR code" dangerouslySetInnerHTML={{ __html: p.qr_svg }} /><p className="text-sm text-slate-700">Scan this with GPay, PhonePe, Paytm or any UPI app. The amount is filled in.</p></div>)}
            {phone && p.upi_uri && <details className="text-sm"><summary className="tap cursor-pointer text-slate-600 underline">Show the QR code</summary><div className="mx-auto mt-2 h-48 w-48 [&>svg]:h-full [&>svg]:w-full" role="img" aria-label="UPI QR code" dangerouslySetInnerHTML={{ __html: p.qr_svg }} /></details>}
            <PayTo to={p.pay_to} />{p.pay_to.note && <p className="text-xs text-slate-500">{p.pay_to.note}</p>}</>}
          <div className="form-end"><button type="button" className="btn-line" onClick={onClose}>Close</button><button type="button" className="btn-dark" onClick={() => onPaid({ ...target, amount: p.amount, label: p.label })} data-testid="pay-done">I have paid</button></div>
        </div>)}</Load>
    </Modal>
  );
}

function PaidWindow({ target, onClose, onDone }) {
  const early = target.kind === "rent" && !target.period && !target.amount;
  return (
    <FormDialog open onClose={onClose} title="I have paid" note={early ? "Rent, for one month or several" : target.label} submitLabel="Tell us" initial={{ amount: target.amount || "", date: today(), method: "upi" }}
      fields={[{ name: "amount", label: "Amount", type: "money", required: true, min: 0.01, max: early ? undefined : target.kind === "rent" ? undefined : target.amount }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }, { name: "method", label: "How", type: "select", required: true, options: payOptions() }, { name: "reference", label: "UPI or bank reference", max: 100, hint: "So that we find it quickly" }, { name: "note", label: "Note", type: "textarea", rows: 2, max: 500 }]}
      onSubmit={async (v, once) => { await post(`/tenant/leases/${target.lease_id}/payment-notices`, { ...v, kind: target.kind, ...(target.kind === "rent" && target.period ? { period: target.period } : {}), ...(target.charge_id ? { charge_id: target.charge_id } : {}), idempotency_key: once }); act(async () => true, "Thank you. We check it and send the receipt, usually within a working day."); onDone(); }} />
  );
}

/** const pay = usePay(reload); pay.pay({lease_id, kind, period, charge_id}); pay.paid({...}); {pay.windows} */
export function usePay(onDone) {
  const [now, setNow] = useState(null);
  const close = () => setNow(null);
  const paid = async (t) => {
    if (t.amount) { setNow({ is: "paid", t }); return; }
    // what is due fills the form in; when nothing is due, rent can still be paid early
    const due = await get("/tenant/pay", t).catch(() => null);
    setNow({ is: "paid", t: due ? { ...t, amount: due.amount, label: due.label } : { lease_id: t.lease_id, kind: "rent" } });
  };
  return {
    pay: (t) => setNow({ is: "pay", t }), paid,
    windows: now && (now.is === "pay" ? <PayWindow target={now.t} onClose={close} onPaid={paid} /> : <PaidWindow target={now.t} onClose={close} onDone={onDone} />),
  };
}
