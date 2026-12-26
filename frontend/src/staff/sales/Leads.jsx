import { useNavigate } from "react-router-dom";
import { Link } from "react-router-dom";
import { openFile, patch, post, upload } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, staffFor } from "../../shared/form";
import { fmtDateTime, inrShort, label, nowLocal, options, phoneText, plural } from "../../shared/format";
import { useGet, useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Filters, Load, PageHeader, Pick, SearchBox } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { CONTACT, INTERESTS, LEAD_TYPES, OPEN_STAGES, SOURCES, STAGES } from "../parts/choices";

const TYPE_OF = { buy: "buyer", rent: "tenant", lease: "tenant", short_stay: "guest", sell: "seller", management: "landlord", commercial: "business", other: "buyer" };
export const leadFields = (canAssign) => [
  { name: "name", label: "Name", required: true, max: 100 }, { name: "phone", label: "Mobile", type: "tel", required: true },
  { name: "interest", label: "Wants to", type: "select", required: true, options: INTERESTS }, { name: "customer_type", label: "Is a", type: "select", required: true, options: LEAD_TYPES },
  { name: "source", label: "Heard of us through", type: "select", required: true, options: SOURCES }, { name: "preferred_locations", label: "Where", placeholder: "Thindal, Nasiyanur" },
  { name: "budget_min", label: "Budget from", type: "money", min: 0 }, { name: "budget_max", label: "Budget up to", type: "money", min: 0 },
  { name: "requirements", label: "What they are looking for", type: "textarea" },
  { name: "next_follow_up", label: "Call back on", type: "datetime-local" }, canAssign && { name: "assigned_to", label: "Give to", type: "find", kind: "staff", only: staffFor("leads") },
  { name: "email", label: "Email", type: "email" }, { name: "organization", label: "Company" }, { name: "preferred_contact", label: "Prefers", type: "select", required: true, options: CONTACT },
  { name: "marketing_consent", label: "They agreed to receive offers and updates", type: "checkbox" },
].filter(Boolean);

const late = (r) => r.next_follow_up && r.next_follow_up < nowLocal() && !["won", "lost"].includes(r.stage);
const FollowUp = ({ r }) => (r.next_follow_up ? <span className={late(r) ? "font-medium text-red-700" : ""}>{fmtDateTime(r.next_follow_up)}</span> : "-");

function Board({ params, onMoved }) {
  const { can } = useAuth();
  const g = useGet("/leads/board", params);
  const move = (r, stage) => act(async () => { await patch(`/leads/${r.id}`, { stage }); await g.reload(); onMoved(); }, "Moved");
  return (
    <Load of={g}>{(cols) => (
      <div className="chip-row -mx-4 flex snap-x gap-3 overflow-x-auto px-4 pb-3 sm:mx-0 sm:px-0" data-testid="lead-pipeline">{cols.map((c) => (
        <div key={c.stage} className="w-[17rem] shrink-0 snap-start whitespace-normal rounded-sm bg-slate-100 p-2" data-testid={`pipeline-col-${c.stage}`}>
          <p className="mb-2 flex justify-between px-1 text-sm font-semibold text-slate-700"><span>{label(c.stage)}</span><span className="tabular text-slate-500">{c.total}</span></p>
          <div className="space-y-2">{c.items.map((r) => (
            <div key={r.id} className="panel p-3 text-sm">
              <Link className="font-medium text-slate-900 hover:underline" to={`/erp/leads/${r.id}`}>{r.name}</Link>
              <p className="mt-0.5 text-xs text-slate-500">{label(r.interest)}{r.budget_max ? ` · up to ${inrShort(r.budget_max)}` : ""}{r.preferred_locations ? ` · ${r.preferred_locations}` : ""}</p>
              <p className="mt-1 text-xs text-slate-600">{r.assigned_name || "Nobody yet"}{r.next_follow_up && <> · <FollowUp r={r} /></>}</p>
              {can("leads", "w") && <select className="mt-2 w-full rounded-sm border border-slate-200 bg-white px-1 py-1.5 text-xs" value={r.stage} onChange={(e) => move(r, e.target.value)} aria-label={`Stage of ${r.name}`} data-testid={`pipeline-move-${r.code}`}>{OPEN_STAGES.map((x) => <option key={x} value={x}>{label(x)}</option>)}</select>}
            </div>))}
            {c.total > c.items.length && <Link className="block px-1 py-2 text-center text-xs font-medium text-slate-600 hover:underline" to={`/erp/leads?stage=${c.stage}`}>All {c.total}</Link>}
            {!c.total && <p className="px-1 py-4 text-center text-xs text-slate-500">None</p>}
          </div>
        </div>))}</div>)}</Load>
  );
}

