// Files kept with a record: upload, open, share with the customer, replace, remove.
import { useState } from "react";
import { FileText, Upload } from "lucide-react";
import { del, openDocument, patch, upload } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { Fields, FormError, useForm } from "../../shared/form";
import { fmtDate, label, options, today } from "../../shared/format";
import { useSubList } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Do, ErrorBox, Modal, Pager, Section } from "../../shared/view";

const TYPES = { property: ["title_deed", "encumbrance_certificate", "patta", "tax_receipt", "building_plan", "owner_authorization", "inspection_report", "management_agreement", "other"], lease: ["rental_agreement", "inventory", "inspection_report", "police_verification", "kyc", "receipt", "other"],
  owner: ["kyc", "management_agreement", "bank_details", "power_of_attorney", "other"], customer: ["kyc", "address_proof", "income_proof", "agreement", "other"], lead: ["requirement", "other"], deal: ["agreement", "sale_deed", "token_receipt", "loan_papers", "other"],
  investor: ["kyc", "agreement", "statement", "tax", "other"], inv_project: ["report", "valuation", "title_deed", "agreement", "other"], booking: ["guest_id", "receipt", "other"], work_order: ["quote", "bill", "photo", "other"] };
const WHO = { owner: ["property", "owner"], tenant: ["lease", "customer"], buyer: ["deal", "lead", "customer"], investor: ["investor", "inv_project"] };
export const docTypes = (kind) => options(TYPES[kind] || TYPES.lead);

export const openDoc = (d) => act(() => openDocument(`/documents/${d.id}/link`, d.original_name));
export const docExpiry = (d) => d.expiry_date && <span className={d.expiry_date < today() ? "font-medium text-red-700" : ""}>{d.expiry_date < today() ? "Expired" : "Valid until"} {fmtDate(d.expiry_date)}</span>;

export function DocsPanel({ kind, id, title = "Documents", note, className }) {
  const { can, user } = useAuth();
  const { confirm } = useDialog();
  const [add, setAdd] = useState(false);
  const list = useSubList("/documents", { entity_type: kind, entity_id: id, limit: 20 }, { skip: !can("documents") });
  const w = can("documents", "w");
  const share = Object.keys(WHO).filter((x) => WHO[x].includes(kind));
  if (!can("documents")) return null;
  const setShare = (d, who, on) => act(async () => { await patch(`/documents/${d.id}/share`, { with: who, share: on }); await list.reload(); }, on ? `The ${who} can see it now` : `The ${who} no longer sees it`);
  const remove = async (d) => { if (await confirm({ title: "Remove this document?", body: d.original_name, okLabel: "Remove", tone: "danger" })) act(async () => { await del(`/documents/${d.id}`); await list.reload(); }, "Removed"); };
  return (
    <Section title={title} note={note} testid="docs-panel" className={className} actions={w && <button type="button" className="btn-line btn-sm" onClick={() => setAdd(true)} data-testid="upload-doc-btn"><Upload size={14} />Add</button>}>
      {list.error && <ErrorBox error={list.error} onRetry={list.reload} />}
      {!list.rows.length && !list.error && <p className="text-sm text-slate-500">{list.loading ? "Loading…" : "No documents yet."}</p>}
      <ul className="divide-y divide-slate-100">{list.rows.map((d) => (
        <li key={d.id} className="flex items-start gap-3 py-2.5">
          <FileText size={17} className="mt-0.5 shrink-0 text-slate-400" />
          <div className="min-w-0 flex-1">
            {d.can_open ? <Do className="tap text-left text-sm font-medium text-slate-900 hover:underline" onClick={() => openDoc(d)}><span className="break-all">{d.original_name}</span></Do> : <span className="break-all text-sm font-medium text-slate-700">{d.original_name}</span>}
            <p className="text-xs text-slate-500">{label(d.doc_type)}{d.version > 1 ? ` · version ${d.version}` : ""} · {d.uploaded_by_name || "The app"}, {fmtDate(d.created_at)}{d.expiry_date && <> · {docExpiry(d)}</>}{!d.can_open && " · opens only for people who approve KYC"}</p>
            {w && d.doc_type !== "kyc" && share.length > 0 && <div className="mt-1 flex flex-wrap gap-x-4">{share.map((who) => <label key={who} className="tap flex items-center gap-1.5 text-xs text-slate-700"><input type="checkbox" checked={!!d[`share_with_${who}`]} onChange={(e) => setShare(d, who, e.target.checked)} data-testid={`share-${who}-${d.id}`} />The {who} can see it</label>)}</div>}
          </div>
          {w && !d.agreement_id && d.doc_type !== "photo" && (d.uploaded_by === user.id || can("documents", "a")) && <button type="button" className="tap shrink-0 px-1 text-xs text-slate-500 hover:text-red-700" onClick={() => remove(d)}>Remove</button>}
        </li>))}</ul>
      <Pager list={list} />
      <UploadDocument open={add} onClose={() => setAdd(false)} kind={kind} id={id} onDone={list.reload} />
    </Section>
  );
}

export function UploadDocument({ open, onClose, kind, id, onDone, children }) {
  const f = useForm({ file: null, doc_type: "", expiry_date: "", notes: "" });
  const [sent, setSent] = useState(0);
  const close = () => { if (!f.busy) { f.reset({ file: null, doc_type: "", expiry_date: "", notes: "" }); onClose(); } };
  const send = async (e) => {
    e.preventDefault();
    if (!kind || !id) return f.setError(new Error("Choose the record this document belongs to."));
    if (!f.values.doc_type || !f.values.file) return f.setError(new Error("Choose the file and what it is."));
    const { file, ...rest } = f.values;
    const r = await f.send((once) => upload("/documents", { entity_type: kind, entity_id: id, ...rest, file }, { once, onProgress: setSent }));
    if (r) { f.reset({ file: null, doc_type: "", expiry_date: "", notes: "" }); onDone?.(r); onClose(); }
    return undefined;
  };
  return (
    <Modal open={open} onClose={close} title="Add a document">
      <form onSubmit={send} className="space-y-4" data-testid="upload-form">
        {children}
        <Fields values={f.values} set={f.set} fields={[{ name: "file", label: "File", type: "file", required: true, full: true, accept: ".pdf,.jpg,.jpeg,.png,.webp,.docx", hint: "PDF, photo or Word file, up to 20 MB" }, { name: "doc_type", label: "What it is", type: "select", required: true, options: docTypes(kind) }, { name: "expiry_date", label: "Valid until", type: "date" }, { name: "notes", label: "Note", full: true, max: 500 }]} />
        <FormError error={f.error} />
        {f.busy && <div className="h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full bg-slate-900 transition-all" style={{ width: `${Math.round(sent * 100)}%` }} /></div>}
        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4"><button type="button" className="btn-line" onClick={close}>Cancel</button><button className="btn-dark" disabled={f.busy} data-testid="upload-submit">{f.busy ? `Sending ${Math.round(sent * 100)}%` : "Upload"}</button></div>
      </form>
    </Modal>
  );
}
