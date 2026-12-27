import { Link } from "react-router-dom";
import { fmtDate, label, options, priceLabel, today } from "../../shared/format";
import { photo } from "../../shared/links";
import { useListPage, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Filters, PageHeader, Pick, SearchBox } from "../../shared/view";
import { CATEGORY, KIND, STATUS } from "./choices";

export default function Properties() {
  const { can, user } = useAuth();
  const branches = useShared("/branches", []);
  const towns = useShared("/locations", []);
  const { f, set, list } = useListPage("/properties", { status: "", transaction: "", category: "", city: "", assigned_agent: "", owner_id: "", expiring: "", sort: "", q: "" });
  const n = list.extra.counts || {};
  const many = branches.length > 1;
  return (
    <div>
      <PageHeader title="Properties">{can("properties", "w") && <Link to="/erp/properties/new" className="btn-dark" data-testid="new-property-btn">Add a property</Link>}</PageHeader>
      <Chips value={f.expiring ? "expiring" : f.status} onChange={(s) => set(s === "expiring" ? { expiring: "1", status: "" } : { status: s, expiring: "" })} testid="property-status" items={[["", "All"], ["live", "On the website", (n.published || 0) + (n.under_offer || 0)], ["verification_pending", "To verify", n.verification_pending || 0], ["verified,ready_to_market", "To publish", (n.verified || 0) + (n.ready_to_market || 0)], ["draft", "Drafts", n.draft || 0], ["closed", "Sold or let", n.closed || 0], ["inactive,archived", "Set aside", (n.inactive || 0) + (n.archived || 0)], ["expiring", "Permission ending"]]} />
      <Filters>
        <SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Title, code, place or address" testid="property-search-input" />
        <Pick all="For sale, rent or stay" value={f.transaction} onChange={(transaction) => set({ transaction })} options={KIND} testid="property-tx-filter" />
        <Pick all="Every type" value={f.category} onChange={(category) => set({ category })} options={CATEGORY} />
        <Pick all="Every town" value={f.city} onChange={(city) => set({ city })} options={towns.map((t) => ({ value: t.name, label: t.name }))} />
        {user.role !== "sales_agent" && <Pick all="Everyone's" name="Agent" value={f.assigned_agent} onChange={(assigned_agent) => set({ assigned_agent })} options={options([["unassigned", "Without an agent"], [user.id, "Mine"]])} />}
        <Pick name="Order" value={f.sort} onChange={(sort) => set({ sort })} options={options([["", "Newest first"], ["updated", "Last changed"], ["title", "Name"], ["price", "Price"]])} />
      </Filters>
      <DataTable list={list} testid="properties-table" to={(p) => `/erp/properties/${p.id}`} empty="No properties here." columns={[
        { key: "photo", label: "", m: "hide", render: (p) => <img src={photo(p.images?.[0], 480)} alt="" loading="lazy" className="h-11 w-16 rounded-sm object-cover" /> },
        { key: "code", label: "Code", m: "top", render: (p) => <>{p.code}{p.listing_id && <span className="text-slate-500 lg:block"> <span className="lg:hidden">· </span>{p.listing_id}</span>}</> },
        { key: "title", label: "Property", m: "title", render: (p) => p.title },
        { key: "category", label: "Type", render: (p) => <>{CATEGORY.find((c) => c.value === p.category)?.label}<span className="block text-xs text-slate-500">{KIND.find((c) => c.value === p.transaction)?.label}</span></> },
        { key: "price", label: "Price", render: priceLabel },
        { key: "locality", label: "Place", render: (p) => `${p.locality}, ${p.city}` },
        many && { key: "branch_id", label: "Branch", render: (p) => branches.find((b) => b.id === p.branch_id)?.name || "-" },
        f.expiring && { key: "authorization", label: "Permission until", render: (p) => <span className={p.authorization?.expiry < today() ? "font-medium text-red-700" : ""}>{fmtDate(p.authorization?.expiry)}</span> },
        { key: "status", label: "Status", m: "badge", render: (p) => <Badge v={p.status} text={STATUS[p.status] || label(p.status)} /> }].filter(Boolean)} />
    </div>
  );
}
