import { openDocument } from "../shared/api";
import { act } from "../shared/dialogs";
import { fmtDate, label, today } from "../shared/format";
import { useGet } from "../shared/load";
import { DataTable, Do, Load } from "../shared/view";
import { Empty, Title } from "./parts";

export default function Documents({ note, empty, children }) {
  const g = useGet("/my/documents");
  return (
    <div className="space-y-6">
      <Title sub={note}>Documents</Title>
      {children}
      <Load of={g} what="Your documents">{(rows) => (rows.length ? <DataTable testid="portal-documents" rows={rows} columns={[{ key: "original_name", label: "File", m: "title" }, { key: "doc_type", label: "What it is", m: "top", render: (d) => label(d.doc_type) }, { key: "created_at", label: "Added", render: (d) => fmtDate(d.created_at) }, { key: "expiry_date", label: "Valid until", render: (d) => (d.expiry_date ? <span className={d.expiry_date < today() ? "text-red-700" : ""}>{fmtDate(d.expiry_date)}</span> : "-") }, { key: "open", label: "", render: (d) => <Do className="btn-line btn-sm" onClick={() => act(() => openDocument(`/my/documents/${d.id}/link`, d.original_name))}>Open</Do> }]} /> : <Empty>{empty}</Empty>)}</Load>
    </div>
  );
}
