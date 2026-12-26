import { useEffect } from "react";
import { Link } from "react-router-dom";
import { FileDown, Plus, Trash2 } from "lucide-react";
import { openFile, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { Fields, FormDialog, FormError, useForm, useWindow } from "../../shared/form";
import { fmtDate, inr, options, payMethod, payOptions, phoneText, today } from "../../shared/format";
import { waLink } from "../../shared/links";
import { useGet, useListPage, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, DateRange, Facts, Filters, Kpi, Kpis, Line, Load, Modal, More, PageHeader, Pick, SearchBox } from "../../shared/view";
import { useCounts } from "../Layout";

export const TYPES = options([["brokerage", "Commission"], ["management", "Property management"], ["shortstay", "Short stays"], ["marketing", "Marketing"], ["other", "Other"]]);
const typeName = (t) => TYPES.find((x) => x.value === t)?.label || t;
const STATE = { issued: ["blue", "To be paid"], partially_paid: ["amber", "Partly paid"], paid: ["green", "Paid"], credited: ["grey", "Credited"] };
const InvoiceBadge = ({ i, testid }) => <Badge v={i.status} tone={i.overdue ? "red" : STATE[i.status]?.[0]} text={i.overdue ? "Late" : STATE[i.status]?.[1]} testid={testid} />;
const round = (n) => Math.round(n * 100) / 100;

function Invoice({ id, onClose, onChange }) {
  const { can } = useAuth();
  const { ask } = useDialog();
  const g = useGet(`/invoices/${id}`);
  const win = useWindow();
  const w = can("finance", "w");
  const again = async () => { await g.reload(); onChange(); };
  const back = async (p) => { const reason = await ask({ title: `Take back ${inr(p.amount)}?`, body: "For a cheque that bounced or a wrong entry. The invoice is open again.", label: "Why", okLabel: "Take it back", tone: "danger", min: 3 }); if (reason && await act(() => post(`/payments/${p.id}/reverse`, { reason }), (r) => (r.approval_required ? "Sent to a director for approval" : "Taken back"))) again(); };
  return (
    <Modal open onClose={onClose} title={g.data ? `Invoice ${g.data.number}` : "Invoice"} note={g.data?.customer_name} wide>
      <Load of={g} what="This invoice" compact>{(i) => (
        <div className="space-y-5" data-testid="invoice-detail">
          <div className="flex flex-wrap items-center gap-2"><InvoiceBadge i={i} testid="invoice-status" /><span className="ml-auto flex flex-wrap gap-2">
            {w && i.balance > 0 && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("pay")} data-testid="record-payment-btn">Record payment</button>}
            <button type="button" className="btn-line btn-sm" onClick={() => openFile(`/invoices/${id}/pdf`, null, `Invoice ${i.number}`)} data-testid="invoice-pdf-btn"><FileDown size={14} />PDF</button>
            {i.customer_phone && i.balance > 0 && <a className="btn-line btn-sm" target="_blank" rel="noopener noreferrer" href={waLink(i.customer_phone, `Hello ${i.customer_name}, a reminder: invoice ${i.number} of ${fmtDate(i.issue_date)}, ${inr(i.balance)}, was due on ${fmtDate(i.due_date)}. Sellandiamman Estates`)}>Remind</a>}
            <More small items={[w && i.total - i.credited > 0 && ["Credit note or refund", () => win.open("credit"), { testid: "credit-note-btn" }]]} /></span></div>
          <Facts items={[["For", typeName(i.type)], ["Date", fmtDate(i.issue_date)], ["To be paid by", <span key="d" className={i.overdue ? "font-medium text-red-700" : ""}>{fmtDate(i.due_date)}</span>], i.customer_phone && ["Mobile", phoneText(i.customer_phone)], i.customer_gstin && ["GSTIN", i.customer_gstin], i.deal_id && can("deals") && ["From", <Link key="l" className="underline" to={`/erp/deals/${i.deal_id}`}>The deal</Link>]]} />
          <dl className="rounded-sm border border-slate-200 px-3 py-2 text-sm">{i.lines.map((l, n) => <div key={n} className="flex justify-between gap-3 py-1"><dt className="min-w-0">{l.description}{l.qty !== 1 && <span className="text-slate-500"> ({l.qty} × {inr(l.rate)})</span>}</dt><dd className="tabular">{inr(l.amount)}</dd></div>)}
            {i.tax > 0 && <div className="flex justify-between gap-3 border-t border-slate-100 py-1 text-slate-600"><dt>GST {i.tax_rate}%</dt><dd className="tabular">{inr(i.tax)}</dd></div>}<div className="flex justify-between gap-3 border-t border-slate-200 py-1 font-semibold"><dt>Total</dt><dd className="tabular">{inr(i.total)}</dd></div>
            {i.paid > 0 && <div className="flex justify-between gap-3 py-1 text-slate-600"><dt>Paid</dt><dd className="tabular">− {inr(i.paid)}</dd></div>}{i.credited > 0 && <div className="flex justify-between gap-3 py-1 text-slate-600"><dt>Credited</dt><dd className="tabular">− {inr(i.credited)}</dd></div>}
            {(i.paid > 0 || i.credited > 0) && <div className="flex justify-between gap-3 border-t border-slate-200 py-1 font-semibold"><dt>Still to pay</dt><dd className="tabular" data-testid="invoice-balance">{inr(i.balance)}</dd></div>}</dl>
          {i.notes && <p className="whitespace-pre-line text-sm text-slate-700">{i.notes}</p>}
          {(i.payments.length > 0 || i.credit_notes.length > 0) && <div>{i.payments.map((p) => <Line key={p.id} title={<span className={p.reversed ? "text-slate-500 line-through" : ""}>{inr(p.amount)}, {payMethod(p.method)}</span>} sub={`${p.receipt_no} · ${fmtDate(p.date)}${p.reference ? ` · ${p.reference}` : ""}${p.reversed ? " · taken back" : ""}`} right={!p.reversed && <span className="flex gap-1"><button type="button" className="btn-line btn-sm" onClick={() => openFile(`/payments/${p.id}/receipt.pdf`, null, `Receipt ${p.receipt_no}`)}>Receipt</button>{w && <More name="" items={[["Take it back", () => back(p), { danger: true }]]} />}</span>} />)}
            {i.credit_notes.map((c) => <Line key={c.id} title={`${c.refund ? "Given back" : "Credit note"}: ${inr(c.amount)}`} sub={`${c.number} · ${fmtDate(c.created_at)} · ${c.reason}`} />)}</div>}
          <FormDialog {...win.is("pay")} title="Record a payment" note={`${i.customer_name} owes ${inr(i.balance)}.`} initial={{ amount: i.balance, method: "bank_transfer", date: today() }} fields={[{ name: "amount", label: "Amount", type: "money", required: true, min: 0.01, max: i.balance }, { name: "date", label: "Received on", type: "date", required: true, max: today() }, { name: "method", label: "How", type: "select", required: true, options: payOptions("card") }, { name: "reference", label: "Reference", max: 100 }]} onSubmit={async (v, once) => { const r = await post(`/invoices/${id}/payments`, { ...v, idempotency_key: once }); act(async () => r, (x) => `Recorded. Receipt ${x.receipt_no || ""}`); await again(); }} />
          <FormDialog {...win.is("credit")} title="Credit note or refund" note="For an amount the customer does not have to pay, or gets back." submitLabel="Make it" initial={{ refund: false }} fields={[{ name: "amount", label: "Amount", type: "money", required: true, min: 0.01, max: round(i.total - i.credited) }, { name: "reason", label: "Why", required: true, min: 3, full: true }, i.paid > 0 && { name: "refund", label: "Money already paid is given back", type: "checkbox" }].filter(Boolean)} onSubmit={async (v, once) => { const r = await post(`/invoices/${id}/credit-note`, { ...v, refund: !!v.refund }, { once }); act(async () => r, r.approval_required ? "Sent to a director for approval" : "Credit note made"); await again(); }} />
        </div>)}</Load>
    </Modal>
  );
}

