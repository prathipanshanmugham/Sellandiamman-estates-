import { FileDown } from "lucide-react";
import { openFile } from "../../shared/api";
import { fmtDate, fmtMonth, thisMonth } from "../../shared/format";
import { useFilters, useGet } from "../../shared/load";
import { PayoutBadge, StatementLines, Sums } from "../../shared/statement";
import { Load, Section } from "../../shared/view";
import { Empty, Title } from "../parts";

function Month({ month }) {
  const g = useGet(`/portal/statements/${month}`);
  return (
    <Load of={g} what="This statement">{(s) => (
      <Section title={fmtMonth(month)} testid="owner-statement" actions={s.settled ? <PayoutBadge s={s.settled} /> : <span className="text-xs text-slate-500">{month >= thisMonth() ? "The month is not over" : "Not settled yet"}</span>}>
        <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]"><div>{s.lines.length ? <StatementLines lines={s.lines} /> : <p className="text-sm text-slate-500">Nothing was received or spent.</p>}</div>
          <div><Sums s={s} mine /><p className="mt-3 text-xs text-slate-500">{s.settled ? `${s.settled.code}, made on ${fmtDate(s.settled.created_at)}${s.settled.payout_reference ? `. Bank reference ${s.settled.payout_reference}` : ""}` : "This can still change until we settle the month."}</p>
            <button type="button" className="btn-line btn-sm mt-3" onClick={() => openFile(`/portal/statements/${month}/pdf`, null, `Statement ${month}`)} data-testid="owner-statement-pdf"><FileDown size={14} />PDF</button></div></div>
      </Section>)}</Load>
  );
}
export default function OwnerStatements() {
  const g = useGet("/portal/statements");
  const [f, set] = useFilters({ month: "" });
  return (
    <div>
      <Title sub="What came in, what went out, and what is yours">Statements</Title>
      <Load of={g} what="Your statements">{(d) => {
        if (!d.months.length) return <Empty>No rent received yet, so there is no statement.</Empty>;
        // open the newest one that is settled, not the month that has just begun
        const month = d.months.includes(f.month) ? f.month : d.settled[0]?.month || d.months[0];
        return <div className="space-y-4"><div className="no-scrollbar -mx-4 flex gap-2 overflow-x-auto px-4 sm:mx-0 sm:flex-wrap sm:px-0" data-testid="owner-statement-month">{d.months.map((m) => <button key={m} type="button" className={`chip shrink-0 ${m === month ? "chip-on" : ""}`} aria-pressed={m === month} onClick={() => set({ month: m })}>{fmtMonth(m)}</button>)}</div><Month key={month} month={month} /></div>;
      }}</Load>
    </div>
  );
}
