import { useNavigate } from "react-router-dom";
import { post } from "../../shared/api";
import { FormDialog, useWindow } from "../../shared/form";
import { inr, inrShort, plural, today } from "../../shared/format";
import { useGet, useListPage, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { DataTable, Filters, Kpi, Kpis, PageHeader, SearchBox, Tabs } from "../../shared/view";
import { pct, PROJECT_KINDS, word } from "../../shared/projects";
import { CoverPick, investorFields, KINDS, KycBadge, projectFields, ProjectBadge } from "./investing";

export default function Investors() {
  const nav = useNavigate();
  const { can } = useAuth();
  const win = useWindow();
  const branches = useShared("/branches", []);
  const { f, set, list } = useListPage("/investors", { tab: "investors", q: "" }, { ui: ["tab"] });
  const projects = useGet("/inv-projects");
  const all = projects.data || [];
  const sum = (k) => all.reduce((t, p) => t + p[k], 0);
  const w = can("investors", "w");
  return (
    <div>
      <PageHeader title="Investors" sub="People who put money in our projects. Their money is kept apart from ours.">
        {w && <><button type="button" className="btn-line" onClick={() => win.open("project")} data-testid="new-project-btn">New project</button><button type="button" className="btn-dark" onClick={() => win.open("investor")} data-testid="new-investor-btn">New investor</button></>}
      </PageHeader>
      {all.length > 0 && <Kpis><Kpi title="Money invested now" value={inrShort(sum("capital"))} /><Kpi title="Worth now" value={inrShort(sum("current_value"))} hint={sum("capital") > 0 ? `${pct((sum("current_value") / sum("capital") - 1) * 100)} above that` : undefined} /><Kpi title="Paid out so far" value={inrShort(sum("distributed"))} /><Kpi title="Projects" value={all.length} /></Kpis>}
      <Tabs value={f.tab} onChange={(tab) => set({ tab })} testid="tab" items={[["investors", "Investors"], ["projects", "Projects"]]} />
      {f.tab === "projects" ? (
        <DataTable testid="projects-table" rows={projects.data} loading={projects.loading} list={projects.error ? { rows: [], error: projects.error, reload: projects.reload, total: 0, page: 1 } : undefined} to={(p) => `/erp/investors/projects/${p.id}`} empty="No projects yet." columns={[
          { key: "code", label: "Number", m: "top" }, { key: "name", label: "Project", m: "title" }, { key: "kind", label: "Kind", render: (p) => word(PROJECT_KINDS, p.kind) }, { key: "city", label: "Place", render: (p) => [p.locality, p.city].filter(Boolean).join(", ") },
          { key: "raised", label: "Raised", m: "wide", render: (p) => <span className="block min-w-[9rem]"><span className="text-xs">{inrShort(p.raised)} of {inrShort(p.target_raise)}</span><span className="mt-1 block h-1.5 rounded-sm bg-slate-100"><span className="block h-1.5 rounded-sm bg-slate-900" style={{ width: `${Math.min(100, (p.raised / p.target_raise) * 100)}%` }} /></span></span> },
          { key: "investors", label: "Investors", right: true }, { key: "current_value", label: "Worth now", right: true, render: (p) => inrShort(p.current_value) }, { key: "distributed", label: "Paid out", right: true, render: (p) => inrShort(p.distributed) }, { key: "xirr", label: "Return a year", right: true, render: (p) => pct(p.xirr) }, { key: "status", label: "Status", m: "badge", render: (p) => <ProjectBadge p={p} /> }]} />
      ) : <>
        <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Name, mobile, email or number" className="sm:!w-80" /></Filters>
        <DataTable list={list} testid="investors-table" to={(i) => `/erp/investors/${i.id}`} empty="No investors here." columns={[
          { key: "code", label: "Number", m: "top" }, { key: "name", label: "Investor", m: "title" }, { key: "kind", label: "Kind", render: (i) => word(KINDS, i.kind) }, { key: "city", label: "Place" }, { key: "in", label: "Invested", right: true, render: (i) => inrShort(i.totals.active_invested) }, { key: "now", label: "Worth now", right: true, render: (i) => inrShort(i.totals.current_value) }, { key: "paid", label: "Paid out", right: true, render: (i) => inrShort(i.totals.distributions) }, { key: "xirr", label: "Return a year", right: true, render: (i) => pct(i.totals.xirr) }, { key: "kyc_status", label: "KYC", m: "badge", render: (i) => <KycBadge i={i} /> }]} />
      </>}
      <FormDialog {...win.is("investor")} title="New investor" initial={{ kind: "individual" }} fields={investorFields()} onSubmit={async (v, once) => { const r = await post("/investors", v, { once }); nav(`/erp/investors/${r.id}`); }} />
      <FormDialog {...win.is("project")} title="New project" initial={{ kind: "rental_income", status: "open", start_date: today(), horizon_months: 36, min_ticket: 500000 }} fields={projectFields(branches)} onSubmit={async (v, once, all) => { const r = await post("/inv-projects", { ...v, cover_image: all.cover_image || null }, { once }); nav(`/erp/investors/projects/${r.id}`); }}>{(v, change) => <><CoverPick v={v} change={change} />{v.target_raise > 0 && v.min_ticket > 0 && <p className="text-sm text-slate-600">{inr(v.target_raise)} is {plural(Math.ceil(v.target_raise / v.min_ticket), "investor")} at the least amount.</p>}</>}</FormDialog>
    </div>
  );
}
