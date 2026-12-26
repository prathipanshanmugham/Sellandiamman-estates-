import { lazy, Suspense } from "react";
import { Link, useParams } from "react-router-dom";
import { openFile, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDate, inr, inrShort, options, phoneText, today } from "../../shared/format";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, DataTable, Facts, Kpi, Kpis, Load, PageHeader, Section, Waiting } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { ContactButtons } from "../../shared/contact";
import { DocsPanel } from "../parts/Documents";
import { LoginsPanel } from "../parts/Logins";
import { PAYOUTS, pct, word } from "../../shared/projects";
import { investorFields, KINDS, KycBadge, MoneyIn } from "./investing";

const ValueChart = lazy(() => import("../../shared/ValueChart"));
const yearStart = () => { const t = today(); return `${Number(t.slice(0, 4)) - (t.slice(5, 7) < "04" ? 1 : 0)}-04-01`; };

export default function InvestorDetail() { const { id } = useParams(); return <Investor key={id} id={id} />; }
function Investor({ id }) {
  const { can } = useAuth();
  const { ask } = useDialog();
  const win = useWindow();
  const g = useGet(`/investors/${id}`);
  const w = can("investors", "w");
  const undo = async (h) => { const reason = await ask({ title: `Take back ${inr(h.amount)}?`, body: `For money recorded by mistake in ${h.project_name}. An opposite entry is written in the ledger.`, label: "Why", okLabel: "Take it back", tone: "danger", min: 3 }); if (reason && await act(() => post(`/investments/${h.id}/reverse`, { reason }), "Taken back")) g.reload(); };
  return (
    <Load of={g} what="This investor" back="/erp/investors">{(i) => {
      const t = i.totals;
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="investor-detail">
          <PageHeader title={i.name} back={["/erp/investors", "Investors"]} sub={`${i.code} · ${word(KINDS, i.kind)}${i.city ? ` · ${i.city}` : ""}`}>
            <ContactButtons phone={i.phone} />
            {w && <button type="button" className="btn-dark" onClick={() => win.open("money")} data-testid="record-investment-btn">Record money received</button>}
            <More items={[["Statement (PDF)", () => win.open("statement"), { testid: "investor-statement-btn" }], w && ["Edit", () => win.open("edit")]]} />
          </PageHeader>
          <Kpis cols="grid-cols-2 lg:grid-cols-3 xl:grid-cols-6"><Kpi title="Invested now" value={inrShort(t.active_invested)} /><Kpi title="Worth now" value={inrShort(t.current_value)} /><Kpi title="Gain" value={inrShort(t.gain)} hint="Worth and payouts, less money put in" /><Kpi title="Paid out" value={inrShort(t.net_distributions)} hint={`after ${inrShort(t.tds)} TDS`} /><Kpi title="This financial year" value={inrShort(t.ytd_distributions)} /><Kpi title="Return a year" value={pct(t.xirr)} /></Kpis>
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[1.5fr_1fr]">
            <Section title="Over time"><Suspense fallback={<Waiting />}><ValueChart series={i.series} /></Suspense></Section>
            <div className="space-y-4 sm:space-y-6">
              <Section title="Details"><Facts cols="grid-cols-2" items={[["Mobile", phoneText(i.phone)], ["Email", i.email], ["PAN", i.pan_last4 ? `ends in ${i.pan_last4}` : "-"], ["KYC", <KycBadge key="k" i={i} />], ["Looked after by", i.rm?.name], i.customer_id && can("customers") && ["Customer page", <Link key="c" className="underline" to={`/erp/customers/${i.customer_id}`}>Open</Link>]]} />{i.notes && <p className="mt-3 whitespace-pre-line text-sm text-slate-700">{i.notes}</p>}</Section>
              <LoginsPanel logins={i.portal_users} canManage={w && i.can_manage_login} email={i.email} name={i.name} customerId={i.customer_id} note="They see their holdings, payouts and statements." create={(v) => post(`/investors/${id}/portal-invite`, { email: v.email })} onChange={g.reload} />
            </div>
          </div>
          <Section title="Money in projects"><DataTable testid="holdings-table" rows={i.holdings} empty="No money received yet." columns={[
            { key: "project_name", label: "Project", m: "title", render: (h) => <Link className="hover:underline" to={`/erp/investors/projects/${h.project_id}`}>{h.project_name}</Link> }, { key: "date", label: "Since", m: "top", render: (h) => fmtDate(h.date) }, { key: "amount", label: "Put in", right: true, render: (h) => inr(h.amount) }, { key: "share_pct", label: "Share", right: true, render: (h) => pct(h.share_pct) }, { key: "current_value", label: "Worth now", right: true, render: (h) => (h.status === "active" ? inr(h.current_value) : `${inr(h.exit_amount)} on ${fmtDate(h.exit_date)}`) }, { key: "distributions", label: "Paid out", right: true, render: (h) => inr(h.distributions) }, { key: "xirr", label: "Return a year", right: true, render: (h) => pct(h.xirr) },
            { key: "status", label: "", m: "badge", render: (h) => (h.status !== "active" ? <Badge v="paid_back" tone="grey" /> : can("investors", "a") && <More name="" items={[["Recorded by mistake", () => undo(h), { danger: true }]]} />) }]} /></Section>
          <Section title="Payouts"><DataTable testid="payouts-table" rows={i.distributions} empty="No payouts yet." columns={[{ key: "date", label: "Date", m: "top", render: (x) => fmtDate(x.date) }, { key: "project_name", label: "Project", m: "title" }, { key: "kind", label: "What for", render: (x) => `${word(PAYOUTS, x.kind)}${x.period ? `, ${x.period}` : ""}` }, { key: "gross", label: "Before TDS", right: true, render: (x) => inr(x.gross) }, { key: "tds", label: "TDS", right: true, render: (x) => inr(x.tds) }, { key: "net", label: "Paid", right: true, render: (x) => inr(x.net) }, { key: "reference", label: "Bank reference", render: (x) => x.reference || "-" }]} /></Section>
          <DocsPanel kind="investor" id={id} title="Documents" note="Agreements, KYC, statements" />
          <MoneyIn {...win.is("money")} investor={i} onDone={g.reload} />
          <FormDialog {...win.is("edit")} title="Edit" edit initial={i} fields={investorFields([{ name: "kyc_status", label: "KYC", type: "select", required: true, options: options([["pending", "To do"], ["verified", "Done"], ["rejected", "Refused"]]).map((o) => ({ ...o, disabled: o.value === "verified" && !i.can_verify_kyc && i.kyc_status !== "verified" })), hint: i.can_verify_kyc ? "" : "A director marks it as done." }]).map((x) => (x.name === "rm_id" ? { ...x, text: i.rm?.name } : x))} onSubmit={async (v) => { await patch(`/investors/${id}`, v); g.reload(); }} />
          <FormDialog {...win.is("statement")} title="Statement" submitLabel="Open the PDF" initial={{ frm: yearStart(), to: today() }} fields={[{ name: "frm", label: "From", type: "date", required: true }, { name: "to", label: "To", type: "date", required: true, max: today() }]} onSubmit={(v) => openFile(`/investors/${id}/statement.pdf`, v, `Statement ${i.code}`)} />
        </div>);
    }}</Load>
  );
}
