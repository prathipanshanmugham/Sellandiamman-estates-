// What needs doing now, for the person who is looking.
import { Link } from "react-router-dom";
import { ArrowRight, CalendarDays, FileText, HandCoins, LifeBuoy, Plus, UserPlus } from "lucide-react";
import { post } from "../../shared/api";
import { act } from "../../shared/dialogs";
import { fmtDate, fmtDateTime, fmtDay, fmtMonth, num, today } from "../../shared/format";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Do, Line, Load, PageHeader } from "../../shared/view";
import { useCounts } from "../Layout";

const START = [["leads:w", "/erp/leads?new=1", "Add an enquiry", UserPlus], ["leases", "/erp/collections?tab=rent", "Record rent", HandCoins], ["shortstay:w", "/erp/short-stay?tab=calendar&new=1", "New booking", CalendarDays],
  ["maintenance:w", "/erp/tickets?new=1", "Log a request", LifeBuoy], ["agreements:w", "/erp/agreements/new", "Make an agreement", FileText], ["tasks:w", "/erp/tasks?new=1", "Add a task", Plus]];
const when = (w) => (!w ? "" : w.length === 7 ? fmtMonth(w) : w.length > 10 ? fmtDateTime(w.replace(" ", "T")) : fmtDate(w));

export default function Todo() {
  const { user, can } = useAuth();
  const { refresh } = useCounts();
  const g = useGet("/today");
  const hour = Number(new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", hour12: false }));
  const hello = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const start = START.filter(([r]) => can(...r.split(":"))).slice(0, 4);
  return (
    <div data-testid="todo-page">
      <PageHeader title={`${hello}, ${user.name.split(" ")[0]}`} sub={fmtDay(today())}>
        {can("settings") && <Do className="btn-line btn-sm" busyText="Checking…" onClick={() => act(async () => { const r = await post("/automations/run"); g.reload(); refresh(); return r; }, (r) => `Checked ${num(r.checked)} reminders`)} data-testid="run-reminders-btn">Check reminders now</Do>}
      </PageHeader>
      {start.length > 0 && <div className="mb-5 grid grid-cols-2 gap-2 sm:grid-cols-4">{start.map(([, to, text, Icon]) => <Link key={to} to={to} className="panel flex min-h-12 items-center gap-2.5 px-3 py-2.5 text-sm font-medium text-slate-800 hover:border-slate-400"><Icon size={17} className="shrink-0 text-brand-red" />{text}</Link>)}</div>}
      <Load of={g}>{(list) => (list.length === 0
        ? <div className="panel p-10 text-center" data-testid="todo-empty"><p className="font-heading text-lg font-semibold">All done</p><p className="mt-1 text-sm text-slate-500">Nothing is waiting for you right now.</p></div>
        : <div className="grid items-start gap-4 lg:grid-cols-2">{list.map((x) => (
          <section key={x.key} className={`panel min-w-0 ${x.urgent ? "border-l-4 border-l-brand-red" : ""}`} data-testid={`todo-${x.key}`}>
            <Link to={x.link} className="group flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3"><h2 className="font-heading text-[15px] font-semibold text-slate-900 group-hover:underline">{x.title}</h2><span className="flex shrink-0 items-center gap-1 text-sm font-semibold tabular text-slate-900">{num(x.count)}<ArrowRight size={15} className="text-slate-400" /></span></Link>
            {x.items.length > 0 && <div className="px-4">{x.items.map((i, n) => <Line key={n} to={i.link} title={i.title} sub={i.sub} right={<span className="text-xs text-slate-500">{when(i.when)}</span>} />)}</div>}
          </section>))}</div>)}</Load>
    </div>
  );
}
