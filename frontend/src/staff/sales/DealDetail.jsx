import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Plus, X } from "lucide-react";
import { get, openFile, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, FormError, staffFor, useForm, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, inr, label, phoneText, today } from "../../shared/format";
import { useDebounced, useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Do, Facts, History, Line, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { ContactButtons } from "../../shared/contact";
import { AgreementsPanel } from "../parts/Agreements";
import { DocsPanel } from "../parts/Documents";
import { OPEN } from "./Deals";

const STEPS = [["negotiation", "Negotiation"], ["agreement", "Agreement"], ["closing", "Closing"], ["won", "Closed"]];
const KINDS = { co_broker: "Co-broker", referral: "Referral", agent: "Agent" };

function Steps({ d, w, onMove }) {
  const at = STEPS.findIndex(([k]) => k === d.stage);
  return (
    <ol className="grid grid-cols-4 gap-1" data-testid="deal-steps">{STEPS.map(([k, text], i) => {
      const can = w && OPEN.includes(d.stage) && k !== "won" && k !== d.stage;
      const body = <><span className={`block h-1.5 rounded-full ${at >= i ? "bg-slate-900" : "bg-slate-200"}`} /><span className={`mt-1.5 block text-[10.5px] min-[360px]:text-xs ${k === d.stage ? "font-semibold text-slate-900" : "text-slate-500"}`}>{text}</span></>;
      return <li key={k}>{can ? <button type="button" className="w-full text-left hover:opacity-70" title={`Move to ${text}`} onClick={() => onMove(k)}>{body}</button> : body}</li>;
    })}</ol>
  );
}

function Commission({ d, onDone }) {
  const c = d.commission;
  const f = useForm({ type: c?.rule.type || (d.deal_type === "sale" ? "percent" : "months_rent"), value: c?.rule.value ?? "", payer: c?.payer || d.seller_name || "", agreement_signed: c?.agreement_signed || false, reason: "", splits: (c?.splits || []).map(({ party, kind, percent }) => ({ party, kind, percent })) });
  const v = f.values;
  const [sum, setSum] = useState(null);
  const ask = useDebounced(JSON.stringify({ base_value: d.agreed_value, rule: { type: v.type, value: Number(v.value) }, splits: v.splits.map((s) => ({ ...s, percent: Number(s.percent) })) }), 300);
  useEffect(() => {
    if (v.value === "") { setSum(null); return undefined; }
    const stop = new AbortController();
    post("/deals/commission-preview", JSON.parse(ask), { signal: stop.signal }).then(setSum, (e) => { if (!stop.signal.aborted) setSum({ why: e.message }); });
    return () => stop.abort();
  }, [ask]); // eslint-disable-line react-hooks/exhaustive-deps
  const split = (i, change) => f.set("splits", v.splits.map((s, j) => (j === i ? { ...s, ...change } : s)));
  const save = async (e) => {
    e.preventDefault();
    const r = await f.send(() => post(`/deals/${d.id}/commission`, { ...v, value: Number(v.value), reason: v.reason || null, splits: v.splits.map((s) => ({ ...s, percent: Number(s.percent) })) }));
    if (r) onDone(r.approval_required ? "Sent to a director for approval" : "Commission saved");
  };
  return (
    <form onSubmit={save} className="space-y-3" data-testid="commission-form">
      <div className="grid gap-3 sm:grid-cols-3">
        <label><span className="lbl">Worked out as</span><select className="inp" value={v.type} onChange={(e) => f.set("type", e.target.value)} data-testid="commission-type-select"><option value="percent">% of the agreed value</option><option value="fixed">A fixed amount</option><option value="months_rent">Months of rent</option></select></label>
        <label><span className="lbl">{{ percent: "Percent", fixed: "Amount (₹)", months_rent: "Months" }[v.type]} *</span><input type="number" step="any" min="0" required className="inp" value={v.value} onChange={(e) => f.set("value", e.target.value)} data-testid="commission-value-input" /></label>
        <label><span className="lbl">Paid by *</span><input required minLength={2} className="inp" value={v.payer} onChange={(e) => f.set("payer", e.target.value)} data-testid="commission-payer-input" /></label>
      </div>
      {v.splits.map((s, i) => (
        <div key={i} className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 rounded-sm bg-slate-50 p-2 sm:grid-cols-[minmax(0,1fr)_9rem_6rem_auto]">
          <input className="inp col-span-2 sm:col-span-1" required placeholder="Who shares it" value={s.party} onChange={(e) => split(i, { party: e.target.value })} aria-label="Who shares it" data-testid={`split-party-${i}`} />
          <select className="inp" value={s.kind} onChange={(e) => split(i, { kind: e.target.value })} aria-label="As">{Object.entries(KINDS).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
          <span className="flex items-center gap-2"><input type="number" min="0" max="100" step="any" required className="inp !w-20" value={s.percent} onChange={(e) => split(i, { percent: e.target.value })} aria-label="Percent" data-testid={`split-percent-${i}`} /><span className="text-sm">%</span>
            <button type="button" className="p-2 text-slate-500" onClick={() => f.set("splits", v.splits.filter((_, j) => j !== i))} aria-label="Remove"><X size={15} /></button></span>
        </div>))}
      <button type="button" className="btn-line btn-sm" onClick={() => f.set("splits", [...v.splits, { party: "", kind: "co_broker", percent: "" }])} data-testid="add-split-btn"><Plus size={14} />Share with someone</button>
      <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={v.agreement_signed} onChange={(e) => f.set("agreement_signed", e.target.checked)} data-testid="commission-signed-checkbox" />The commission is agreed in writing</label>
      {c && <label className="block"><span className="lbl">Why it changes</span><input className="inp" value={v.reason} onChange={(e) => f.set("reason", e.target.value)} data-testid="commission-reason-input" /></label>}
      {sum && <p className={`rounded-sm p-3 text-sm ${sum.why ? "bg-red-50 text-red-900" : "bg-slate-50"}`} data-testid="commission-preview">{sum.why || <>Commission {inr(sum.gross)}{sum.splits_total > 0 && <>, of which {inr(sum.splits_total)} is shared</>}. <b>We keep {inr(sum.company_net)}.</b></>}</p>}
      <FormError error={f.error} />
      <button className="btn-dark btn-sm" disabled={f.busy || (!!c && !f.changed)} data-testid="save-commission-btn">{f.busy ? "Saving…" : c ? "Change the commission" : "Save the commission"}</button>
    </form>
  );
}

export default function DealDetail() {
  const { id } = useParams();
  return <Deal key={id} id={id} />;
}

function Deal({ id }) {
  const { can, user } = useAuth();
  const { confirm } = useDialog();
  const g = useGet(`/deals/${id}`);
  const win = useWindow();
  const people = useShared("/users/lite", []);
  const [seen, setSeen] = useState(0); // starts the commission form again after a save
  const go = async (fn, said) => { const r = await act(fn, said); if (r !== undefined) { setSeen((n) => n + 1); await g.reload(); } return r; };
  return (
    <Load of={g} what="This deal" back="/erp/deals">{(d) => {
      const w = can("deals", "w");
      const open = OPEN.includes(d.stage);
      const c = d.commission;
      const rent = d.deal_type !== "sale";
      const missing = [!d.agreed_value && "accept an offer", !c && "set the commission", c && !c.agreement_signed && "have the commission agreed in writing", d.approvals.some((a) => a.status === "pending") && "wait for the approval"].filter(Boolean);
      const close = async () => { if (await confirm({ title: "Close this deal?", body: `We earn ${inr(c.gross)}. The property leaves the website, and other open deals on it end.`, okLabel: "Close the deal" })) go(() => post(`/deals/${id}/close`), "Deal closed. Well done!"); };
      const move = (stage) => go(() => patch(`/deals/${id}`, { stage }), `Moved to ${label(stage).toLowerCase()}`);
      const tick = (i, done) => act(async () => { const now = await get(`/deals/${id}`); await patch(`/deals/${id}`, { checklist: now.checklist.map((x, j) => (j === i ? { ...x, done } : x)) }); await g.reload(); });
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="deal-detail">
          <PageHeader back={["/erp/deals", "Deals"]} title={d.title} sub={`${d.code} · ${label(d.deal_type)}`}>
            <ContactButtons phone={d.buyer_phone} text={`Hello ${d.buyer_name}, about ${d.property_title}.`} />
            {w && open && <Do className="btn-dark btn-sm" disabled={missing.length > 0} onClick={close} data-testid="close-deal-btn">Close the deal</Do>}
            {d.stage === "won" && !d.invoice && (w || can("finance", "w")) && <Do className="btn-dark btn-sm" onClick={() => go(() => post(`/deals/${id}/invoice`), "Invoice made")} data-testid="generate-invoice-btn">Make the invoice</Do>}
            {d.stage === "won" && rent && !d.lease && can("leases", "w") && <Link className="btn-line btn-sm" to={`/erp/leases?new=1&deal=${id}`}>Make the lease</Link>}
            <More items={[["Summary (PDF)", () => openFile(`/deals/${id}/summary.pdf`, null, `Deal ${d.code}`)], w && open && ["Edit", () => win.open("edit")], w && d.stage === "disputed" && ["Dispute is settled", () => move(d.agreed_value ? "agreement" : "negotiation")],
              w && open && d.stage !== "disputed" && ["Mark as disputed", () => win.open("off", "disputed")], w && open && ["Call it off", () => win.open("off", "cancelled"), { danger: true, testid: "cancel-deal-btn" }]]} />
          </PageHeader>
          <Section>
            {["cancelled", "disputed"].includes(d.stage) ? <p className="text-sm"><Badge v={d.stage} testid="deal-stage-badge" /> <span className="ml-1 text-slate-700">{d.cancel_reason}</span></p> : <Steps d={d} w={w} onMove={move} />}
            {w && open && d.stage !== "disputed" && missing.length > 0 && <p className="mt-3 text-sm text-slate-600">Before it can close: {missing.join(", ")}.</p>}
          </Section>
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-2">
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Section title="Who and what">
                <Facts cols="grid-cols-2" items={[["Buyer or tenant", <>{d.buyer_name}{d.buyer_phone && <span className="block text-xs text-slate-500">{phoneText(d.buyer_phone)}</span>}</>], ["Seller or landlord", d.seller_name], [rent ? "Rent agreed" : "Price agreed", d.agreed_value ? `${inr(d.agreed_value)}${rent ? " a month" : ""}` : null], ["Expected to close", d.expected_close ? <span className={open && d.expected_close < today() ? "font-medium text-red-700" : ""}>{fmtDate(d.expected_close)}</span> : null],
                  ["Handled by", people.find((u) => u.id === d.assigned_to)?.name], d.closed_on && ["Closed on", fmtDate(d.closed_on)]]} />
                {d.notes && <p className="mt-4 whitespace-pre-line text-sm text-slate-700">{d.notes}</p>}
                <div className="mt-3 border-t border-slate-100">
                  {d.property && <Line to={can("properties") ? `/erp/properties/${d.property.id}` : undefined} title={d.property.title} sub={`${d.property.code} · ${d.property.locality}, ${d.property.city}`} right={<Badge v={d.property.status} />} />}
                  {d.lead_id && can("leads") && <Line to={`/erp/leads/${d.lead_id}`} title="The enquiry it came from" />}
                  {d.customer_id && can("customers") && <Line to={`/erp/customers/${d.customer_id}`} title="Customer record" />}
                  {d.lease && can("leases") && <Line to={`/erp/leases/${d.lease.id}`} title={`Lease ${d.lease.code}`} right={<Badge v={d.lease.status} />} />}
                  {d.invoice && can("finance") && <Line to={`/erp/finance?open=${d.invoice.id}`} title={`Invoice ${d.invoice.number}`} sub={inr(d.invoice.total)} right={<Badge v={d.invoice.status} />} />}
                </div>
              </Section>
              <Section title="Offers" testid="offers-section" actions={w && open && <button type="button" className="btn-line btn-sm" onClick={() => win.open("offer")} data-testid="add-offer-btn">Add an offer</button>}>
                {!d.offers.length && <p className="text-sm text-slate-500">No offers yet.</p>}
                <ul className="divide-y divide-slate-100">{[...d.offers].reverse().map((o) => (
                  <li key={o.id} className="py-2.5 text-sm"><div className="flex items-start justify-between gap-2"><p><b className="tabular">{inr(o.amount)}</b>{rent && " a month"} by {o.party}</p><Badge v={o.status} /></div>
                    <p className="text-xs text-slate-500">{fmtDateTime(o.at)} · {o.by}{o.terms ? ` · ${o.terms}` : ""}</p>
                    {w && open && ["pending", "countered"].includes(o.status) && <div className="mt-2 flex gap-2"><Do className="btn-dark btn-sm" onClick={() => go(() => patch(`/deals/${id}/offers/${o.id}`, { status: "accepted" }), "Offer accepted")} data-testid={`accept-offer-${o.id}`}>Accept</Do>{o.status === "pending" && <Do className="btn-line btn-sm" onClick={() => go(() => patch(`/deals/${id}/offers/${o.id}`, { status: "countered" }), "Marked as countered")}>We asked for more</Do>}<Do className="btn-line btn-sm" onClick={() => go(() => patch(`/deals/${id}/offers/${o.id}`, { status: "rejected" }), "Offer declined")}>Decline</Do></div>}
                  </li>))}</ul>
              </Section>
              <DocsPanel kind="deal" id={d.id} note="Tick “The buyer can see it” to show a paper in their portal." />
              <AgreementsPanel kind="deal" id={d.id} />
            </div>
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Section title="Commission" testid="commission-section">
                {!d.agreed_value ? <p className="text-sm text-slate-500">Accept an offer first: the commission is worked out from it.</p> : w && open ? <Commission key={seen} d={d} onDone={(said) => go(async () => true, said)} />
                  : c ? <><Facts cols="grid-cols-2" items={[["Commission", inr(c.gross)], ["We keep", <span key="n" data-testid="deal-company-net">{inr(c.company_net)}</span>], ["Paid by", c.payer], ["Agreed in writing", c.agreement_signed ? "Yes" : "No"]]} />
                    {c.splits.map((s, i) => <Line key={i} title={`${s.party} (${KINDS[s.kind]})`} sub={s.paid_on ? `Paid ${fmtDate(s.paid_on)}, ref ${s.paid_reference}` : `${s.percent}%`} right={<>{inr(s.amount)}{d.stage === "won" && !s.paid_on && can("finance", "w") && <button type="button" className="btn-line btn-sm ml-2" onClick={() => win.open("share", i)} data-testid={`pay-share-${i}`}>Pay</button>}</>} />)}</> : <p className="text-sm text-slate-500">Not set.</p>}
                {d.approvals.map((a) => <Line key={a.id} to="/erp/approvals" title={a.summary} sub={`Asked by ${a.requested_by_name}`} right={<Badge v={a.status} />} />)}
              </Section>
              <Section title="Papers to collect">{d.checklist.map((x, i) => <label key={x.item} className="tap flex items-center gap-2.5 border-b border-slate-100 py-1.5 text-sm last:border-0"><input type="checkbox" className="h-4 w-4 shrink-0" checked={x.done} disabled={!w || !open} onChange={(e) => tick(i, e.target.checked)} data-testid={`checklist-${i}`} />{x.item}</label>)}</Section>
              <Section title="What happened"><History items={[...d.history].reverse().map((h) => ({ text: h.event, meta: `${h.by} · ${fmtDateTime(h.at)}` }))} /></Section>
            </div>
          </div>
          <FormDialog {...win.is("offer")} title="Add an offer" initial={{ party: d.buyer_name }} fields={[{ name: "amount", label: rent ? "Rent offered, a month" : "Price offered", type: "money", required: true, min: 1 }, { name: "party", label: "Offered by", required: true }, { name: "terms", label: "Conditions", type: "textarea" }]} onSubmit={async (v, once) => { await post(`/deals/${id}/offers`, v, { once }); await g.reload(); }} />
          <FormDialog {...win.is("edit")} title="Edit the deal" edit initial={d} fields={[{ name: "title", label: "Name of the deal", required: true, full: true }, { name: "buyer_name", label: "Buyer or tenant", required: true }, { name: "buyer_phone", label: "Their mobile", type: "tel" }, { name: "seller_name", label: "Seller or landlord" }, { name: "expected_close", label: "Expected to close", type: "date" }, user.role !== "sales_agent" && { name: "assigned_to", label: "Handled by", type: "find", kind: "staff", required: true, only: staffFor("deals"), text: people.find((u) => u.id === d.assigned_to)?.name }, { name: "notes", label: "Notes", type: "textarea" }].filter(Boolean)} onSubmit={async (v) => { await patch(`/deals/${id}`, v); await g.reload(); }} />
          <FormDialog {...win.is("off")} title={win.data === "disputed" ? "Mark as disputed" : "Call this deal off"} note={win.data === "disputed" ? "It stays open until the dispute is settled." : "The property goes back on the market and the enquiry stays open."} tone="danger" submitLabel={win.data === "disputed" ? "Mark as disputed" : "Call it off"} fields={[{ name: "reason", label: "Why", type: "textarea", required: true }]} onSubmit={async (v) => { await post(`/deals/${id}/cancel`, { ...v, status: win.data }); await g.reload(); }} />
          <FormDialog {...win.is("share")} title={`Pay ${c?.splits[win.data]?.party || ""}`} note={c?.splits[win.data] && inr(c.splits[win.data].amount)} submitLabel="It is paid" initial={{ date: today() }} fields={[{ name: "reference", label: "Bank reference", required: true }, { name: "date", label: "Paid on", type: "date", required: true, max: today() }]} onSubmit={async (v) => { await post(`/deals/${id}/splits/${win.data}/pay`, v); await g.reload(); }} />
        </div>
      );
    }}</Load>
  );
}
