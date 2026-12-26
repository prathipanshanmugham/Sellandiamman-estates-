import { Link } from "react-router-dom";
import { fmtDate, inr, label, num, today } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Badge, DataTable, Kpi, Kpis, Load } from "../../shared/view";
import { Empty, Title } from "../parts";

const REAL = ["confirmed", "checked_in", "completed"];
const STATE = { confirmed: ["blue", "Booked"], checked_in: ["green", "Guest is there"], completed: ["grey", "Over"], no_show: ["grey", "Did not come"], cancelled: ["grey", "Cancelled"] };
export default function OwnerStays() {
  const g = useGet("/portal/bookings");
  return (
    <div>
      <Title sub="Guests who stay by the night">Short stays</Title>
      <Load of={g} what="The stays">{(rows) => {
        if (!rows.length) return <Empty>No guests yet. A furnished home can earn more by the night than with one tenant. <Link to="/owner/requests?new=1" className="underline">Ask us</Link> whether yours would suit.</Empty>;
        const real = rows.filter((b) => REAL.includes(b.status));
        return <><Kpis cols="grid-cols-2 sm:grid-cols-3"><Kpi title="Nights sold" value={num(real.reduce((t, b) => t + b.nights, 0))} /><Kpi title="For you" value={inr(real.reduce((t, b) => t + b.owner_payout, 0))} hint="after the platform and our fee" /><Kpi title="Guests to come" value={rows.filter((b) => b.status === "confirmed" && b.check_in >= today()).length} /></Kpis>
          <DataTable testid="owner-stays-table" rows={rows} columns={[{ key: "property_title", label: "Home", m: "title" }, { key: "code", label: "Number", m: "top" }, { key: "check_in", label: "Dates", m: "wide", render: (b) => `${fmtDate(b.check_in)} to ${fmtDate(b.check_out)} (${b.nights})` }, { key: "platform", label: "Through", render: (b) => label(b.platform) }, { key: "gross", label: "Guest pays", right: true, render: (b) => inr(b.gross) }, { key: "owner_payout", label: "For you", right: true, render: (b) => inr(b.owner_payout) }, { key: "status", label: "Status", m: "badge", render: (b) => { const [tone, text] = STATE[b.status] || ["grey", label(b.status)]; return <Badge v="x" tone={tone} text={text} />; } }]} /></>;
      }}</Load>
    </div>
  );
}
