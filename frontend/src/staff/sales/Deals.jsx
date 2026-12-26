import { useNavigate } from "react-router-dom";
import { post } from "../../shared/api";
import { FormDialog, staffFor } from "../../shared/form";
import { inr, inrShort, label } from "../../shared/format";
import { useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Filters, Kpi, Kpis, PageHeader, SearchBox } from "../../shared/view";
import { DEAL_TYPES } from "../parts/choices";

const STAGES = [["negotiation", "Negotiation"], ["agreement", "Agreement"], ["closing", "Closing"], ["disputed", "Disputed"], ["won", "Closed"], ["cancelled", "Cancelled"]];
export const OPEN = ["negotiation", "agreement", "closing", "disputed"];

export default function Deals() {
  const nav = useNavigate();
  const { can, user } = useAuth();
  const { f, set, list } = useListPage("/deals", { stage: "open", q: "", new: "" }, { ui: ["new"], every: { stage: "" } });
  const s = list.extra.stages || {};
  const sum = (stages, k) => stages.reduce((t, x) => t + (s[x]?.[k] || 0), 0);
  return (
    <div>
      <PageHeader title="Deals" sub="Sales, rentals and leases on their way to closing. Our income is the commission only.">{can("deals", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-deal-btn">New deal</button>}</PageHeader>
      <Kpis cols="grid-cols-2 sm:grid-cols-3">
        <Kpi title="Open deals" value={sum(OPEN, "n")} />
        <Kpi title="Value agreed so far" value={inrShort(sum(OPEN, "value"))} hint="Not our money" />
        <Kpi title="Commission expected" value={inrShort(sum(OPEN, "commission"))} hint="When they close" />
      </Kpis>
      <Chips value={f.stage} onChange={(stage) => set({ stage })} testid="deal-stage" items={[["open", "Open", sum(OPEN, "n")], ...STAGES.map(([k, l]) => [k, l, s[k]?.n || 0]), ["", "All"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Deal, buyer, mobile or property" className="sm:!w-80" /></Filters>
      <DataTable list={list} testid="deals-table" to={(r) => `/erp/deals/${r.id}`} empty="No deals here." columns={[
        { key: "code", label: "Code", m: "top" }, { key: "title", label: "Deal", m: "title" }, { key: "deal_type", label: "Kind", render: (r) => label(r.deal_type) },
        { key: "agreed_value", label: "Agreed value", right: true, render: (r) => (r.agreed_value ? <>{inrShort(r.agreed_value)}{r.deal_type !== "sale" && " a month"}</> : "-") },
        { key: "commission", label: "Commission", right: true, render: (r) => inr(r.final_commission ?? r.expected_commission) },
        { key: "stage", label: "Stage", m: "badge", render: (r) => <Badge v={r.stage} text={STAGES.find(([k]) => k === r.stage)?.[1]} /> }]} />
      <FormDialog open={!!f.new} onClose={() => set({ new: "", page: f.page })} title="New deal" initial={{ deal_type: "", title: "" }}
        onValues={(v, name, r) => (name === "property_id" && r ? { deal_type: { rent: "rent", lease: "lease" }[r.transaction] || "sale", title: v.title || r.title } : null)}
        fields={[{ name: "property_id", label: "Property", type: "find", kind: "property", required: true, full: true }, { name: "title", label: "Name of the deal", required: true, full: true }, { name: "deal_type", label: "Kind", type: "select", required: true, options: DEAL_TYPES }, { name: "expected_close", label: "Expected to close", type: "date" },
          { name: "buyer_name", label: "Buyer or tenant", required: true }, { name: "buyer_phone", label: "Their mobile", type: "tel" }, { name: "seller_name", label: "Seller or landlord", hint: "Blank: the owner of the property" }, user.role !== "sales_agent" && { name: "assigned_to", label: "Handled by", type: "find", kind: "staff", only: staffFor("deals") }].filter(Boolean)}
        onSubmit={async (v, once) => nav(`/erp/deals/${(await post("/deals", v, { once })).id}`)} />
    </div>
  );
}
