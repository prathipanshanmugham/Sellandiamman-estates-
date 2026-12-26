// "This month", "This financial year" and so on, or any two dates.
import { useMemo, useState } from "react";
import { addDays, addMonths, monthEnd, today } from "../../shared/format";
import { DateRange, Pick } from "../../shared/view";

export function periods() {
  const t = today();
  const month = t.slice(0, 7);
  const [y, m] = month.split("-").map(Number);
  const fy = m < 4 ? y - 1 : y; // the Indian financial year starts in April
  const quarter = addMonths(month, -((m + 8) % 3));
  const last = addMonths(month, -1);
  return [["month", "This month", `${month}-01`, t], ["last_month", "Last month", `${last}-01`, monthEnd(last)], ["days90", "Last 90 days", addDays(t, -89), t], ["quarter", "This quarter", `${quarter}-01`, t], ["year", "This financial year", `${fy}-04-01`, t], ["last_year", "Last financial year", `${fy - 1}-04-01`, `${fy}-03-31`]];
}
export const startOf = (key) => { const p = periods().find((x) => x[0] === key); return { frm: p[2], to: p[3] }; };

/** `all`: no dates at all is a choice too. children: more choices beside it. */
export function Period({ frm, to, onChange, all, children }) {
  const list = useMemo(periods, []);
  const [own, setOwn] = useState(false);
  const known = !frm && !to && all ? "all" : list.find((p) => p[2] === frm && p[3] === to)?.[0];
  const now = own || !known ? "own" : known;
  const pick = (k) => { setOwn(k === "own"); if (k === "all") onChange({ frm: "", to: "" }); else if (k !== "own") onChange(startOf(k)); };
  return (
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <Pick value={now} onChange={pick} name="Period" options={[...(all ? [{ value: "all", label: "All dates" }] : []), ...list.map((p) => ({ value: p[0], label: p[1] })), { value: "own", label: "Other dates" }]} testid="period" />
      <div className={now === "own" ? "w-full sm:w-auto" : "hidden sm:block"}><DateRange frm={frm} to={to} onChange={(r) => (all || (r.frm && r.to)) && onChange(r)} /></div>
      {children}
    </div>
  );
}
