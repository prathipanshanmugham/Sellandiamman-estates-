import { inr } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Kpi, Kpis, Load } from "../../shared/view";
import { Title } from "../parts";
import { PayoutTable } from "./parts";

export default function Payouts() {
  const g = useGet("/investor/payouts");
  return <div><Title>Payouts</Title><Load of={g} what="Your payouts">{(rows) => { const sum = (k) => rows.reduce((t, x) => t + x[k], 0); return <><Kpis cols="grid-cols-2 sm:grid-cols-3"><Kpi title="Paid to you" value={inr(sum("net"))} /><Kpi title="TDS" value={inr(sum("tds"))} hint="shown in your Form 26AS" /><Kpi title="Before TDS" value={inr(sum("gross"))} /></Kpis><PayoutTable rows={rows} testid="investor-payouts" /></>; }}</Load></div>;
}
