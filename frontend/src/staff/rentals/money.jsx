// Recording rent, bills and deposits: the same windows wherever a payment is entered.
import { post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog } from "../../shared/form";
import { addMonths, fmtMonth, inr, options, payOptions, plural, thisMonth, today } from "../../shared/format";
import { waLink } from "../../shared/links";
import { Do } from "../../shared/view";

const round = (n) => Math.round(n * 100) / 100;
const how = (held) => payOptions(...(held > 0 ? ["deposit"] : []));
export const receiptText = (r) => { const list = r.receipts || [r]; return list.length > 1 ? `Recorded: ${plural(list.length, "receipt")}, ${list[0].receipt_no} to ${list[list.length - 1].receipt_no}` : `Recorded. Receipt ${list[0].receipt_no || ""}`; };

/** lease: {id, tenant_name, arrears, next_due, rent, deposit_held, schedule?}; period: one month, or nothing for the oldest months first. */
export function RecordRent({ lease, period, open, onClose, onDone }) {
  const month = period && lease?.schedule?.find((s) => s.period === period);
  const due = month ? round(month.amount - month.paid) : lease?.arrears > 0 ? lease.arrears : lease?.next_due?.amount || lease?.rent;
  return (
    <FormDialog open={open} onClose={onClose} title={`Rent from ${lease?.tenant_name || ""}`} note={month ? `For ${fmtMonth(period)}.` : lease?.arrears > 0 ? `${inr(lease.arrears)} is late. The oldest months are paid first.` : "The oldest months are paid first."} submitLabel="Record the rent"
      initial={{ amount: due ?? "", method: "upi", date: today() }} fields={[{ name: "amount", label: "Amount received", type: "money", required: true, min: 1 }, { name: "date", label: "Received on", type: "date", required: true, max: today() }, { name: "method", label: "How", type: "select", required: true, options: how(lease?.deposit_held) }, { name: "reference", label: "Reference", placeholder: "UPI or cheque number", max: 80 }]}
      onSubmit={async (v, once) => { const r = await post(`/leases/${lease.id}/rent`, { ...v, period: period || null, idempotency_key: once }); act(async () => r, receiptText); await onDone(r); }}>
      {(v) => v.method === "deposit" && <p className="text-sm text-slate-600">It is taken from the {inr(lease.deposit_held)} we hold.</p>}
    </FormDialog>
  );
}

export function PayBill({ bill, held = 0, open, onClose, onDone }) {
  const direct = bill?.mode === "direct";
  return (
    <FormDialog open={open} onClose={onClose} title={direct ? `Paid to the provider: ${bill?.label}` : `Payment for ${bill?.label || ""}`} note={bill && `${bill.tenant_name || ""} owes ${inr(bill.balance)}.`} submitLabel="Record the payment"
      initial={{ amount: bill?.balance ?? "", method: "upi", date: today() }} fields={[{ name: "amount", label: "Amount", type: "money", required: true, min: 0.01, max: bill?.balance }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }, { name: "method", label: "How", type: "select", required: true, options: how(direct ? 0 : held) }, { name: "reference", label: "Reference", max: 80 }]}
      onSubmit={async (v, once) => { const r = await post(`/charges/${bill.id}/pay`, { ...v, idempotency_key: once }); act(async () => r, (x) => (x.receipt_no ? `Recorded. Receipt ${x.receipt_no}` : "Recorded")); await onDone(r); }} />
  );
}

/** A payment the tenant told us about in their portal: check the bank, then confirm what arrived. */
export function ConfirmNotice({ notice, open, onClose, onDone }) {
  return (
    <FormDialog open={open} onClose={onClose} title="Is the money there?" note={notice && `${notice.tenant_name} says: ${inr(notice.amount)} for ${notice.label || "rent"}${notice.reference ? `, reference ${notice.reference}` : ""}. Look in the bank account first, and correct what is different.`} submitLabel="Yes, record it"
      initial={{ amount: notice?.amount ?? "", date: notice?.date || today() }} fields={[{ name: "amount", label: "Amount that arrived", type: "money", required: true, min: 0.01 }, { name: "date", label: "Arrived on", type: "date", required: true, max: today() }]}
      onSubmit={async (v, once) => { const r = await post(`/payment-notices/${notice.id}/confirm`, v, { once }); act(async () => r, (x) => `Recorded. Receipt ${x.receipt_no}`); await onDone(); }} />
  );
}
export function NoticeButtons({ n, onConfirm, onDone }) {
  const { ask } = useDialog();
  const no = async () => { const reason = await ask({ title: "The money is not there?", body: "The tenant is told, with your words.", label: "What should they know?", type: "textarea", initial: "We could not find this payment in our account. Please check the reference and send it again.", okLabel: "Tell them", min: 3 }); if (reason && await act(() => post(`/payment-notices/${n.id}/reject`, { reason }), "The tenant was told")) onDone(); };
  return <div className="flex flex-wrap gap-2"><button type="button" className="btn-dark btn-sm" onClick={() => onConfirm(n)} data-testid={`confirm-notice-${n.id}`}>It arrived</button><Do className="btn-line btn-sm" onClick={no}>It is not there</Do></div>;
}

