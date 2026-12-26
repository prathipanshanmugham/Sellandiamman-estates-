import { Link, useParams } from "react-router-dom";
import { patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, inr, inrShort, options, plural, today } from "../../shared/format";
import { photo } from "../../shared/links";
import { useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { DataTable, Facts, Kpi, Kpis, Line, Load, More, PageHeader, Section } from "../../shared/view";
import { DocsPanel } from "../parts/Documents";
import { CoverPick, MoneyIn, PAYOUTS, pct, projectFields, ProjectBadge, PROJECT_KINDS, word } from "./investing";

const BASIS = options([["internal", "Our estimate"], ["valuer", "Registered valuer"], ["sale_offer", "An offer we got"], ["guideline", "Guideline value"]]);

/** How a payout is shared: by the money each one has in the project on that day. */
function Split({ list, v }) {
  const own = list.filter((m) => m.status === "active" && m.date <= (v.date || today()));
  const all = own.reduce((t, m) => t + m.amount, 0);
  const amount = Number(v.amount) || 0;
  if (!(amount > 0) || !(all > 0)) return null;
  const by = own.reduce((o, m) => ({ ...o, [m.investor_id]: { name: m.investor_name, part: (o[m.investor_id]?.part || 0) + (amount * m.amount) / all } }), {});
  return <div className="rounded-sm bg-slate-50 p-3 text-sm" data-testid="payout-preview"><p className="mb-1 font-medium">Shared by the money each one put in</p>{Object.values(by).map((x) => { const tds = (x.part * (Number(v.tds_pct) || 0)) / 100; return <p key={x.name} className="flex justify-between gap-3 py-0.5"><span className="min-w-0 truncate">{x.name}</span><span className="tabular shrink-0">{inr(x.part - tds)}{tds > 0 && <span className="text-xs text-slate-500"> after {inr(tds)} TDS</span>}</span></p>; })}</div>;
}

export default function ProjectDetail() { const { id } = useParams(); return <Project key={id} id={id} />; }
function Project({ id }) {
  const { can } = useAuth();
  const { ask, confirm } = useDialog();
  const win = useWindow();
  const branches = useShared("/branches", []);
  const g = useGet(`/inv-projects/${id}`);
  const w = can("investors", "w");
  const a = can("investors", "a");
  const undo = async (what, url) => { const reason = await ask({ title: `Take back ${what}?`, body: "For something recorded by mistake. An opposite entry is written in the ledger.", label: "Why", okLabel: "Take it back", tone: "danger", min: 3 }); if (reason && await act(() => post(url, { reason }), "Taken back")) g.reload(); };
  return (
    <Load of={g} what="This project" back="/erp/investors?tab=projects">{(p) => {
      const t = p.totals;
      const values = [...p.valuations].sort((x, y) => (x.date < y.date ? 1 : -1));
      const link = (ids, said) => act(async () => { await patch(`/inv-projects/${id}`, { property_ids: ids }); await g.reload(); }, said);
      // one line for each payout, however many people it went to
      const batches = Object.values(p.distributions.reduce((o, d) => { const b = o[d.batch_id] || (o[d.batch_id] = { ...d, id: d.batch_id, gross: 0, tds: 0, net: 0, n: 0 }); b.gross += d.gross; b.tds += d.tds; b.net += d.net; b.n += 1; return o; }, {}));
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="project-detail">
          <PageHeader title={p.name} back={["/erp/investors?tab=projects", "Projects"]} sub={<span className="inline-flex flex-wrap items-center gap-2"><ProjectBadge p={p} /><span>{p.code} · {word(PROJECT_KINDS, p.kind)} · {[p.locality, p.city].filter(Boolean).join(", ")}</span></span>}>
            {w && t.investors > 0 && <button type="button" className="btn-dark" onClick={() => win.open("pay")} data-testid="distribute-btn">Pay the investors</button>}
            {w && !["exiting", "exited"].includes(p.status) && <button type="button" className="btn-line" onClick={() => win.open("money")}>Record money received</button>}
            <More items={[w && ["New value", () => win.open("value"), { testid: "add-valuation-btn" }], w && ["Write an update", () => win.open("update"), { testid: "post-update-btn" }], w && ["Edit", () => win.open("edit")]]} />
          </PageHeader>
          {p.cover_image && <img src={photo(p.cover_image, 1600)} alt="" className="h-40 w-full rounded-sm object-cover sm:h-56" />}
          <Kpis cols="grid-cols-2 lg:grid-cols-3 xl:grid-cols-6"><Kpi title="Raised" value={inrShort(t.raised)} hint={`of ${inrShort(p.target_raise)}`} /><Kpi title="In the project now" value={inrShort(t.capital)} /><Kpi title="Worth now" value={inrShort(t.current_value)} hint={values[0] ? `valued on ${fmtDate(values[0].date)}` : "what was put in"} /><Kpi title="Paid out" value={inrShort(t.distributed)} /><Kpi title="Investors" value={t.investors} /><Kpi title="Return a year" value={pct(t.xirr)} hint={p.target_irr_pct ? `planned ${pct(p.target_irr_pct)}` : undefined} /></Kpis>
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[1.5fr_1fr]">
            <Section title="Who put money in"><DataTable testid="project-investments" rows={p.investments} empty="No money received yet." columns={[{ key: "investor_name", label: "Investor", m: "title", render: (m) => <Link className="hover:underline" to={`/erp/investors/${m.investor_id}`}>{m.investor_name}</Link> }, { key: "date", label: "On", m: "top", render: (m) => fmtDate(m.date) }, { key: "amount", label: "Put in", right: true, render: (m) => inr(m.amount) }, { key: "share_pct", label: "Share", right: true, render: (m) => pct(m.share_pct) }, { key: "current_value", label: "Worth now", right: true, render: (m) => (m.status === "active" ? inr(m.current_value) : `${inr(m.exit_amount)} paid back ${fmtDate(m.exit_date)}`) }, a && { key: "do", label: "", m: "badge", render: (m) => m.status === "active" && <More name="" items={[["Pay them out", () => win.open("exit", m)], ["Recorded by mistake", () => undo(inr(m.amount), `/investments/${m.id}/reverse`), { danger: true }]]} /> }]} /></Section>
            <Section title="About"><Facts cols="grid-cols-2" items={[["Least from one investor", inr(p.min_ticket)], ["Expected payout", p.expected_yield_pct ? `${pct(p.expected_yield_pct)} a year` : "-"], ["Started", fmtDate(p.start_date)], ["Runs for", plural(p.horizon_months, "month")], branches.length > 1 && ["Branch", branches.find((b) => b.id === p.branch_id)?.name]]} />{p.description && <p className="mt-3 whitespace-pre-line text-sm text-slate-700">{p.description}</p>}
              <div className="mt-4 border-t border-slate-100 pt-3"><p className="lbl">Properties</p>{p.properties.map((x) => <div key={x.id} className="flex items-center justify-between gap-2 py-1 text-sm"><Link className="min-w-0 truncate hover:underline" to={`/erp/properties/${x.id}`}>{x.title}</Link>{w && <button type="button" className="shrink-0 text-xs text-slate-500 underline hover:text-red-700" onClick={async () => { if (await confirm({ title: `Take ${x.title} off this project?`, okLabel: "Take it off" })) link(p.property_ids.filter((y) => y !== x.id), "Taken off"); }}>Take off</button>}</div>)}{!p.properties.length && <p className="text-sm text-slate-500">None linked.</p>}{w && <button type="button" className="btn-line btn-sm mt-2" onClick={() => win.open("property")}>Link a property</button>}</div></Section>
          </div>
          <Section title="Payouts"><DataTable testid="project-payouts" rows={batches} empty="No payouts yet." columns={[{ key: "date", label: "Date", m: "top", render: (x) => fmtDate(x.date) }, { key: "kind", label: "What for", m: "title", render: (x) => `${word(PAYOUTS, x.kind)}${x.period ? `, ${x.period}` : ""}` }, { key: "n", label: "To", render: (x) => plural(x.n, "investor") }, { key: "gross", label: "Before TDS", right: true, render: (x) => inr(x.gross) }, { key: "tds", label: "TDS", right: true, render: (x) => inr(x.tds) }, { key: "net", label: "Paid", right: true, render: (x) => inr(x.net) }, { key: "reference", label: "Bank reference", render: (x) => x.reference || "-" }, a && { key: "do", label: "", m: "badge", render: (x) => <More name="" items={[["Recorded by mistake", () => undo(`the payout of ${inr(x.gross)}`, `/distributions/${x.id}/reverse`), { danger: true }]]} /> }]} /></Section>
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-2">
            <Section title="What it was worth" actions={w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("value")}>New value</button>}>{values.length ? values.map((v, n) => <Line key={n} title={inr(v.value)} sub={`${fmtDate(v.date)} · ${word(BASIS, v.method)}${v.note ? ` · ${v.note}` : ""}`} />) : <p className="text-sm text-slate-500">Not valued yet, so it is shown at the money put in.</p>}</Section>
            <Section title="Updates for its investors" actions={w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("update")}>Write one</button>}>{p.updates?.length ? <ul className="space-y-3 text-sm">{[...p.updates].reverse().map((u) => <li key={u.id}><p className="font-medium">{u.title}</p><p className="whitespace-pre-line text-slate-700">{u.body}</p><p className="text-xs text-slate-500">{fmtDateTime(u.at)} · {u.by}</p></li>)}</ul> : <p className="text-sm text-slate-500">None yet.</p>}</Section>
          </div>
          <DocsPanel kind="inv_project" id={id} title="Documents" note="Tick “show” on those its investors may see." />
          <MoneyIn {...win.is("money")} project={p} onDone={g.reload} />
          <FormDialog {...win.is("edit")} title="Edit the project" edit initial={p} fields={projectFields(branches)} onSubmit={async (v, once, all) => { await patch(`/inv-projects/${id}`, { ...v, cover_image: all.cover_image || null }); g.reload(); }}>{(v, change) => <CoverPick v={v} change={change} />}</FormDialog>
          <FormDialog {...win.is("property")} title="Link a property" submitLabel="Link it" fields={[{ name: "property_id", label: "Property", type: "find", kind: "property", required: true, full: true, only: (x) => !p.property_ids.includes(x.id) }]} onSubmit={async (v) => { await patch(`/inv-projects/${id}`, { property_ids: [...p.property_ids, v.property_id] }); g.reload(); }} />
          <FormDialog {...win.is("value")} title="What is it worth?" note="The whole project. Each holding is then shown at its share." initial={{ date: today(), method: "internal" }} fields={[{ name: "value", label: "Worth", type: "money", required: true, min: 1 }, { name: "date", label: "On", type: "date", required: true, max: today() }, { name: "method", label: "Who says so", type: "select", required: true, options: BASIS }, { name: "note", label: "Note", max: 300 }]} onSubmit={async (v, once) => { await post(`/inv-projects/${id}/valuations`, v, { once }); g.reload(); }} />
          <FormDialog {...win.is("update")} title="Write to its investors" note="They see it in their portal and get a notice." submitLabel="Send it" fields={[{ name: "title", label: "Headline", required: true, full: true, max: 140 }, { name: "body", label: "Text", type: "textarea", rows: 6, required: true, max: 4000 }]} onSubmit={async (v, once) => { await post(`/inv-projects/${id}/updates`, v, { once }); g.reload(); }} />
          <FormDialog {...win.is("pay")} title="Pay the investors" note="Make the bank transfers first, then record them here." submitLabel="Record the payout" initial={{ date: today(), kind: p.kind === "land_bank" ? "profit_share" : "rental_income", tds_pct: 10 }} fields={[{ name: "amount", label: "To pay out in all, before TDS", type: "money", required: true, min: 1 }, { name: "tds_pct", label: "TDS taken off, %", type: "number", required: true, min: 0, max: 40, hint: "Ask your accountant" }, { name: "kind", label: "What for", type: "select", required: true, options: PAYOUTS }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }, { name: "period", label: "For which months", placeholder: "Oct to Dec 2026", max: 40 }, { name: "reference", label: "Bank reference", max: 80 }]} onSubmit={async (v, once) => { await post(`/inv-projects/${id}/distribute`, { ...v, idempotency_key: once }); g.reload(); }}>{(v) => <Split list={p.investments} v={v} />}</FormDialog>
          <FormDialog {...win.is("exit")} title={`Pay ${win.data?.investor_name || ""} out`} note={win.data?.current_value != null ? `Their part is worth ${inr(win.data.current_value)} now.` : undefined} submitLabel="Record it" initial={{ date: today(), amount: Math.round(win.data?.current_value || 0) }} fields={[{ name: "amount", label: "Amount paid", type: "money", required: true, min: 0 }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }, { name: "reference", label: "Bank reference", required: true, full: true, max: 80 }]} onSubmit={async (v, once) => { await post(`/investments/${win.data.id}/exit`, v, { once }); g.reload(); }} />
        </div>);
    }}</Load>
  );
}