export default function Leads() {
  const nav = useNavigate();
  const { can, user } = useAuth();
  const dialog = useDialog();
  const { f, set, list } = useListPage("/leads", { stage: "open", source: "", interest: "", assigned_to: "", q: "", overdue: "", sort: "", view: "", new: "" }, { ui: ["view", "new"], every: { stage: "all" } });
  const canAssign = user.role !== "sales_agent";
  const stage = f.stage === "all" ? "" : f.stage;
  const n = list.extra.counts || {};
  const params = { stage, source: f.source, interest: f.interest, assigned_to: f.assigned_to, q: f.q, overdue: f.overdue };
  const bring = async (e) => {
    const file = e.target.files[0]; e.target.value = "";
    const r = file && await act(() => upload("/leads/import", { file }));
    if (r) { list.reload(); dialog.notice({ title: "Import finished", body: `${plural(r.created, "new enquiry", "new enquiries")}. ${r.duplicates} joined an enquiry that was already open.${r.errors.length ? `\n\nLeft out:\n${r.errors.join("\n")}` : ""}` }); }
  };
  const chips = [["open", "Open", OPEN_STAGES.reduce((t, s) => t + (n[s] || 0), 0)], ...STAGES.map((s) => [s, label(s), n[s]]), ["all", "All"]];
  return (
    <div>
      <PageHeader title="Enquiries">
        <More items={[can("leads", "e") && ["Export this list (CSV)", () => openFile("/leads/export.csv", params, "Enquiries")], can("leads", "e") && can("leads", "w") && ["Import from a CSV file", () => document.getElementById("lead-import").click()],
          can("leads", "e") && can("leads", "w") && ["What the CSV needs", () => dialog.notice({ title: "Columns of the CSV file", body: "Needed: name, phone.\nAlso read: email, source, interest, type, budget, locations, requirements, branch.\n\nInterest is one of: buy, rent, lease, short_stay, sell, management, commercial." })]]} />
        <input id="lead-import" type="file" accept=".csv" className="hidden" onChange={bring} data-testid="import-leads-input" />
        <button type="button" className="btn-line" onClick={() => set({ view: f.view ? "" : "board" })} data-testid="toggle-pipeline-btn">{f.view ? "As a list" : "As a board"}</button>
        {can("leads", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-lead-btn">Add an enquiry</button>}
      </PageHeader>
      {!f.view && <Chips value={f.stage} onChange={(s) => set({ stage: s })} items={chips} testid="lead-stage" />}
      <Filters>
        <SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Name, mobile, code or place" testid="lead-search-input" />
        <Pick all="Every source" value={f.source} onChange={(source) => set({ source })} options={SOURCES} testid="lead-source-filter" />
        <Pick all="Every wish" name="Wants to" value={f.interest} onChange={(interest) => set({ interest })} options={INTERESTS} />
        {canAssign && <Pick all="Everyone's" name="Given to" value={f.assigned_to} onChange={(assigned_to) => set({ assigned_to })} options={options([["unassigned", `Nobody yet${list.extra.unassigned ? ` (${list.extra.unassigned})` : ""}`], [user.id, "Mine"]])} testid="lead-assigned-filter" />}
        {!f.view && <Pick name="Order" value={f.sort} onChange={(sort) => set({ sort })} options={options([["", "Newest first"], ["follow_up", "Call-back date"], ["name", "Name"]])} />}
        <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={!!f.overdue} onChange={(e) => set({ overdue: e.target.checked ? "1" : "" })} data-testid="lead-overdue-filter" />Call-back is due{list.extra.overdue ? ` (${list.extra.overdue})` : ""}</label>
      </Filters>
      {f.view ? <Board params={{ ...params, stage: undefined }} onMoved={list.reload} /> : (
        <DataTable list={list} testid="leads-table" to={(r) => `/erp/leads/${r.id}`} empty="No enquiries here." columns={[
          { key: "code", label: "Code", m: "top" }, { key: "name", label: "Name", m: "title", render: (r) => r.name },
          { key: "phone", label: "Mobile", render: (r) => phoneText(r.phone) },
          { key: "interest", label: "Wants", render: (r) => <>{label(r.interest)}{r.budget_max ? <span className="block text-xs text-slate-500">up to {inrShort(r.budget_max)}</span> : null}</> },
          { key: "preferred_locations", label: "Where", render: (r) => r.preferred_locations || "-" },
          { key: "stage", label: "Stage", m: "badge", render: (r) => <Badge v={r.stage} /> },
          { key: "assigned_name", label: "With", render: (r) => r.assigned_name || <span className="text-amber-700">Nobody yet</span> },
          { key: "next_follow_up", label: "Call back", render: (r) => <FollowUp r={r} /> }]} />)}
      <FormDialog open={!!f.new} onClose={() => set({ new: "", page: f.page })} title="Add an enquiry" fields={leadFields(canAssign)} initial={{ customer_type: "buyer", source: "phone", interest: "buy", preferred_contact: "phone" }}
        onValues={(v, name) => (name === "interest" ? { customer_type: TYPE_OF[v.interest] } : null)}
        onSubmit={async (v, once) => {
          try { nav(`/erp/leads/${(await post("/leads", v, { once })).id}`); } catch (e) {
            if (e.status !== 409 || !e.existing) throw e;
            const again = await dialog.confirm({ title: "This number has an open enquiry", body: `${e.message}.\n\nIt is usually better to go on with that one.`, okLabel: "Open that one", cancelLabel: "Go back" });
            if (!again) throw e;
            nav(`/erp/leads/${e.existing.id}`);
          }
        }}>{(v) => v.budget_max && v.budget_min && Number(v.budget_min) > Number(v.budget_max) && <p className="text-sm text-amber-800">The budget starts above where it ends.</p>}</FormDialog>
    </div>
  );
}
