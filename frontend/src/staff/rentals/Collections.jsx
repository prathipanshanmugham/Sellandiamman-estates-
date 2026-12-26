import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { fmtDate, fmtMonth, inr, options, payMethod } from "../../shared/format";
import { useWindow } from "../../shared/form";
import { useFilters, useListPage, usePaged } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Filters, PageHeader, Pick, SearchBox, Tabs } from "../../shared/view";
import { useCounts } from "../Layout";
import { BILLS, ConfirmNotice, NoticeButtons, PayBill, RecordRent, reminder } from "./money";

function Notices({ done, may }) {
  const { f, set, list } = useListPage("/payment-notices", { tab: "", notice: "", status: "pending" }, { ui: ["tab", "notice"] });
  const win = useWindow();
  const row = f.notice && list.rows.find((n) => n.id === f.notice);
  useEffect(() => { if (row?.status === "pending" && may) { win.open("confirm", row); set({ notice: "" }); } }, [row]); // eslint-disable-line react-hooks/exhaustive-deps
  const again = () => { list.reload(); done(); };
  return (
    <>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="notice-status" items={[["pending", "To check"], ["confirmed", "Arrived"], ["rejected", "Not found"]]} />
      <DataTable list={list} testid="notices-table" empty={f.status === "pending" ? "Nothing to check. Payments that tenants report show here." : "Nothing here."} columns={[
        { key: "date", label: "Paid on", m: "top", render: (n) => fmtDate(n.date) }, { key: "tenant_name", label: "Tenant", m: "title", render: (n) => <Link className="hover:underline" to={`/erp/leases/${n.lease_id}`}>{n.tenant_name}</Link> }, { key: "amount", label: "Amount", right: true, render: (n) => inr(n.confirmed_amount ?? n.amount) },
        { key: "label", label: "For", render: (n) => <>{n.label}<span className="block text-xs text-slate-500">{n.property_title}</span></> }, { key: "method", label: "How", render: (n) => <>{payMethod(n.method)}{n.reference && <span className="block break-all text-xs text-slate-500">{n.reference}</span>}</> }, more(f.status),
        { key: "do", label: "", render: (n) => (n.status === "pending" ? may && <NoticeButtons n={n} onConfirm={(x) => win.open("confirm", x)} onDone={again} /> : n.receipt_no ? `Receipt ${n.receipt_no}` : n.reason || "") }]} />
      <ConfirmNotice {...win.is("confirm")} notice={win.data} onDone={again} />
    </>
  );
}
const more = (status) => (status === "pending" ? { key: "note", label: "They wrote", m: "wide", render: (n) => n.note || "-" } : { key: "handled_by", label: "Handled by", render: (n) => `${n.handled_by || "-"}, ${fmtDate(n.handled_at)}` });

