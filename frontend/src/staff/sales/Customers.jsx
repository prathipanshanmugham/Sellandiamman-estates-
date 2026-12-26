import { useNavigate } from "react-router-dom";
import { openFile, post, upload } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, staffFor } from "../../shared/form";
import { fmtDate, label, options, phoneText } from "../../shared/format";
import { useGet, useListPage, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Chips, DataTable, Do, Filters, Load, Modal, PageHeader, Pick, SearchBox } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { CONTACT, CUSTOMER_TYPES, LANGUAGES } from "../parts/choices";

const words = (t) => String(t || "").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
export const customerFields = (branches, scoped) => [
  { name: "name", label: "Name", required: true, max: 120 }, { name: "phone", label: "Mobile", type: "tel", required: true },
  { name: "types", label: "They are a", type: "ticks", options: CUSTOMER_TYPES },
  { name: "email", label: "Email", type: "email" }, { name: "alt_phone", label: "Second number", type: "tel" },
  { name: "kind", label: "Person or business", type: "select", required: true, options: options(["individual", "business"]) }, { name: "organization", label: "Company", when: (v) => v.kind === "business" || v.organization },
  { name: "city", label: "Town" }, { name: "locality", label: "Locality" }, { name: "address", label: "Address", type: "textarea", rows: 2 },
  { name: "language", label: "Speaks", type: "select", options: LANGUAGES }, { name: "preferred_contact", label: "Prefers", type: "select", options: CONTACT },
  { name: "gstin", label: "GSTIN", when: (v) => v.kind === "business" || v.gstin, max: 15 }, { name: "tags", label: "Tags", placeholder: "nri, vip", hint: "Your own words, with commas between" },
  ...(scoped ? [] : [{ name: "rm_id", label: "Looked after by", type: "find", kind: "staff", only: staffFor("customers") }, { name: "branch_id", label: "Branch", type: "select", options: branches.map((b) => ({ value: b.id, label: b.name })) }]),
  { name: "notes", label: "Notes", type: "textarea" },
];
export const customerBody = (v) => ("tags" in v ? { ...v, tags: words(v.tags) } : v);

