// An owner's statement, as staff and the owner both see it.
import { fmtDate, inr, label } from "./format";
import { Badge } from "./view";

export const MINUS = ["repair", "expense"]; // lines that are taken off
export const payoutState = (s) => ({ pending_manual_transfer: "To be paid", paid: `Paid${s.paid_on ? ` ${fmtDate(s.paid_on)}` : ""}`, carried_forward: "Carried to the next one", nothing_due: "Nothing to pay" })[s.payout_status] || label(s.payout_status);
export const PayoutBadge = ({ s }) => <Badge v={s.payout_status} text={payoutState(s)} />;

/** `mine`: said to the owner. */
export function Sums({ s, mine = false }) {
  const rows = [["Rent received", s.rent_collected], ["Our fee", -s.management_fee], [mine ? "Bills collected for you" : "Bills collected for them", s.charges_collected], [mine ? "Short stays, your part" : "Short stays, their share", s.stay_income], ["Repairs", -s.expenses], [mine ? "Costs paid for you" : "Costs paid from their money", -s.owner_paid], ["Left over from the last statement", s.brought_forward]].filter(([, v]) => v);
  const over = s.net_payable < 0;
  return (
    <dl className="text-sm">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-3 border-b border-slate-100 py-1.5"><dt className="text-slate-600">{k}</dt><dd className="tabular">{v < 0 ? `− ${inr(-v)}` : inr(v)}</dd></div>)}
      <div className="flex justify-between gap-3 pt-2 font-semibold"><dt>{mine ? (over ? "Taken from the next statement" : "For you") : over ? "They owe us" : "To pay the owner"}</dt><dd className="tabular" data-testid="statement-net">{inr(Math.abs(s.net_payable))}</dd></div></dl>
  );
}

/** Every line that makes up the amount. mark(line): something in front of it; faded(line): shown pale. */
export function StatementLines({ lines, mark, faded }) {
  return <ul className="divide-y divide-slate-100 rounded-sm border border-slate-200 px-3">{lines.map((x) => (
    <li key={x.id} className={`flex items-start gap-3 py-2 text-sm ${faded?.(x) ? "opacity-50" : ""}`}>{mark?.(x)}
      <span className="min-w-0 flex-1"><span className="block break-words">{x.text}</span><span className="block text-xs text-slate-500">{fmtDate(x.date)}{x.property ? ` · ${x.property}` : ""}{x.fee ? ` · our fee ${inr(x.fee)}` : ""}</span></span><span className="shrink-0 tabular">{MINUS.includes(x.kind) ? `− ${inr(x.amount)}` : inr(x.amount)}</span></li>))}</ul>;
}