function NewInvoice({ onClose, onDone }) {
  const branches = useShared("/branches", []);
  const { confirm } = useDialog();
  const f = useForm({ type: "management", customer_id: null, customer_name: "", customer_phone: "", customer_gstin: "", branch_id: "", notes: "", lines: [{ description: "", qty: 1, rate: "" }] });
  const v = f.values;
  const sum = v.lines.reduce((t, l) => t + (Number(l.qty) || 0) * (Number(l.rate) || 0), 0);
  const line = (i, change) => f.set("lines", v.lines.map((l, j) => (j === i ? { ...l, ...change } : l)));
  const set = (k, x, r) => f.setValues((s) => ({ ...s, [k]: x, ...(k === "customer_id" && r ? { customer_name: r.organization || r.name, customer_phone: r.phone || "", customer_gstin: r.gstin || "" } : {}) }));
  const close = async () => { if (!f.busy && (!f.changed || await confirm({ title: "Close without saving?", body: "What you typed will be lost.", okLabel: "Close", cancelLabel: "Keep editing", tone: "danger" }))) onClose(); };
  const save = async (e) => { e.preventDefault(); const r = await f.send((once) => post("/invoices", { ...v, customer_phone: v.customer_phone || null, customer_gstin: v.customer_gstin || null, branch_id: v.branch_id || null, notes: v.notes || null, lines: v.lines.map((l) => ({ description: l.description.trim(), qty: Number(l.qty) || 1, rate: Number(l.rate) || 0 })) }, { once })); if (r) { act(async () => r, `Invoice ${r.number} made`); onDone(r); } };
  return (
    <Modal open onClose={close} title="New invoice" note="For a closed deal, make it on the deal: it is filled in there." wide>
      <form onSubmit={save} className="space-y-4" data-testid="form-dialog">
        <Fields values={v} set={set} fields={[{ name: "type", label: "What for", type: "select", required: true, options: TYPES }, { name: "customer_id", label: "Customer we know", type: "find", kind: "customer", hint: "Or type the name below" }, { name: "customer_name", label: "Name on the invoice", required: true, max: 150 }, { name: "customer_phone", label: "Mobile", type: "tel" }, { name: "customer_gstin", label: "Their GSTIN", max: 15 }, branches.length > 1 && { name: "branch_id", label: "Branch", type: "select", empty: "Yours", options: branches.map((b) => [b.id, b.name]) }].filter(Boolean)} />
        <div><p className="lbl">Lines</p><div className="space-y-2">{v.lines.map((l, i) => (
          <div key={i} className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] gap-2 rounded-sm bg-slate-50 p-2 sm:grid-cols-[minmax(0,1fr)_5rem_9rem_auto]"><input className="inp col-span-3 sm:col-span-1" required minLength={2} placeholder="Management fee, November" value={l.description} onChange={(e) => line(i, { description: e.target.value })} aria-label="What" data-testid={i ? undefined : "field-description"} /><input type="number" step="any" min="0.01" required className="inp" value={l.qty} onChange={(e) => line(i, { qty: e.target.value })} aria-label="How many" /><input type="number" step="any" min="0" required className="inp" placeholder="₹ each" value={l.rate} onChange={(e) => line(i, { rate: e.target.value })} aria-label="Price each" data-testid={i ? undefined : "field-rate"} />
            <button type="button" className="p-2 text-slate-500 hover:text-red-700 disabled:opacity-30" disabled={v.lines.length === 1} onClick={() => f.set("lines", v.lines.filter((_, j) => j !== i))} aria-label="Remove this line"><Trash2 size={15} /></button></div>))}</div>
          <button type="button" className="btn-line btn-sm mt-2" onClick={() => f.set("lines", [...v.lines, { description: "", qty: 1, rate: "" }])}><Plus size={14} />Another line</button></div>
        <Fields values={v} set={set} fields={[{ name: "notes", label: "Note on the invoice", type: "textarea", rows: 2, max: 2000 }]} />
        <p className="text-sm">Together <b className="tabular">{inr(sum)}</b>. GST is added when it is switched on in Settings.</p><FormError error={f.error} />
        <div className="grid grid-cols-2 gap-2 border-t border-slate-100 pt-4 sm:flex sm:justify-end"><button type="button" className="btn-line" onClick={close}>Cancel</button><button className="btn-dark" disabled={f.busy || !(sum > 0)} data-testid="form-submit-btn">{f.busy ? "Saving…" : "Make the invoice"}</button></div>
      </form>
    </Modal>
  );
}

