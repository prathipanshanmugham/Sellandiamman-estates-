import { useState } from "react";
import { Link } from "react-router-dom";
import { post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { addMonths, fmtDate, fmtMonth, inr, options, plural, thisMonth, today } from "../../shared/format";
import { useFilters, useGet, useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { DataTable, Do, Filters, Kpi, Kpis, Load, Modal, PageHeader, Pick, SearchBox, Tabs } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { useCounts } from "../Layout";
import { PayoutBadge } from "../../shared/statement";
import { OwnerStatement } from "../parts/Statement";

const MonthBox = ({ value, onChange }) => <input type="month" className="inp sm:!w-auto" value={value} max={thisMonth()} onChange={(e) => e.target.value && onChange(e.target.value)} aria-label="Month" data-testid="statements-month" />;

/** Closing a month: every owner with money or costs waiting, one press for all, or one by one. */
function ToSettle({ month, setMonth, onDone, may }) {
  const { confirm, notice } = useDialog();
  const g = useGet("/owner-statements/waiting", { month });
  const [off, setOff] = useState([]);
  const [seen, setSeen] = useState(null);
  const rows = g.data?.owners || [];
  const chosen = rows.filter((r) => !off.includes(r.id));
  const again = () => { g.reload(); onDone(); };
  const early = month === thisMonth();
  const settle = async () => {
    const pay = chosen.reduce((t, r) => t + Math.max(0, r.net_payable), 0);
    if (!await confirm({ title: `Settle ${fmtMonth(month)} for ${plural(chosen.length, "owner")}?`, body: `${inr(pay)} is then waiting to be paid out, and our fees are booked as income.${early ? "\n\nThe month is not over yet. Money that comes later goes into the next statement." : ""}`, okLabel: "Settle" })) return;
    const r = await act(() => post("/owner-statements/settle", { month, owner_ids: chosen.map((x) => x.id) }));
    if (!r) return;
    again();
    if (r.failed.length) notice({ title: `${plural(r.settled.length, "statement")} settled, ${r.failed.length} not`, body: r.failed.map((x) => `${rows.find((o) => o.id === x.owner_id)?.name}: ${x.why}`).join("\n") }); else act(async () => true, `${plural(r.settled.length, "statement")} settled`);
  };
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3"><MonthBox value={month} onChange={setMonth} />{rows.length > 0 && may && <Do className="btn-dark" disabled={!chosen.length} onClick={settle} data-testid="settle-all-btn">Settle {plural(chosen.length, "owner")}</Do>}</div>
      <Load of={g}>{(d) => <>
        {rows.length > 0 && <Kpis cols="grid-cols-2 sm:grid-cols-3"><Kpi title="To pay the owners" value={inr(d.net_payable)} /><Kpi title="Our fees" value={inr(d.management_fee)} /><Kpi title="Owners" value={rows.length} /></Kpis>}
        <DataTable rows={rows} testid="waiting-table" empty={`Nothing is waiting up to the end of ${fmtMonth(month)}.`} onRow={setSeen} columns={[
          may && { key: "tick", label: "", m: "top", render: (r) => <label className="tap flex items-center gap-2"><input type="checkbox" className="h-4 w-4" checked={!off.includes(r.id)} onChange={() => setOff((o) => (o.includes(r.id) ? o.filter((x) => x !== r.id) : [...o, r.id]))} aria-label={`Include ${r.name}`} /><span className="lg:hidden">{r.code}</span></label> },
          { key: "name", label: "Owner", m: "title", render: (r) => r.name }, { key: "rent_collected", label: "Rent received", right: true, render: (r) => inr(r.rent_collected) }, { key: "management_fee", label: "Our fee", right: true, render: (r) => inr(r.management_fee) },
          { key: "other", label: "Bills and stays", right: true, render: (r) => inr(r.charges_collected + r.stay_income) }, { key: "costs", label: "Repairs and costs", right: true, render: (r) => inr(r.expenses + r.owner_paid) }, { key: "net_payable", label: "To pay", right: true, render: (r) => <b className={r.net_payable < 0 ? "text-red-700" : ""}>{inr(r.net_payable)}</b> }].filter(Boolean)} />
        <p className="hint">A statement takes everything received and spent up to the end of the month that is not in an earlier statement. Open a line to see it, and to leave something out.</p>
      </>}</Load>
      <Modal open={!!seen} onClose={() => setSeen(null)} title={seen?.name} note={`${fmtMonth(month)}`} wide>{seen && <OwnerStatement ownerId={seen.id} ownerName={seen.name} month={month} onDone={() => { setSeen(null); again(); }} />}</Modal>
    </>
  );
}

function Settled({ status, onDone }) {
  const { can } = useAuth();
  const { ask } = useDialog();
  const { f, set, list } = useListPage("/owner-statements", { tab: "", month: "", q: "", status: "" }, { ui: ["tab", ...(status ? ["status"] : [])], fixed: status ? { status } : undefined });
  const win = useWindow();
  const [seen, setSeen] = useState(null);
  const pays = can("finance", "w");
  const again = () => { list.reload(); onDone(); };
  const undo = async (s) => { const reason = await ask({ title: `Undo ${fmtMonth(s.month)} for ${s.owner_name}?`, body: "Its lines wait again, and the bookings are taken back. Only the owner's latest statement, and only before it is paid.", label: "Why", okLabel: "Undo it", tone: "danger", min: 3 }); if (reason && await act(() => post(`/owner-statements/${s.id}/undo`, { reason }), "Undone")) again(); };
  return (
    <>
      {status && list.extra.to_pay > 0 && <Kpis cols="grid-cols-2"><Kpi title="To be paid out" value={inr(list.extra.to_pay)} testid="to-pay-total" /><Kpi title="Owners" value={list.extra.to_pay_count} /></Kpis>}
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Owner, number or bank reference" className="sm:!w-80" />{!status && <Pick all="Every state" value={f.status} onChange={(x) => set({ status: x })} options={options([["pending_manual_transfer", "To be paid"], ["paid", "Paid"], ["carried_forward", "Carried to the next one"], ["nothing_due", "Nothing to pay"]])} />}<MonthBox value={f.month} onChange={(month) => set({ month })} />{f.month && <button type="button" className="btn-ghost btn-sm" onClick={() => set({ month: "" })}>All months</button>}</Filters>
      <DataTable list={list} testid="statements-table" onRow={setSeen} empty={status ? "Every owner is paid." : "No statements yet."} columns={[
        { key: "code", label: "Number", m: "top" }, { key: "owner_name", label: "Owner", m: "title", render: (s) => s.owner_name }, { key: "month", label: "Month", render: (s) => fmtMonth(s.month) }, { key: "net_payable", label: "Amount", right: true, render: (s) => <b>{inr(s.net_payable)}</b> }, { key: "management_fee", label: "Our fee", right: true, render: (s) => inr(s.management_fee) },
        !status && { key: "payout_reference", label: "Bank reference", render: (s) => s.payout_reference || "-" }, { key: "payout_status", label: "Status", m: "badge", render: (s) => <PayoutBadge s={s} /> },
        { key: "do", label: "", render: (s) => pays && s.payout_status !== "paid" && <div className="flex gap-2">{s.payout_status === "pending_manual_transfer" && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("paid", s)} data-testid={`pay-${s.code}`}>It is paid</button>}<More small items={[["Undo the statement", () => undo(s), { danger: true }]]} /></div> }].filter(Boolean)} />
      <FormDialog {...win.is("paid")} title={`Paid to ${win.data?.owner_name || ""}`} note={win.data && `${inr(win.data.net_payable)} for ${fmtMonth(win.data.month)}. The owner is told.`} submitLabel="Record it" initial={{ date: today() }} fields={[{ name: "reference", label: "Bank reference", required: true, placeholder: "UTR or UPI number", max: 80 }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }]} onSubmit={async (v) => { await post(`/owner-statements/${win.data.id}/mark-paid`, v); again(); }} />
      <Modal open={!!seen} onClose={() => setSeen(null)} title={seen?.owner_name} note={seen && `${fmtMonth(seen.month)} · settled ${fmtDate(seen.created_at)}`} wide>{seen && <><OwnerStatement ownerId={seen.owner_id} ownerName={seen.owner_name} month={seen.month} />{can("owners") && <Link className="tap mt-3 inline-block text-sm underline" to={`/erp/owners/${seen.owner_id}`}>Open the owner</Link>}</>}</Modal>
    </>
  );
}

export default function Statements() {
  const { can } = useAuth();
  const { counts, refresh } = useCounts();
  const [f, set] = useFilters({ tab: "", month: "" });
  const [first] = useState(counts.statements_to_pay && can("finance", "w") ? "to-pay" : "to-settle");
  const tab = f.tab || first;
  return (
    <div data-testid="statements-page">
      <PageHeader title="Owner payouts" sub="Rent and other money we received for owners, less our fee and their costs." />
      <Tabs value={tab} onChange={(t) => set({ tab: t, month: "", status: "", q: "" })} items={[["to-settle", "To settle"], ["to-pay", "To pay", counts.statements_to_pay], ["all", "All statements"]]} />
      {tab === "to-settle" ? <ToSettle key={f.month} month={f.month || addMonths(thisMonth(), -1)} setMonth={(month) => set({ month })} may={can("leases", "w") || can("finance", "w")} onDone={refresh} /> : <Settled key={tab} status={tab === "to-pay" ? "pending_manual_transfer" : ""} onDone={refresh} />}
    </div>
  );
}
