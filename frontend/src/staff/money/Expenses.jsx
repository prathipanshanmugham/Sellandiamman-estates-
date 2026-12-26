import { post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog } from "../../shared/form";
import { fmtDate, inr, label, options, today } from "../../shared/format";
import { useListPage, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, DataTable, DateRange, Filters, Kpi, Kpis, PageHeader, Pick, SearchBox } from "../../shared/view";
import { More } from "../../shared/ui/more";

const USUAL = ["marketing", "office_rent", "salaries", "travel", "utilities", "software", "maintenance", "professional_fees", "other"];

export default function Expenses() {
  const { can } = useAuth();
  const { ask } = useDialog();
  const branches = useShared("/branches", []);
  const { f, set, list } = useListPage("/expenses", { q: "", category: "", frm: "", to: "", new: "" }, { ui: ["new"] });
  const w = can("finance", "w");
  const kinds = [...new Set([...USUAL, ...(list.extra.categories || [])])];
  const back = async (e) => { const reason = await ask({ title: `Take back ${inr(e.amount + (e.gst_amount || 0))}?`, body: `${e.description}. The entry stays on record, with an opposite one beside it.`, label: "Why", okLabel: "Take it back", tone: "danger", min: 3 }); if (reason && await act(() => post(`/expenses/${e.id}/reverse`, { reason }), (r) => (r.approval_required ? "Sent to a director for approval" : "Taken back"))) list.reload(); };
  return (
    <div>
      <PageHeader title="Expenses">{w && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-expense-btn">Record an expense</button>}</PageHeader>
      <Kpis cols="grid-cols-2"><Kpi title="In this list" value={inr(list.extra.amount)} hint="Without GST" /><Kpi title="GST paid" value={inr(list.extra.gst)} /></Kpis>
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="What, who or bill number" /><Pick all="Every kind" value={f.category} onChange={(category) => set({ category })} options={options(kinds)} /><DateRange frm={f.frm} to={f.to} onChange={set} /></Filters>
      <DataTable list={list} testid="expenses-table" empty="No expenses here." columns={[
        { key: "date", label: "Date", m: "top", render: (e) => fmtDate(e.date) }, { key: "description", label: "What", m: "title", render: (e) => <span className={e.reversed ? "text-slate-500 line-through" : ""}>{e.description}</span> }, { key: "category", label: "Kind", render: (e) => label(e.category) }, { key: "vendor", label: "Paid to", render: (e) => <>{e.vendor || "-"}{e.bill_ref && <span className="block text-xs text-slate-500">Bill {e.bill_ref}</span>}</> },
        { key: "paid_from", label: "Whose money", render: (e) => (e.paid_from === "owner_funds" ? "The owner's" : "Ours") }, { key: "amount", label: "Amount", right: true, render: (e) => <>{inr(e.amount + (e.gst_amount || 0))}{e.gst_amount > 0 && <span className="block text-xs text-slate-500">with {inr(e.gst_amount)} GST</span>}</> },
        { key: "do", label: "", m: "badge", render: (e) => (e.reversed ? <Badge v="taken_back" tone="grey" /> : w && <More name="" items={[["Take it back", () => back(e), { danger: true }]]} />) }]} />
      <FormDialog open={!!f.new} onClose={() => set({ new: "", page: f.page })} title="Record an expense" initial={{ date: today(), paid_from: "company", category: "" }} fields={[{ name: "description", label: "What was paid", required: true, full: true, max: 300 }, { name: "amount", label: "Amount without GST", type: "money", required: true, min: 0.01 }, { name: "gst_amount", label: "GST on the bill", type: "money", min: 0 }, { name: "category", label: "Kind", type: "select", required: true, options: options(kinds) }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }, { name: "vendor", label: "Paid to", max: 120 }, { name: "bill_ref", label: "Bill number", max: 80 },
        { name: "paid_from", label: "Whose money", type: "select", required: true, full: true, options: options([["company", "Ours"], ["owner_funds", "The owner's, from what we hold for them"]]) }, { name: "owner_id", label: "Which owner", type: "find", kind: "owner", required: true, when: (v) => v.paid_from === "owner_funds" }, { name: "property_id", label: "For a property", type: "find", kind: "property" }, branches.length > 1 && { name: "branch_id", label: "Branch", type: "select", empty: "The property's, or yours", options: branches.map((b) => [b.id, b.name]) }].filter(Boolean)} onSubmit={async (v, once) => { await post("/expenses", { ...v, gst_amount: v.gst_amount || 0 }, { once }); list.reload(); }}>{(v) => v.paid_from === "owner_funds" && <p className="text-sm text-slate-600">It is taken off the owner&apos;s next statement.</p>}</FormDialog>
    </div>
  );
}
