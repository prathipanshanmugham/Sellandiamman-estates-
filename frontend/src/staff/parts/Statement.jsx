// An owner's money for a month: every line that makes up the amount to pay, before and after it is settled.
import { useState } from "react";
import { FileDown } from "lucide-react";
import { openFile, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { fmtDate, fmtMonth, inr } from "../../shared/format";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { MINUS, PayoutBadge, StatementLines, Sums } from "../../shared/statement";
import { Do, Load } from "../../shared/view";

/** ownerId and month; onDone after it was settled. */
export function OwnerStatement({ ownerId, ownerName, month, onDone }) {
  const { can } = useAuth();
  const { confirm } = useDialog();
  const g = useGet(`/owners/${ownerId}/statement`, { month });
  const [out, setOut] = useState([]);
  const w = can("leases", "w") || can("finance", "w");
  const flip = (id) => setOut((o) => (o.includes(id) ? o.filter((x) => x !== id) : [...o, id]));
  const settle = async (s, net) => {
    const more = net > 0 ? `${inr(net)} is then waiting to be paid to ${ownerName}.` : net < 0 ? `Costs are ${inr(-net)} more than the money received. That goes into the next statement.` : "Nothing is to be paid.";
    if (!await confirm({ title: `Settle ${fmtMonth(month)} for ${ownerName}?`, body: `${more}\n\nOur fee is ${inr(s.management_fee)}. ${out.length ? "The lines you left out wait for the next statement." : ""}`, okLabel: "Settle it" })) return;
    const r = await act(() => post(`/owners/${ownerId}/statement/settle`, { month, leave_out: out }), "Settled");
    if (r) { setOut([]); await g.reload(); onDone?.(r); }
  };
  return (
    <Load of={g} compact>{(s) => {
      if (!s.lines.length && !s.settled && !s.brought_forward) return <p className="py-3 text-sm text-slate-500">Nothing was received or spent up to the end of {fmtMonth(month)}{s.lines.length ? "" : ", or a later month is already settled"}.</p>;
      const kept = s.lines.filter((x) => !out.includes(x.id));
      const sum = (fn) => kept.reduce((t, x) => t + fn(x), 0);
      const now = s.settled || !out.length ? s : { ...s, rent_collected: sum((x) => (x.kind === "rent" ? x.amount : 0)), management_fee: sum((x) => x.fee), charges_collected: sum((x) => (x.kind === "bill" ? x.amount : 0)), stay_income: sum((x) => (x.kind === "stay" ? x.amount : 0)), expenses: sum((x) => (x.kind === "repair" ? x.amount : 0)), owner_paid: sum((x) => (x.kind === "expense" ? x.amount : 0)), net_payable: s.brought_forward + sum((x) => (MINUS.includes(x.kind) ? -x.amount : x.amount - x.fee)) };
      return (
        <div className="space-y-4" data-testid="owner-statement">
          {s.settled && <p className="flex flex-wrap items-center gap-2 text-sm"><PayoutBadge s={s.settled} />{s.settled.code}, settled {fmtDate(s.settled.created_at)} by {s.settled.by_name}{s.settled.payout_reference && `, ref ${s.settled.payout_reference}`}</p>}
          {s.lines.length > 0 && <StatementLines lines={s.lines} faded={(x) => out.includes(x.id)} mark={!s.settled && w ? (x) => <input type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={!out.includes(x.id)} onChange={() => flip(x.id)} aria-label={`Include ${x.text}`} /> : undefined} />}
          {!s.settled && w && s.lines.length > 1 && <p className="hint">Take the tick off to keep a line for the next statement, for example when it was already paid by hand.</p>}
          <Sums s={now} />
          <div className="flex flex-wrap gap-2">
            {!s.settled && w && <Do className="btn-dark" disabled={!kept.length && !s.brought_forward} onClick={() => settle(now, Math.round(now.net_payable * 100) / 100)} data-testid="settle-statement-btn">Settle {fmtMonth(month)}</Do>}
            <button type="button" className="btn-line" onClick={() => openFile(`/owners/${ownerId}/statement.pdf`, { month }, `Statement ${ownerName} ${month}`)} data-testid="statement-pdf-btn"><FileDown size={15} />{s.settled ? "PDF" : "Draft as PDF"}</button>
          </div>
        </div>);
    }}</Load>
  );
}
