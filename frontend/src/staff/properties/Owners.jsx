import { useNavigate } from "react-router-dom";
import { post } from "../../shared/api";
import { FormDialog } from "../../shared/form";
import { options, phoneText } from "../../shared/format";
import { useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { DataTable, Filters, PageHeader, Pick, SearchBox } from "../../shared/view";
import { CONTACT } from "../parts/choices";

export const OWNER_KIND = options([["individual", "Person"], ["company", "Company"], ["trust", "Trust"], ["other", "Other"]]);
export const ownerFields = [
  { name: "name", label: "Name", required: true, max: 120 }, { name: "phone", label: "Mobile", type: "tel", required: true }, { name: "email", label: "Email", type: "email" }, { name: "kind", label: "Is a", type: "select", required: true, options: OWNER_KIND },
  { name: "address", label: "Address", type: "textarea", rows: 2 }, { name: "is_nri", label: "Lives abroad (NRI)", type: "checkbox" }, { name: "representative_name", label: "Who acts for them here" }, { name: "representative_phone", label: "That person's mobile", type: "tel" }, { name: "preferred_contact", label: "Prefers", type: "select", required: true, options: CONTACT }, { name: "notes", label: "Notes", type: "textarea" }];

export default function Owners() {
  const nav = useNavigate();
  const { can } = useAuth();
  const { f, set, list } = useListPage("/owners", { q: "", kind: "", sort: "", new: "" }, { ui: ["new"] });
  return (
    <div>
      <PageHeader title="Owners" sub="The people and companies whose property we sell, let or look after.">{can("owners", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-owner-btn">Add an owner</button>}</PageHeader>
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Name, mobile, email or code" /><Pick all="Everyone" value={f.kind} onChange={(kind) => set({ kind })} options={OWNER_KIND} /><Pick name="Order" value={f.sort} onChange={(sort) => set({ sort })} options={options([["", "Newest first"], ["name", "Name"]])} /></Filters>
      <DataTable list={list} testid="owners-table" to={(o) => `/erp/owners/${o.id}`} empty="No owners here." columns={[
        { key: "code", label: "Code", m: "top" }, { key: "name", label: "Name", m: "title", render: (o) => o.name }, { key: "phone", label: "Mobile", render: (o) => phoneText(o.phone) }, { key: "properties", label: "Properties", right: true },
        { key: "kind", label: "Is a", render: (o) => `${OWNER_KIND.find((k) => k.value === o.kind)?.label || "-"}${o.is_nri ? ", abroad" : ""}` }, { key: "has_login", label: "Portal login", render: (o) => (o.has_login ? "Yes" : "No") }]} />
      <FormDialog open={!!f.new} onClose={() => set({ new: "", page: f.page })} title="Add an owner" fields={ownerFields} initial={{ kind: "individual", preferred_contact: "phone" }} onSubmit={async (v, once) => nav(`/erp/owners/${(await post("/owners", v, { once })).id}`)} />
    </div>
  );
}