function Rent({ done, may }) {
  const { f, set, list } = useListPage("/leases", { tab: "", status: "arrears", q: "", sort: "arrears" }, { ui: ["tab"], every: { status: "active" } });
  const win = useWindow();
  const n = list.extra.counts || {};
  const late = f.status === "arrears";
  return (
    <>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="rent-status" items={[["arrears", "Late", n.arrears], ["active", "All running leases", n.active]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Tenant, mobile, home or lease" className="sm:!w-80" />{!late && <Pick name="Order" value={f.sort} onChange={(sort) => set({ sort })} options={options([["arrears", "Oldest rent first"], ["tenant", "Tenant"]])} />}</Filters>
      {late && list.extra.arrears > 0 && <p className="mb-3 text-sm text-slate-700">Late rent in this list: <b className="tabular">{inr(list.extra.arrears)}</b></p>}
      <DataTable list={list} testid="rent-table" empty={late ? "No rent is late. Very good." : "No leases here."} columns={[
        { key: "code", label: "Lease", m: "top" }, { key: "tenant_name", label: "Tenant", m: "title", render: (l) => <Link className="hover:underline" to={`/erp/leases/${l.id}`}>{l.tenant_name}</Link> }, { key: "property_title", label: "Home or shop", m: "wide", render: (l) => l.property_title },
        { key: "arrears", label: "Late", right: true, render: (l) => (l.arrears > 0 ? <span className="font-semibold text-red-700">{inr(l.arrears)}</span> : "-") }, { key: "since", label: "Since", render: (l) => (l.arrears > 0 ? `${fmtMonth(l.oldest_period)}${l.months_late > 1 ? `, ${l.months_late} months` : ""}` : "-") }, { key: "next", label: "Next", render: (l) => (l.next_due ? `${inr(l.next_due.amount)} on ${fmtDate(l.next_due.due_date)}` : "-") },
        { key: "do", label: "", render: (l) => <div className="flex flex-wrap gap-2">{may && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("rent", l)} data-testid={`record-rent-${l.code}`}>Record rent</button>}{l.arrears > 0 && l.tenant_phone && <a className="btn-line btn-sm" href={reminder(l)} target="_blank" rel="noopener noreferrer">Remind</a>}</div> }]} />
      <RecordRent {...win.is("rent")} lease={win.data} onDone={() => { list.reload(); done(); }} />
    </>
  );
}

function Bills({ done, may }) {
  const { f, set, list } = useListPage("/charges", { tab: "", status: "open", kind: "", q: "" }, { ui: ["tab"], every: { status: "" } });
  const win = useWindow();
  return (
    <>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="bill-status" items={[["open", "To be paid"], ["overdue", "Late"], ["paid", "Paid"], ["waived", "Let off"], ["", "All"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Tenant, home, bill or consumer no." className="sm:!w-80" /><Pick all="Every kind" value={f.kind} onChange={(kind) => set({ kind })} options={BILLS} /></Filters>
      {list.extra.balance > 0 && <p className="mb-3 text-sm text-slate-700">Still to come from these bills: <b className="tabular">{inr(list.extra.balance)}</b></p>}
      <DataTable list={list} testid="bills-table" empty="No bills here. Add one on the lease." columns={[
        { key: "code", label: "Bill", m: "top" }, { key: "label", label: "What for", m: "title", render: (c) => c.label }, { key: "tenant_name", label: "Tenant", render: (c) => <Link className="hover:underline" to={`/erp/leases/${c.lease_id}`}>{c.tenant_name}</Link> }, { key: "property_title", label: "Home or shop", render: (c) => c.property_title },
        { key: "balance", label: "To pay", right: true, render: (c) => <>{inr(c.balance || (c.status === "paid" ? c.amount : 0))}{c.paid > 0 && c.balance > 0 && <span className="block text-xs text-slate-500">of {inr(c.amount)}</span>}</> }, { key: "due_date", label: "By", render: (c) => <span className={c.overdue ? "font-medium text-red-700" : ""}>{fmtDate(c.due_date)}</span> }, { key: "status", label: "Status", m: "badge", render: (c) => <Badge v={c.overdue ? "late" : c.status} text={c.status === "waived" ? "Let off" : undefined} /> },
        { key: "do", label: "", render: (c) => may && c.balance > 0 && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("pay", c)} data-testid={`pay-${c.code}`}>{c.mode === "direct" ? "Paid to the provider" : "Record payment"}</button> }]} />
      <PayBill {...win.is("pay")} bill={win.data} onDone={() => { list.reload(); done(); }} />
    </>
  );
}

export default function Collections() {
  const { can } = useAuth();
  const { counts, refresh } = useCounts();
  const may = can("leases", "w") || can("finance", "w");
  const [f, set] = useFilters({ tab: "" });
  const [first] = useState(counts.payments_to_check ? "check" : "rent");
  const tab = f.tab || first;
  const waiting = usePaged("/payment-notices", { status: "pending", limit: 1 });
  const open = (t) => set({ tab: t, status: "", q: "", kind: "", sort: "", notice: "" });
  const props = { done: () => { refresh(); waiting.reload(); }, may };
  return (
    <div data-testid="collections-page">
      <PageHeader title="Rent & bills due" />
      <Tabs value={tab} onChange={open} items={[["check", "Payments to check", waiting.total], ["rent", "Rent", counts.rent_late], ["bills", "Bills"]]} />
      {tab === "check" ? <Notices {...props} /> : tab === "bills" ? <Bills {...props} /> : <Rent {...props} />}
    </div>
  );
}
