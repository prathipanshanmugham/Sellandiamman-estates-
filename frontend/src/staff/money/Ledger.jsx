import { post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { fmtDate, inr, inrShort, label } from "../../shared/format";
import { useGet, useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { DataTable, DateRange, Filters, Load, More, PageHeader, SearchBox } from "../../shared/view";

const NOTE = { company: "Our own income and costs", owner_funds: "Rent and bills we hold for owners", deposits: "Tenants' deposits we hold", commission_payable: "Shares we owe co-brokers and agents", shortstay_owner: "Owners' part of stays, before their statement", investor_funds: "Investors' money we hold" };
export const accountName = (a) => (a || "").split(":").map((x, i) => (i ? label(x).toLowerCase() : label(x))).join(", ");

export default function Ledger() {
  const { can } = useAuth();
  const { ask } = useDialog();
  const { f, set, list } = useListPage("/ledger", { ledger: "company", q: "", frm: "", to: "" });
  const g = useGet("/ledger/balances", { at: list.total });
  const back = async (e) => { const reason = await ask({ title: `Take back ${e.code}?`, body: `${e.description}, ${inr(e.amount)}. The entry stays on record; an opposite one is written beside it, and what it stands for is undone too.`, label: "Why", okLabel: "Take it back", tone: "danger", min: 3 }); if (reason && await act(() => post(`/ledger/${e.id}/reverse`, { reason }), (r) => (r.approval_required ? "Sent to a director for approval" : "Taken back"))) { list.reload(); g.reload(); } };
  return (
    <div>
      <PageHeader title="Ledger" sub="Our money and other people's money, kept apart. Entries are never changed: a mistake gets an opposite entry." />
      <Load of={g} compact>{(b) => <div className="mb-4 grid grid-cols-2 gap-2 sm:mb-6 sm:gap-3 lg:grid-cols-3 xl:grid-cols-6">{Object.entries(b).map(([k, x]) => <button key={k} type="button" className={`panel min-w-0 p-3 text-left ${f.ledger === k ? "!border-slate-900 ring-1 ring-slate-900" : "hover:border-slate-400"}`} onClick={() => set({ ledger: k })} data-testid={`ledger-balance-${k}`}><span className="block text-xs font-medium leading-tight text-slate-700">{x.name}</span><span className={`mt-1.5 block font-heading text-lg font-semibold tabular ${x.balance < 0 ? "text-red-700" : ""}`}>{inrShort(x.balance)}</span><span className="mt-0.5 block text-[11px] leading-snug text-slate-500">{NOTE[k]}</span></button>)}</div>}</Load>
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="What, or entry number" /><DateRange frm={f.frm} to={f.to} onChange={set} /></Filters>
      <p className="mb-2 text-sm text-slate-700">{g.data?.[f.ledger]?.name}: in <b className="tabular">{inr(list.extra.in)}</b>, out <b className="tabular">{inr(list.extra.out)}</b>{(f.frm || f.to || f.q) && " in this list"}</p>
      <DataTable list={list} testid="ledger-table" empty="No entries here." columns={[
        { key: "day", label: "Date", m: "top", render: (e) => <>{fmtDate(e.day || e.posted_at)}<span className="block text-xs text-slate-500">{e.code}</span></> }, { key: "description", label: "What", m: "title", render: (e) => <span className={e.reversed ? "text-slate-500 line-through" : ""}>{e.description}</span> }, { key: "account", label: "Account", render: (e) => accountName(e.account) },
        { key: "in", label: "In", right: true, render: (e) => (e.direction === "in" ? <span className="text-emerald-800">{inr(e.amount)}</span> : "") }, { key: "out", label: "Out", right: true, render: (e) => (e.direction === "out" ? inr(e.amount) : "") },
        { key: "do", label: "", m: "badge", render: (e) => (e.reversed ? <span className="text-xs text-slate-500">Taken back</span> : e.reversal_of ? <span className="text-xs text-slate-500">Opposite entry</span> : can("finance", "w") && <More name="" testid={`more-${e.code}`} items={[["Take it back", () => back(e), { danger: true, testid: `reverse-${e.code}` }]]} />) }]} />
    </div>
  );
}
