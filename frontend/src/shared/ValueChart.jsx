import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtMonth, inr, inrShort } from "./format";

/** What an investor's holdings were worth at the end of each month, beside the money put in and the payouts received. */
export default function ValueChart({ series, height = 240 }) {
  if (!(series?.length > 1)) return <p className="text-sm text-slate-500">The chart starts after the first month.</p>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={series.map((s) => ({ ...s, m: fmtMonth(s.month) }))} margin={{ left: 0, right: 8 }}>
        <CartesianGrid stroke="#f1f5f9" vertical={false} /><XAxis dataKey="m" tick={{ fontSize: 11 }} minTickGap={24} /><YAxis tick={{ fontSize: 11 }} tickFormatter={inrShort} width={64} />
        <Tooltip formatter={(v) => inr(v)} /><Legend wrapperStyle={{ fontSize: 12 }} />
        <Area dataKey="value" name="Worth" stroke="#0f172a" fill="#0f172a" fillOpacity={0.12} isAnimationActive={false} />
        <Area dataKey="invested" name="Money put in" stroke="#94a3b8" fill="none" strokeDasharray="4 3" isAnimationActive={false} />
        <Area dataKey="distributions" name="Payouts so far" stroke="#15803d" fill="#15803d" fillOpacity={0.08} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}
