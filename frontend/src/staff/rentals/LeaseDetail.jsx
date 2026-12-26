import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { FileDown } from "lucide-react";
import { del, openFile, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, staffFor, useWindow } from "../../shared/form";
import { addDays, fmtDate, fmtDateTime, fmtMonth, inr, label, nth, options, payMethod, payOptions, phoneText, rentFor, shiftMonths, thisMonth, today } from "../../shared/format";
import { useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, DataTable, Facts, History, Kpi, Kpis, Line, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { useCounts } from "../Layout";
import { AgreementsPanel } from "../parts/Agreements";
import { ContactButtons } from "../../shared/contact";
import { DocsPanel } from "../parts/Documents";
import { LoginsPanel } from "../parts/Logins";
import { LeaseBadge, TYPES } from "./Leases";
import { AddBill, ConfirmNotice, NoticeButtons, PayBill, RecordRent } from "./money";

const HANDOVER = options([["move_in", "Moving in"], ["move_out", "Moving out"], ["inspection", "Inspection"]]);
const round = (n) => Math.round(n * 100) / 100;

export default function LeaseDetail() {
  const { id } = useParams();
  return <Lease key={id} id={id} />;
}

/** The months of the lease. A long lease opens at what matters now: unpaid months, and a few around today. */
function Months({ l, w, may, win }) {
  const [all, setAll] = useState(false);
  const now = thisMonth();
  const near = l.schedule.filter((s) => (s.paid < s.amount && s.due_date < today()) || Math.abs((Number(s.period.slice(0, 4)) - Number(now.slice(0, 4))) * 12 + Number(s.period.slice(5)) - Number(now.slice(5))) <= 2);
  const rows = all || l.schedule.length <= 12 ? l.schedule : near.length ? near : l.schedule.slice(-6);
  const state = (s) => (s.paid >= s.amount ? ["paid", "green", s.amount ? "Paid" : "Nothing to pay"] : s.due_date < today() ? ["late", "red", s.paid ? "Partly paid" : "Late"] : ["later", "grey", s.paid ? "Partly paid" : "To come"]);
  return (
    <Section title="Rent, month by month" testid="rent-schedule" actions={rows.length < l.schedule.length || all ? <button type="button" className="btn-line btn-sm" onClick={() => setAll(!all)}>{all ? "Only what matters now" : `All ${l.schedule.length} months`}</button> : null}>
      <DataTable testid="rent-schedule-table" rows={rows.map((s) => ({ ...s, id: s.period }))} columns={[
        { key: "period", label: "Month", m: "title", render: (s) => fmtMonth(s.period) }, { key: "due_date", label: "Due", m: "top", render: (s) => fmtDate(s.due_date) }, { key: "amount", label: "Rent", right: true, render: (s) => <>{inr(s.amount)}{s.note && <span className="block text-xs text-slate-500">{s.note}</span>}</> }, { key: "paid", label: "Received", right: true, render: (s) => inr(s.paid) },
        { key: "st", label: "", m: "badge", render: (s) => <Badge v={state(s)[0]} tone={state(s)[1]} text={state(s)[2]} /> },
        { key: "do", label: "", render: (s) => (s.paid < s.amount && (may || w) ? <div className="flex flex-wrap gap-2">{may && <button type="button" className="btn-line btn-sm" onClick={() => win.open("rent", s.period)} data-testid={`record-rent-${s.period}`}>Record rent</button>}{w && <button type="button" className="tap px-1 text-xs text-slate-600 underline" onClick={() => win.open("month", s)}>Change</button>}</div> : null) }]} />
    </Section>
  );
}

function Lease({ id }) {
  const { can, user } = useAuth();
  const { ask, confirm } = useDialog();
  const { refresh } = useCounts();
  const g = useGet(`/leases/${id}`);
  const people = useShared("/users/lite", []);
  const win = useWindow();
  const reload = () => { refresh(); return g.reload(); };
  const [years, setYears] = useState(false);
  return (
    <Load of={g} what="This lease" back="/erp/leases">{(l) => {
      const w = can("leases", "w");
      const may = w || can("finance", "w"); // records money
      const running = l.status === "active";
      const waiting = l.payment_notices.filter((n) => n.status === "pending");
      const owed = round(l.deposit - l.deposit_held);
      const back = async (kind, p, what) => {
        const reason = await ask({ title: `Take back ${what}?`, body: "For a cheque that bounced or a wrong entry. The money is owed again, and the books get an opposite entry.", label: "Why", okLabel: "Take it back", tone: "danger", min: 3 });
        if (reason && await act(() => post(`/${kind}/${p.id}/reverse`, { reason }), (r) => (r.approval_required ? "Sent to a director for approval" : "Taken back"))) reload();
      };
      const letOff = async (c) => { const reason = await ask({ title: `Let the tenant off ${c.label}?`, body: `${inr(c.balance)} is no longer owed. The tenant is told.`, label: "Why", okLabel: "Let them off", min: 3 }); if (reason && await act(() => post(`/charges/${c.id}/waive`, { reason }), "Let off")) reload(); };
      const drop = async (c) => { if (await confirm({ title: `Remove ${c.label}?`, body: "Nothing was paid on it yet.", okLabel: "Remove", tone: "danger" }) && await act(() => del(`/charges/${c.id}`), "Removed")) reload(); };
      const payments = years ? l.payments : l.payments.slice(0, 6);
      // rent paid for days after the end: it covers what is still open, the rest goes back
      const covers = Math.min(l.to_refund, round(l.schedule.reduce((sum, s) => sum + Math.max(0, s.amount - s.paid), 0)));
      const returns = round(l.to_refund - covers);
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="lease-detail">
          <PageHeader back={["/erp/leases", "Leases"]} title={l.tenant_name} sub={<span className="flex flex-wrap items-center gap-x-2 gap-y-1"><LeaseBadge l={l} testid="lease-status" />{l.code} · {can("properties") ? <Link className="underline" to={`/erp/properties/${l.property_id}`}>{l.property_title}</Link> : l.property_title}</span>}>
            {may && (l.arrears > 0 || l.next_due) && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("rent")} data-testid="record-rent-btn">Record rent</button>}
            {w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("bill")} data-testid="add-bill-btn">Add a bill</button>}
            <ContactButtons phone={l.tenant_phone} email={l.tenant_email} text={`Hello ${l.tenant_name}, about ${l.property_title}.`} />
            <More items={[may && owed > 0 && ["Deposit received", () => win.open("deposit", "in"), { testid: "deposit-in-btn" }], may && l.deposit_held > 0 && ["Give the deposit back", () => win.open("deposit", "out"), { testid: "deposit-out-btn" }], w && ["Handover or inspection", () => win.open("handover"), { testid: "handover-btn" }], w && ["Edit", () => win.open("edit")], w && running && ["Renew", () => win.open("renew"), { testid: "renew-lease-btn" }],
              can("maintenance", "w") && ["Log a request for them", null, { to: `/erp/tickets?new=1&lease=${id}` }], can("maintenance", "w") && ["Plan a repair", null, { to: `/erp/maintenance?new=1&property=${l.property_id}` }], l.customer_id && can("customers") && ["Customer record", null, { to: `/erp/customers/${l.customer_id}` }], w && running && ["End the lease", () => win.open("end"), { danger: true, testid: "end-lease-btn" }]]} />
          </PageHeader>
          {l.state === "expired" && <p className="flex flex-wrap items-center gap-3 rounded-sm bg-amber-50 p-3 text-sm text-amber-900">This lease ran out on {fmtDate(l.end_date)}. No rent is asked for after that day.{w && <span className="flex gap-2"><button type="button" className="btn-line btn-sm" onClick={() => win.open("renew")}>Renew it</button><button type="button" className="btn-line btn-sm" onClick={() => win.open("end")}>End it</button></span>}</p>}
          {l.to_refund > 0 && <p className="flex flex-wrap items-center gap-3 rounded-sm bg-amber-50 p-3 text-sm text-amber-900" data-testid="rent-too-much">{inr(l.to_refund)} rent was paid for days after the lease ended.{may && <button type="button" className="btn-line btn-sm" onClick={() => win.open("rent-back")} data-testid="rent-back-btn">{returns ? "Give it back" : "Use it for the open rent"}</button>}</p>}
          {waiting.length > 0 && <Section title="The tenant says they paid" testid="lease-notices" className="!border-l-4 !border-l-brand-red">{waiting.map((n) => <div key={n.id} className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 py-2.5 text-sm last:border-0"><p><b className="tabular">{inr(n.amount)}</b> for {n.label}<span className="block text-xs text-slate-500">{fmtDate(n.date)} · {payMethod(n.method)}{n.reference && ` · ${n.reference}`}{n.note && ` · ${n.note}`}</span></p>{may && <NoticeButtons n={n} onConfirm={(x) => win.open("notice", x)} onDone={reload} />}</div>)}</Section>}
          <Kpis>
            <Kpi title="Late rent" tone={l.arrears > 0 ? "red" : undefined} value={<span data-testid="lease-arrears">{inr(l.arrears)}</span>} hint={l.arrears > 0 ? `Since ${fmtMonth(l.oldest_period)}` : l.next_due ? `Next: ${inr(l.next_due.amount)} on ${fmtDate(l.next_due.due_date)}` : "Nothing more to come"} />
            <Kpi title="Bills to pay" value={inr(l.bills_due)} />
            <Kpi title="Deposit we hold" value={<span data-testid="deposit-held">{inr(l.deposit_held)}</span>} hint={owed > 0 && running ? `${inr(owed)} still to come` : !running && l.deposit_held > 0 ? "To be given back" : `Agreed: ${inr(l.deposit)}`} />
            <Kpi title={running ? "Runs until" : "Ended on"} value={<span className="text-lg sm:text-xl">{fmtDate(l.end_date)}</span>} hint={`Since ${fmtDate(l.start_date)}`} />
          </Kpis>
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[1.4fr_1fr]">
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Months l={l} w={w} may={may} win={win} />
              <Section title="Bills" testid="lease-bills" note="EB, water, maintenance and so on." actions={w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("bill")}>Add a bill</button>}>
                {!l.charges.length && <p className="text-sm text-slate-500">No bills yet.</p>}
                <ul className="divide-y divide-slate-100">{l.charges.map((c) => (
                  <li key={c.id} className="py-3 text-sm">
                    <div className="flex items-start justify-between gap-3"><div className="min-w-0"><p className="font-medium text-slate-900">{c.label}</p><p className="mt-0.5 text-xs text-slate-500">{c.code} · by {fmtDate(c.due_date)}{c.units != null && ` · ${c.reading_prev} to ${c.reading_curr}: ${c.units} units × ${inr(c.rate)}${c.fixed ? ` + ${inr(c.fixed)}` : ""}`}{c.consumer_no && ` · consumer ${c.consumer_no}`}{c.mode === "direct" ? " · paid to the provider" : c.payee === "company" ? " · for our service" : ""}</p>{c.notes && <p className="mt-0.5 text-xs text-slate-600">{c.notes}</p>}</div>
                      <div className="shrink-0 text-right"><p className="tabular">{inr(c.amount)}</p><Badge v={c.overdue ? "late" : c.status} text={c.status === "waived" ? "Let off" : undefined} /></div></div>
                    {c.payments.filter((p) => !p.reversed).map((p) => <p key={p.id} className="mt-1 flex flex-wrap items-center gap-x-3 text-xs text-slate-600">{inr(p.amount)} on {fmtDate(p.date)}, {payMethod(p.method)}{p.receipt_no && <button type="button" className="tap underline" onClick={() => openFile(`/charge-payments/${p.id}/receipt.pdf`, null, `Receipt ${p.receipt_no}`)}>Receipt</button>}{may && <button type="button" className="tap text-slate-500 underline" onClick={() => back("charge-payments", p, `${inr(p.amount)} for ${c.label}`)}>Take back</button>}</p>)}
                    {c.balance > 0 && (may || w) && <div className="mt-2 flex flex-wrap gap-2">{may && <button type="button" className="btn-line btn-sm" onClick={() => win.open("pay", c)} data-testid={`pay-${c.code}`}>{c.mode === "direct" ? "It was paid" : "Record payment"}</button>}{w && <More small items={[["Let the tenant off", () => letOff(c)], !c.paid && !c.payments.length && ["Remove it", () => drop(c), { danger: true }]]} />}</div>}
                  </li>))}</ul>
              </Section>
              <Section title="Rent received" testid="rent-payments">
                {!l.payments.length && <p className="text-sm text-slate-500">Nothing yet.</p>}
                {payments.map((p) => <Line key={p.id} title={<span className={p.reversed ? "text-slate-500 line-through" : ""}>{rentFor(p)}: {inr(Math.abs(p.amount))}</span>} sub={`${p.receipt_no} · ${fmtDate(p.date)} · ${payMethod(p.method)}${p.reference ? ` · ${p.reference}` : ""}${p.reversed ? ` · taken back: ${p.reversed_reason || ""}` : ""}`}
                  right={!p.reversed && p.method !== "moved" && <span className="flex items-center gap-1"><button type="button" className="btn-line btn-sm" onClick={() => openFile(`/rent-payments/${p.id}/receipt.pdf`, null, `Receipt ${p.receipt_no}`)} aria-label={`Receipt ${p.receipt_no}`} data-testid={`rent-receipt-${p.receipt_no}`}><FileDown size={14} />Receipt</button>{may && <More name="" items={[["Take it back", () => back("rent-payments", p, p.amount < 0 ? `the ${inr(-p.amount)} given back` : `${inr(p.amount)} for ${fmtMonth(p.period)}`), { danger: true }]]} />}</span>} />)}
                {l.payments.length > 6 && <button type="button" className="btn-line btn-sm mt-3" onClick={() => setYears(!years)}>{years ? "Show fewer" : `All ${l.payments.length}`}</button>}
              </Section>
            </div>
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Section title="The lease">
                <Facts cols="grid-cols-2" items={[["Rent", `${inr(l.rent)}, by the ${nth(l.due_day)}`], ["Goes up", l.escalation_pct ? `${l.escalation_pct}% every ${l.escalation_every_months} months` : "No"], ["Kind", TYPES.find((t) => t.value === l.lease_type)?.label], ["Our fee", `${l.mgmt_fee_pct}% of the rent`], ["Manager", people.find((p) => p.id === l.manager_id)?.name], ["Mobile", phoneText(l.tenant_phone)], l.deal_id && can("deals") && ["Came from", <Link key="d" className="underline" to={`/erp/deals/${l.deal_id}`}>The deal</Link>], l.owner_id && can("owners") && ["Owner", <Link key="o" className="underline" to={`/erp/owners/${l.owner_id}`}>Open the owner</Link>], l.ended_reason && ["Ended because", l.ended_reason]]} />
                {l.notes && <p className="mt-4 whitespace-pre-line border-t border-slate-100 pt-3 text-sm text-slate-700">{l.notes}</p>}
                {l.terms.length > 0 && <div className="mt-4 border-t border-slate-100 pt-3"><p className="mb-1 text-xs text-slate-500">Earlier terms</p>{l.terms.map((t) => <p key={t.start_date} className="text-sm text-slate-700">{fmtDate(t.start_date)} to {fmtDate(t.end_date)}: {inr(t.rent)}</p>)}</div>}
              </Section>
              <Section title="Deposit" actions={may && (running ? owed > 0 && <button type="button" className="btn-line btn-sm" onClick={() => win.open("deposit", "in")}>Received</button> : l.deposit_held > 0 && <button type="button" className="btn-line btn-sm" onClick={() => win.open("deposit", "out")}>Give it back</button>)}>
                {!l.deposit_moves.length && <p className="text-sm text-slate-500">{l.deposit ? `${inr(l.deposit)} agreed, nothing received yet.` : "No deposit."}</p>}
                {l.deposit_moves.map((m) => <Line key={m.id} title={m.reason} sub={`${fmtDate(m.created_at)}${m.method ? ` · ${payMethod(m.method)}` : ""}${m.reference ? ` · ${m.reference}` : ""}${m.by_name ? ` · ${m.by_name}` : ""}`} right={<span className="tabular">{m.direction === "in" ? "" : "− "}{inr(m.amount)}</span>} />)}
              </Section>
              <LoginsPanel logins={l.tenant_logins.map((u) => ({ ...u, role: "tenant" }))} canManage={l.can_manage_login} customerId={l.customer_id} name={l.tenant_name} email={l.tenant_email} note="They see their rent, bills, receipts and deposit, tell us when they paid, and ask for repairs." create={(v, once) => post(`/leases/${id}/tenant-login`, v, { once })} onChange={g.reload} />
              {l.tickets.length > 0 && <Section title="Service requests">{l.tickets.map((t) => <Line key={t.id} to={can("maintenance") ? `/erp/tickets/${t.id}` : undefined} title={t.title} sub={`${t.code} · ${fmtDate(t.created_at)}`} right={<Badge v={t.status} />} />)}</Section>}
              {l.handovers.length > 0 && <Section title="Handovers and inspections"><History items={[...l.handovers].reverse().map((h) => ({ id: h.id, text: <><b>{HANDOVER.find((x) => x.value === h.kind)?.label || label(h.kind)}</b>{h.meter_readings && <span className="block">Readings: {h.meter_readings}</span>}{h.items?.length > 0 && <span className="block">{h.items.map((x) => [x.name || x.item, x.condition || x.note].filter(Boolean).join(": ")).join(", ")}</span>}{h.notes && <span className="block whitespace-pre-line">{h.notes}</span>}</>, meta: `${fmtDate(h.date)} · ${h.by}` }))} /></Section>}
              <AgreementsPanel kind="lease" id={id} />
              <DocsPanel kind="lease" id={id} />
              {l.payment_notices.some((n) => n.status !== "pending") && <Section title="Payments they reported"><History items={l.payment_notices.filter((n) => n.status !== "pending").map((n) => ({ id: n.id, text: `${inr(n.confirmed_amount ?? n.amount)} for ${n.label}: ${n.status === "confirmed" ? `arrived, receipt ${n.receipt_no}` : `not found. ${n.reason || ""}`}`, meta: `${n.handled_by || ""} · ${fmtDateTime(n.handled_at)}` }))} /></Section>}
            </div>
          </div>
          <RecordRent {...win.is("rent")} lease={l} period={win.data} onDone={reload} />
          <AddBill {...win.is("bill")} lease={l} last={(kind) => l.charges.find((c) => c.kind === kind && c.status !== "waived")} onDone={reload} />
          <PayBill {...win.is("pay")} bill={win.data} held={l.deposit_held} onDone={reload} />
          <ConfirmNotice {...win.is("notice")} notice={win.data} onDone={reload} />
          <FormDialog {...win.is("month")} title={`Rent for ${fmtMonth(win.data?.period)}`} note={win.data && `Now ${inr(win.data.amount)}${win.data.paid ? `, of which ${inr(win.data.paid)} is paid` : ""}.`} initial={{ amount: win.data?.amount }} fields={[{ name: "amount", label: "New amount", type: "money", required: true, min: 0, hint: "0 lets the tenant off this month." }, { name: "reason", label: "Why", required: true, min: 3 }]} onSubmit={async (v) => { await patch(`/leases/${id}/months/${win.data.period}`, v); await reload(); }} />
          <FormDialog {...win.is("deposit")} title={win.data === "out" ? "Give the deposit back" : "Deposit received"} note={win.data === "out" ? `We hold ${inr(l.deposit_held)}.${l.arrears + l.bills_due > 0 ? ` Still owed: ${inr(round(l.arrears + l.bills_due))}. To take that from the deposit, record the rent or bill as paid “from the deposit” first.` : ""}` : undefined} submitLabel="Record it"
            initial={{ amount: win.data === "out" ? l.deposit_held : Math.max(0, owed) || "", reason: win.data === "out" ? "Deposit given back at the end of the lease" : "Security deposit", method: "bank_transfer" }} fields={[{ name: "amount", label: "Amount", type: "money", required: true, min: 0.01, max: win.data === "out" ? l.deposit_held : undefined }, { name: "method", label: "How", type: "select", required: true, options: payOptions() }, { name: "reference", label: "Reference", max: 80 }, { name: "reason", label: "What for", required: true, min: 3 }]}
            onSubmit={async (v, once) => { await post(`/leases/${id}/deposit`, { ...v, direction: win.data, idempotency_key: once }); await reload(); }} />
          <FormDialog {...win.is("rent-back")} title={returns ? "Give back rent" : "Use it for the open rent"} submitLabel="Record it" note={`${inr(l.to_refund)} was paid for days after ${fmtDate(l.end_date)}.${covers ? ` ${returns ? inr(covers) : "All"} of it covers rent that is still open${returns ? `, and ${inr(returns)} goes back to the tenant` : ""}.` : ""}${returns ? " It comes off the owner's next statement." : ""}`} initial={{ method: "bank_transfer", date: today() }}
            fields={returns ? [{ name: "method", label: "How", type: "select", required: true, options: payOptions() }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }, { name: "reference", label: "Reference", max: 80 }] : []} onSubmit={async (v, once) => { await post(`/leases/${id}/rent-back`, { ...v, idempotency_key: once }); await reload(); }} />
          <FormDialog {...win.is("handover")} title="Handover or inspection" initial={{ kind: running ? (l.handovers.some((h) => h.kind === "move_in") ? "inspection" : "move_in") : "move_out", date: today() }} fields={[{ name: "kind", label: "What", type: "select", required: true, options: HANDOVER }, { name: "date", label: "Date", type: "date", required: true, max: today() }, { name: "meter_readings", label: "Meter readings", placeholder: "EB 4521, water 312", full: true, max: 300 }, { name: "notes", label: "Keys, things in the home, damage", type: "textarea", rows: 5, max: 2000, hint: "The tenant sees this in their portal. Add photos under Documents." }]} onSubmit={async (v, once) => { await post(`/leases/${id}/handover`, v, { once }); await reload(); }} />
          <FormDialog {...win.is("edit")} title="Edit the lease" edit initial={l} fields={[{ name: "tenant_name", label: "Tenant", required: true }, { name: "tenant_phone", label: "Mobile", type: "tel", required: true }, { name: "tenant_email", label: "Email", type: "email" }, { name: "due_day", label: "Rent is paid by which day", type: "number", required: true, min: 1, max: 28, step: 1, hint: "For the months to come" }, { name: "mgmt_fee_pct", label: "Our fee, %", type: "number", required: true, min: 0, max: 100, hint: "For money received from now on" }, { name: "deposit", label: "Deposit agreed", type: "money", min: 0, required: true }, user.role !== "property_manager" && { name: "manager_id", label: "Property manager", type: "find", kind: "staff", only: staffFor("leases"), required: true, text: people.find((p) => p.id === l.manager_id)?.name }, { name: "notes", label: "Notes", type: "textarea" }].filter(Boolean)} onSubmit={async (v) => { await patch(`/leases/${id}`, v); await reload(); }}>{() => <p className="text-sm text-slate-600">To change the rent of one month, use “Change” beside it. A new rent for a new term is set with “Renew”.</p>}</FormDialog>
          <FormDialog {...win.is("renew")} title="Renew the lease" submitLabel="Renew" note={`It goes on from ${fmtDate(addDays(l.end_date, 1))}, with the same tenant and the history kept.`} initial={{ end_date: shiftMonths(l.end_date, 11), rent: round((l.next_due?.amount || l.schedule[l.schedule.length - 1]?.amount || l.rent) * (1 + (l.escalation_pct || 0) / 100)), escalation_pct: l.escalation_pct || 0, escalation_every_months: l.escalation_every_months || 12, deposit: l.deposit }} fields={[{ name: "end_date", label: "New end", type: "date", required: true, min: addDays(l.end_date, 1) }, { name: "rent", label: "New rent a month", type: "money", required: true, min: 1 }, { name: "escalation_pct", label: "Rent goes up by %", type: "number", min: 0, max: 100 }, { name: "escalation_every_months", label: "Every how many months", type: "number", min: 0, max: 120, step: 1 }, { name: "deposit", label: "Deposit agreed", type: "money", min: 0 }]} onSubmit={async (v, once) => { await post(`/leases/${id}/renew`, { escalation_pct: 0, ...v }, { once }); act(async () => true, "Renewed"); await reload(); }} />
          <FormDialog {...win.is("end")} title="End the lease" tone="danger" submitLabel="End the lease" note={`Rent is asked for up to that day.${l.arrears + l.bills_due > 0 ? ` ${inr(round(l.arrears + l.bills_due))} is still owed and stays open.` : ""}${l.deposit_held > 0 ? ` The deposit of ${inr(l.deposit_held)} is given back afterwards.` : ""}`} initial={{ end_date: l.end_date < today() ? l.end_date : today(), reason: l.end_date <= today() ? "The term is over" : "" }} fields={[{ name: "end_date", label: "Last day", type: "date", required: true, min: l.start_date, max: l.end_date }, { name: "reason", label: "Why", required: true }]} onSubmit={async (v) => { const r = await post(`/leases/${id}/terminate`, v); act(async () => r, "The lease has ended. The home is free again."); await reload(); }} />
        </div>
      );
    }}</Load>
  );
}