export const BILLS = options([["electricity", "Electricity (EB)"], ["water", "Water"], ["maintenance", "Maintenance or association"], ["gas", "Gas"], ["internet", "Internet or DTH"], ["parking", "Parking"], ["cleaning", "Cleaning"], ["property_tax", "Property tax share"], ["repair", "Repair to be paid by the tenant"], ["other", "Other"]]);
const METERED = ["electricity", "water", "gas"];
const OURS = ["cleaning"];

/** last(kind): the newest bill of that kind on this lease, to start from its reading, rate and consumer number. */
export function AddBill({ lease, last, open, onClose, onDone }) {
  const before = (kind) => { const c = last(kind); return { reading_prev: c?.reading_curr ?? "", reading_curr: "", rate: c?.rate ?? "", fixed: c?.fixed || "", consumer_no: c?.consumer_no || "", payee: OURS.includes(kind) ? "company" : "owner" }; };
  const metered = (v) => METERED.includes(v.kind);
  const units = (v) => (metered(v) && v.reading_curr !== "" && v.reading_curr != null && v.reading_prev !== "" && v.reading_prev != null ? round(Number(v.reading_curr) - Number(v.reading_prev)) : null);
  return (
    <FormDialog open={open} onClose={onClose} title="Add a bill" wide note={lease && `For ${lease.tenant_name}. They see it in their portal and are told.`} initial={{ kind: "electricity", period: addMonths(thisMonth(), -1), period_to: "", due_date: today(), mode: "collect", ...before("electricity") }} onValues={(v, name) => (name === "kind" ? before(v.kind) : null)}
      fields={[{ name: "kind", label: "What for", type: "select", required: true, options: BILLS }, { name: "due_date", label: "Tenant pays by", type: "date", required: true }, { name: "period", label: "From month", type: "month", required: true }, { name: "period_to", label: "To month", type: "month", hint: "For a bill over two months" },
        { name: "reading_prev", label: "Reading before", type: "number", min: 0, when: metered }, { name: "reading_curr", label: "Reading now", type: "number", min: 0, when: metered }, { name: "rate", label: "Rate for a unit", type: "money", min: 0, when: metered }, { name: "fixed", label: "Fixed charges", type: "money", min: 0, when: metered },
        { name: "amount", label: "Amount of the bill", type: "money", min: 0.01, when: (v) => units(v) == null, hint: (v) => (metered(v) ? "Or type the readings instead" : "") }, { name: "consumer_no", label: "Consumer number", max: 40, when: metered }, { name: "mode", label: "The tenant pays", type: "select", required: true, options: options([["collect", "Us"], ["direct", "The provider (EB office and so on)"]]) }, { name: "payee", label: "The money is for", type: "select", required: true, when: (v) => v.mode === "collect", options: options([["owner", "The owner (goes into their statement)"], ["company", "Us (our own service)"]]) }, { name: "label", label: "Name on the bill", max: 80, hint: "Blank: made from the above" }, { name: "notes", label: "Note for the tenant", max: 500 }]}
      onSubmit={async (v, once) => { await post(`/leases/${lease.id}/charges`, { ...v, fixed: v.fixed || 0 }, { once }); await onDone(); }}>
      {(v) => { const u = units(v); return u != null && v.rate ? <p className={`rounded-sm p-3 text-sm ${u < 0 ? "bg-red-50 text-red-900" : "bg-slate-50"}`} data-testid="bill-preview">{u < 0 ? "The reading now is lower than before." : <>{u} units × {inr(v.rate)}{v.fixed ? ` + ${inr(v.fixed)}` : ""} = <b>{inr(u * Number(v.rate) + Number(v.fixed || 0))}</b></>}</p> : null; }}
    </FormDialog>
  );
}

export const reminder = (l) => waLink(l.tenant_phone, `Hello ${l.tenant_name}, a reminder about ${l.property_title}: ${inr(l.arrears)} rent is still open${l.oldest_period ? ` (since ${fmtMonth(l.oldest_period)})` : ""}. Please pay it, or tell us when it will come. Sellandiamman Estates`);
