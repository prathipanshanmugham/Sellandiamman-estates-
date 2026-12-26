import { useState } from "react";
import { Link } from "react-router-dom";
import { del, patch } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { Fields, FormDialog } from "../../shared/form";
import { fmtDate, label, options } from "../../shared/format";
import { useGet, useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Chips, DataTable, Do, Facts, Filters, History, Modal, PageHeader, Pick, SearchBox } from "../../shared/view";
import { docExpiry, openDoc, UploadDocument } from "../parts/Documents";

const KINDS = [["property", "A property", "properties"], ["owner", "An owner", "owners"], ["customer", "A customer", "customers"], ["lease", "A lease", "leases"], ["deal", "A deal", "deals"], ["lead", "An enquiry", "leads"], ["investor", "An investor", "investors"]];

function One({ d, onClose, onChange }) {
  const { can, user } = useAuth();
  const { confirm } = useDialog();
  const g = useGet(`/documents/${d.id}/versions`);
  const [edit, setEdit] = useState(false);
  const w = can("documents", "w");
  const remove = async () => { if (await confirm({ title: "Remove this document?", body: d.original_name, okLabel: "Remove", tone: "danger" }) && await act(() => del(`/documents/${d.id}`), "Removed")) { onChange(); onClose(); } };
  const older = (g.data || []).filter((x) => x.id !== d.id);
  return (
    <Modal open onClose={onClose} title={d.original_name} note={label(d.doc_type)}>
      <Facts cols="grid-cols-2" items={[["Belongs to", d.about_link ? <Link key="a" className="underline" to={d.about_link}>{d.about}</Link> : d.about], ["Added", `${fmtDate(d.created_at)}, ${d.uploaded_by_name || "website"}`], ["Valid until", d.expiry_date ? docExpiry(d) : null], d.notes && ["Note", d.notes]]} />
      {older.length > 0 && <div className="mt-4 border-t border-slate-100 pt-3"><p className="mb-2 text-sm font-medium">Earlier versions</p><History items={older.map((x) => ({ id: x.id, text: `Version ${x.version}`, meta: `${x.uploaded_by_name || "website"} · ${fmtDate(x.created_at)}` }))} /></div>}
      <div className="mt-5 flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
        {w && !d.agreement_id && d.doc_type !== "photo" && (d.uploaded_by === user.id || can("documents", "a")) && <button type="button" className="btn-ghost text-red-700" onClick={remove}>Remove</button>}
        {w && <button type="button" className="btn-line" onClick={() => setEdit(true)}>Edit</button>}
        {d.can_open ? <Do className="btn-dark" onClick={() => openDoc(d)}>Open the file</Do> : <p className="self-center text-xs text-slate-500">Opens only for people who approve KYC.</p>}
      </div>
      <FormDialog open={edit} onClose={() => setEdit(false)} title="Edit" edit initial={d} fields={[{ name: "doc_type", label: "What it is", required: true, max: 40, full: true }, { name: "expiry_date", label: "Valid until", type: "date" }, { name: "notes", label: "Note", max: 500 }]} onSubmit={async (v) => { await patch(`/documents/${d.id}`, v); onChange(); onClose(); }} />
    </Modal>
  );
}

export default function Documents() {
  const { can } = useAuth();
  const { f, set, list } = useListPage("/documents", { q: "", doc_type: "", entity_type: "", expiring: "", new: "" }, { ui: ["new"] });
  const [seen, setSeen] = useState(null);
  const [to, setTo] = useState({ kind: "", id: null });
  const mine = KINDS.filter(([, , m]) => can(m));
  return (
    <div>
      <PageHeader title="Documents" sub="Kept privately. Each time a file is opened it is written down.">{can("documents", "w") && <button type="button" className="btn-dark" onClick={() => { setTo({ kind: "", id: null }); set({ new: "1" }); }}>Add a document</button>}</PageHeader>
      <Chips value={f.expiring ? "1" : ""} onChange={(expiring) => set({ expiring })} testid="doc-expiring" items={[["", "All"], ["1", "Ending within 30 days"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="File name, kind or note" testid="doc-search-input" /><Pick all="Every kind" value={f.doc_type} onChange={(doc_type) => set({ doc_type })} options={options(list.extra.types || [])} /><Pick all="Of everything" value={f.entity_type} onChange={(entity_type) => set({ entity_type })} options={mine.map(([k, t]) => ({ value: k, label: t.replace(/^An? /, "Of a ").replace("Of a owner", "Of an owner").replace("Of a enquiry", "Of an enquiry").replace("Of a investor", "Of an investor") }))} /></Filters>
      <DataTable list={list} onRow={setSeen} testid="all-docs-table" empty="No documents here." columns={[
        { key: "doc_type", label: "Kind", m: "top", render: (d) => label(d.doc_type) }, { key: "original_name", label: "File", m: "title", render: (d) => <span className="[overflow-wrap:anywhere]">{d.original_name}{d.version > 1 && <span className="ml-1 text-xs font-normal text-slate-500">version {d.version}</span>}</span> },
        { key: "about", label: "Belongs to", m: "wide", render: (d) => (d.about_link ? <Link className="hover:underline" to={d.about_link}>{d.about}</Link> : d.about || label(d.entity_type)) }, { key: "created_at", label: "Added", render: (d) => <>{fmtDate(d.created_at)}<span className="block text-xs text-slate-500">{d.uploaded_by_name || "Website"}</span></> }, { key: "expiry_date", label: "Valid until", render: (d) => (d.expiry_date ? docExpiry(d) : "-") }]} />
      {seen && <One d={list.rows.find((x) => x.id === seen.id) || seen} onClose={() => setSeen(null)} onChange={list.reload} />}
      <UploadDocument open={!!f.new} onClose={() => set({ new: "", page: f.page })} kind={to.kind} id={to.id} onDone={list.reload}>
        <Fields values={to} set={(k, v) => setTo((s) => ({ ...s, [k]: v, ...(k === "kind" ? { id: null } : {}) }))} fields={[{ name: "kind", label: "It belongs to", type: "select", required: true, options: mine.map(([k, t]) => [k, t]) }, to.kind && { name: "id", label: "Which one", type: "find", kind: to.kind, required: true }]} />
      </UploadDocument>
    </div>
  );
}
