import { Link } from "react-router-dom";
import { fmtDate, inr } from "../../shared/format";
import { useListPage, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Chips, DataTable, Filters, PageHeader, Pick, SearchBox } from "../../shared/view";
import { AgreementBadge } from "../parts/Agreements";

export default function Agreements() {
  const { can } = useAuth();
  const kinds = useShared("/agreements/templates", []);
  const { f, set, list } = useListPage("/agreements", { status: "", template: "", q: "" });
  return (
    <div>
      <PageHeader title="Agreements" sub="Rental, lease, sale, management and investment agreements, laid out for stamp paper, as Word or PDF.">{can("agreements", "w") && <Link className="btn-dark" to="/erp/agreements/new" data-testid="new-agreement-btn">Make an agreement</Link>}</PageHeader>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="agreement-status" items={[["", "All"], ["draft", "Drafts"], ["final", "Final"], ["signed", "Signed"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Title, number or name" /><Pick all="Every kind" value={f.template} onChange={(template) => set({ template })} options={kinds.map((t) => ({ value: t.key, label: t.title }))} /></Filters>
      <DataTable list={list} testid="agreements-table" to={(a) => `/erp/agreements/${a.id}`} empty="No agreements here." columns={[
        { key: "code", label: "Number", m: "top" }, { key: "title", label: "Agreement", m: "title", render: (a) => a.title }, { key: "template", label: "Kind", m: "wide", render: (a) => kinds.find((t) => t.key === a.template)?.title || "-" },
        { key: "stamp", label: "Stamp duty (about)", right: true, render: (a) => (a.stamp_estimate?.duty ? inr(a.stamp_estimate.duty) : "-") }, { key: "updated_at", label: "Changed", render: (a) => `${fmtDate(a.updated_at || a.created_at)}, ${a.created_by_name}` }, { key: "status", label: "Status", m: "badge", render: (a) => <AgreementBadge a={a} /> }]} />
    </div>
  );
}
