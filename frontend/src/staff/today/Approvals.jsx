import { Link } from "react-router-dom";
import { post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { recordUrl } from "../../shared/form";
import { fmtDateTime, label } from "../../shared/format";
import { useListPage } from "../../shared/load";
import { Badge, Chips, DataTable, Do, PageHeader } from "../../shared/view";
import { useCounts } from "../Layout";

const KIND = { commission_change: "Commission change", ledger_reversal: "Taking a posting back", credit_note: "Credit note or refund", booking_refund: "Guest refund" };
const about = (a) => recordUrl(a.entity_type, a.entity_id) || (a.entity_type === "ledger_entry" ? "/erp/ledger" : null);

export default function Approvals() {
  const { confirm, ask } = useDialog();
  const { refresh } = useCounts();
  const { f, set, list } = useListPage("/approvals", { status: "pending" });
  const decide = async (a, approve) => {
    const note = approve ? await confirm({ title: "Approve this?", body: `${a.summary}\n\nAsked by ${a.requested_by_name}${a.reason ? `: ${a.reason}` : ""}. It is carried out at once.`, okLabel: "Approve" })
      : await ask({ title: "Say no to this request", body: a.summary, label: "Why (the person who asked will read this)", type: "textarea", okLabel: "Reject", tone: "danger" });
    if (note === false || note === null) return;
    await act(() => post(`/approvals/${a.id}/decide`, { approve, note: approve ? null : note }), approve ? "Approved" : "Rejected");
    list.reload(); refresh();
  };
  return (
    <div>
      <PageHeader title="Approvals" sub="Requests that need a second person: yours to decide, and the ones you asked for." />
      <Chips value={f.status} onChange={(status) => set({ status })} testid="approval-status" items={[["pending", "Waiting"], ["failed", "Could not be done"], ["approved", "Approved"], ["rejected", "Rejected"], ["", "All"]]} />
      <DataTable list={list} testid="approvals-table" empty="Nothing here." columns={[
        { key: "summary", label: "Request", m: "title", render: (a) => (about(a) ? <Link className="hover:underline" to={about(a)}>{a.summary}</Link> : a.summary) },
        { key: "kind", label: "Kind", render: (a) => KIND[a.kind] || label(a.kind) },
        { key: "requested_by_name", label: "Asked by", render: (a) => <>{a.requested_by_name}<span className="block text-xs text-slate-500">{fmtDateTime(a.created_at)}</span></> },
        { key: "reason", label: "Why", m: "wide", render: (a) => a.reason || "-" },
        { key: "status", label: "Status", m: "badge", render: (a) => <Badge v={a.status} /> },
        { key: "do", label: "", render: (a) => (a.can_decide ? <div className="flex gap-2"><Do className="btn-dark btn-sm" onClick={() => decide(a, true)} data-testid="approve-btn">Approve</Do><Do className="btn-line btn-sm" onClick={() => decide(a, false)}>Reject</Do></div>
          : <span className="text-xs text-slate-500">{a.status === "pending" ? "Waiting for a second person" : a.decided_by_name ? `${a.decided_by_name}, ${fmtDateTime(a.decided_at)}${a.decision_note ? `: ${a.decision_note}` : ""}` : ""}</span>) }]} />
    </div>
  );
}