export default function Customers() {
  const nav = useNavigate();
  const { can, user } = useAuth();
  const dialog = useDialog();
  const branches = useShared("/branches", []);
  const { f, set, list } = useListPage("/customers", { q: "", type: "", tag: "", city: "", consent: "", kyc: "", inactive_days: "", sort: "", new: "", twins: "" }, { ui: ["new", "twins"] });
  const n = list.extra.type_counts || {};
  const w = can("customers", "w");
  const filters = { q: f.q, type: f.type, tag: f.tag, city: f.city, consent: f.consent, kyc: f.kyc, inactive_days: f.inactive_days };
  const bring = async (e) => {
    const file = e.target.files[0]; e.target.value = "";
    const r = file && await act(() => upload("/customers/import", { file }));
    if (r) { list.reload(); dialog.notice({ title: "Import finished", body: `${r.created} added, ${r.updated} brought up to date.${r.errors.length ? `\n\nLeft out:\n${r.errors.join("\n")}` : ""}` }); }
  };
  return (
    <div>
      <PageHeader title="Customers" sub="One record for each person or business, with everything they do with us.">
        <More items={[w && ["Possible duplicates", () => set({ twins: "1" }), { testid: "customer-dups-btn" }], can("customers", "e") && ["Export this list (CSV)", () => openFile("/customers/export.csv", filters, "Customers"), { testid: "customer-export-btn" }], w && can("customers", "e") && ["Import from a CSV file", () => document.getElementById("customer-import").click()],
          w && can("customers", "e") && ["What the CSV needs", () => dialog.notice({ title: "Columns of the CSV file", body: "Needed: name, phone (or email).\nAlso read: type, town, locality, address, company, second number, GSTIN, tags, notes, language, marketing consent (yes or no).\n\nType is one of: buyer, seller, owner, tenant, landlord, investor, business, guest." })]]} />
        <input id="customer-import" type="file" accept=".csv,text/csv" className="hidden" onChange={bring} data-testid="customer-import-btn" />
        {w && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-customer-btn">Add a customer</button>}
      </PageHeader>
      <Chips value={f.type} onChange={(type) => set({ type })} testid="customer-type-chips" items={[["", "All"], ...CUSTOMER_TYPES.map((t) => [t.value, t.label, n[t.value] || 0])]} />
      <Filters>
        <SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Name, mobile, email or code" testid="customer-search" />
        <Pick all="Any tag" value={f.tag} onChange={(tag) => set({ tag })} options={options((list.extra.tags || []).map((t) => [t, t]))} />
        <Pick all="Any consent" value={f.consent} onChange={(consent) => set({ consent })} testid="customer-consent-filter" options={options([["marketing", "Agreed to offers"], ["whatsapp", "Agreed to WhatsApp"], ["none", "Did not agree"]])} />
        <Pick all="Any KYC" value={f.kyc} onChange={(kyc) => set({ kyc })} options={options([["not_started", "KYC not started"], ["pending", "KYC waiting"], ["verified", "KYC verified"], ["rejected", "KYC refused"]])} />
        <Pick all="Any activity" value={f.inactive_days} onChange={(inactive_days) => set({ inactive_days })} options={options([["90", "Quiet for 3 months"], ["180", "Quiet for 6 months"], ["365", "Quiet for a year"]])} />
      </Filters>
      <DataTable list={list} testid="customers-table" to={(c) => `/erp/customers/${c.id}`} empty="No customers match." columns={[
        { key: "code", label: "Code", m: "top" },
        { key: "name", label: "Name", m: "title", render: (c) => <>{c.name}{c.organization && <span className="block text-xs text-slate-500">{c.organization}</span>}{c.anonymised && <span className="block text-xs text-red-700">Personal data removed</span>}</> },
        { key: "phone", label: "Mobile", render: (c) => phoneText(c.phone) }, { key: "types", label: "Is a", render: (c) => (c.types || []).map(label).join(", ") || "-" }, { key: "city", label: "Town", render: (c) => c.city || "-" },
        { key: "tags", label: "Tags", m: "hide", render: (c) => (c.tags || []).join(", ") || "-" }, { key: "last_activity_at", label: "Last heard from", render: (c) => fmtDate(c.last_activity_at) }]} />
      <FormDialog open={!!f.new} onClose={() => set({ new: "", page: f.page })} title="Add a customer" wide fields={[...customerFields(branches, user.role === "sales_agent"), { name: "marketing_consent", label: "They agreed to receive offers and updates", type: "checkbox" }]} initial={{ kind: "individual", language: "tamil", preferred_contact: "phone", types: [] }}
        onSubmit={async (v, once) => nav(`/erp/customers/${(await post("/customers", customerBody(v), { once })).id}`)} />
      {f.twins && <Duplicates onClose={() => { set({ twins: "" }); list.reload(); }} canMerge={can("customers", "a")} />}
    </div>
  );
}

function Duplicates({ onClose, canMerge }) {
  const { confirm } = useDialog();
  const g = useGet("/customers/duplicates");
  const merge = async (keep, drop) => {
    if (await confirm({ title: `Keep ${keep.name} (${keep.code})?`, body: `Everything of ${drop.name} (${drop.code}) moves to it: enquiries, leases, stays and notes. This cannot be undone.`, okLabel: "Merge" })) await act(async () => { await post(`/customers/${drop.id}/merge`, { into_id: keep.id }); await g.reload(); }, "Merged");
  };
  const card = (c, other) => <div className="min-w-0 flex-1 rounded-sm border border-slate-200 p-3 text-sm"><p className="font-medium">{c.name}</p><p className="break-words text-xs text-slate-500">{c.code} · {phoneText(c.phone)}{c.email ? ` · ${c.email}` : ""}{c.city ? ` · ${c.city}` : ""}</p>{canMerge && <Do className="btn-line btn-sm mt-2" onClick={() => merge(c, other)}>Keep this one</Do>}</div>;
  return (
    <Modal open onClose={onClose} title="Possible duplicates" note={canMerge ? "The one you keep gets everything of the other." : "A manager can merge them."} wide>
      <Load of={g} compact>{(rows) => (!rows.length ? <p className="py-6 text-center text-sm text-slate-500">No likely duplicates.</p>
        : <ul className="space-y-4" data-testid="duplicates-list">{rows.map((p) => <li key={`${p.a.id}-${p.b.id}`}><p className="mb-1 text-xs text-amber-800">{p.reason}</p><div className="flex flex-col gap-2 sm:flex-row">{card(p.a, p.b)}{card(p.b, p.a)}</div></li>)}</ul>)}</Load>
    </Modal>
  );
}
