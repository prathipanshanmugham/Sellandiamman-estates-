import { fmtDate, inr } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Badge, DataTable, Section } from "../../shared/view";
import { RequestList } from "../Requests";

const STATE = { open: ["amber", "To be planned"], assigned: ["blue", "Planned"], in_progress: ["blue", "Being done"], completed: ["green", "Done"], closed: ["green", "Done"], cancelled: ["grey", "Cancelled"] };
export default function OwnerRequests() {
  const g = useGet("/portal/work-orders");
  return (
    <RequestList base="/owner/requests" note="Repairs, a new tenant, a change of rent, papers. What your tenants report is here too.">
      {g.data?.length > 0 && <div className="mt-6"><Section title="Repairs and what they cost" testid="owner-work-orders"><DataTable testid="owner-requests-table" rows={g.data} columns={[{ key: "title", label: "Repair", m: "title" }, { key: "code", label: "Number", m: "top" }, { key: "property_title", label: "Home or shop" }, { key: "completed_on", label: "Done on", render: (w) => (w.completed_on ? fmtDate(w.completed_on) : w.due_date ? `planned ${fmtDate(w.due_date)}` : "-") }, { key: "cost", label: "Cost", right: true, render: (w) => (w.charge_to !== "owner" ? "Not for you to pay" : w.actual_cost != null ? inr(w.actual_cost) : w.quote_amount != null ? `about ${inr(w.quote_amount)}` : "-") }, { key: "status", label: "Status", m: "badge", render: (w) => { const [tone, text] = STATE[w.status] || ["grey", w.status]; return <Badge v="x" tone={tone} text={text} />; } }]} /></Section></div>}
    </RequestList>
  );
}
