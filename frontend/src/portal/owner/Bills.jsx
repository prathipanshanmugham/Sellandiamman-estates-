import { fmtDate, inr, num } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Badge, DataTable, Load } from "../../shared/view";
import { Empty, Title } from "../parts";

const STATE = { due: ["amber", "Open"], partly_paid: ["amber", "Partly paid"], paid: ["green", "Paid"], waived: ["grey", "Not to pay"] };
export default function OwnerBills() {
  const g = useGet("/portal/bills");
  return (
    <div>
      <Title sub="EB, water and other bills of your tenants. What we collect for you comes with your statement.">Tenants&apos; bills</Title>
      <Load of={g} what="The bills">{(rows) => {
        const late = rows.filter((b) => b.overdue);
        return rows.length ? <>{late.length > 0 && <p className="mb-3 text-sm text-red-700">{late.length === 1 ? "One bill is" : `${num(late.length)} bills are`} late: {inr(late.reduce((t, b) => t + b.balance, 0))}</p>}
          <DataTable testid="owner-bills-table" rows={rows} columns={[{ key: "label", label: "Bill", m: "title", render: (b) => <>{b.label}{b.units != null && <span className="block text-xs text-slate-500">{num(b.units)} units</span>}</> }, { key: "code", label: "Number", m: "top" }, { key: "property_title", label: "Home or shop", m: "wide", render: (b) => <>{b.property_title}<span className="block text-xs text-slate-500">{b.tenant_name}</span></> }, { key: "due_date", label: "By", render: (b) => fmtDate(b.due_date) }, { key: "amount", label: "Amount", right: true, render: (b) => inr(b.amount) }, { key: "mode", label: "Paid to", render: (b) => (b.mode !== "collect" ? "The provider" : b.payee === "owner" ? "Us, for you" : "Us") }, { key: "status", label: "Status", m: "badge", render: (b) => { const [tone, text] = b.overdue ? ["red", "Late"] : STATE[b.status] || ["grey", b.status]; return <Badge v="x" tone={tone} text={text} />; } }]} /></> : <Empty>No bills yet.</Empty>;
      }}</Load>
    </div>
  );
}