export default function Invoices() {
  const { can } = useAuth();
  const { refresh } = useCounts();
  const { f, set, list } = useListPage("/invoices", { status: "open", type: "", q: "", frm: "", to: "", open: "", new: "", tab: "" }, { ui: ["open", "new", "tab"] });
  const again = () => { list.reload(); refresh(); };
  useEffect(() => { if (f.tab) set({ tab: "" }); }, [f.tab, set]); // old links named a tab
  return (
    <div>
      <PageHeader title="Invoices" sub="What customers owe us for our own work.">{can("finance", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-invoice-btn">New invoice</button>}</PageHeader>
      <Kpis cols="grid-cols-2"><Kpi title="Still to come" value={inr(list.extra.owed)} /><Kpi title="Of that, late" tone={list.extra.overdue > 0 ? "red" : undefined} value={inr(list.extra.overdue)} /></Kpis>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="invoice-status-filter" items={[["open", "To be paid"], ["overdue", "Late"], ["paid", "Paid"], ["credited", "Credited"], ["all", "All"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Customer, mobile or number" /><Pick all="For anything" value={f.type} onChange={(type) => set({ type })} options={TYPES} /><DateRange frm={f.frm} to={f.to} onChange={set} /></Filters>
      <DataTable list={list} testid="invoices-table" onRow={(i) => set({ open: i.id, page: f.page })} empty="No invoices here." columns={[
        { key: "number", label: "Number", m: "top" }, { key: "customer_name", label: "Customer", m: "title", render: (i) => i.customer_name }, { key: "type", label: "For", render: (i) => typeName(i.type) }, { key: "issue_date", label: "Date", render: (i) => fmtDate(i.issue_date) }, { key: "due_date", label: "By", render: (i) => <span className={i.overdue ? "font-medium text-red-700" : ""}>{fmtDate(i.due_date)}</span> },
        { key: "total", label: "Total", right: true, render: (i) => inr(i.total) }, { key: "balance", label: "To pay", right: true, render: (i) => inr(i.balance) }, { key: "status", label: "Status", m: "badge", render: (i) => <InvoiceBadge i={i} /> }]} />
      {f.open && <Invoice id={f.open} onClose={() => set({ open: "", page: f.page })} onChange={again} />}
      {f.new && <NewInvoice onClose={() => set({ new: "", page: f.page })} onDone={(r) => { set({ new: "", open: r.id }); again(); }} />}
    </div>
  );
}
