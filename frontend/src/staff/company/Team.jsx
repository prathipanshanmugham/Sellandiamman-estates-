import { useEffect, useMemo, useRef } from "react";
import { Link } from "react-router-dom";
import { FileDown } from "lucide-react";
import { openFile } from "../../shared/api";
import { phoneText, plural } from "../../shared/format";
import { useFilters, useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, Filters, Load, PageHeader, SearchBox, Section } from "../../shared/view";
import { Avatar, Reach } from "./people";

function Node({ p, under, branch, found }) {
  const kids = under[p.id] || [];
  return (
    <li>
      <div className={`inline-flex w-44 flex-col items-center rounded-sm border bg-white p-3 text-center ${found.has(p.id) ? "border-slate-900 ring-2 ring-slate-900" : "border-slate-200"}`} data-testid={`org-node-${p.id}`}>
        <Avatar p={p} size={44} /><p className="mt-2 text-sm font-semibold leading-tight">{p.name}</p><p className="mt-0.5 text-xs leading-tight text-slate-600">{p.designation || p.role_label}</p><p className="mt-1 text-[11px] text-slate-500">{branch(p)}</p><Reach p={p} className="-mb-1.5 mt-1" />
      </div>
      {kids.length > 0 && <ul>{kids.map((k) => <Node key={k.id} p={k} under={under} branch={branch} found={found} />)}</ul>}
    </li>
  );
}
const Person = ({ p, note }) => (
  <li className="flex items-center gap-3 py-2.5"><Avatar p={p} /><div className="min-w-0 flex-1"><p className="text-sm font-medium text-slate-900">{p.name}</p><p className="text-xs text-slate-500">{p.designation || p.role_label}{note ? ` · ${note}` : ""}</p>{p.phone && <p className="text-xs text-slate-500">{phoneText(p.phone)}</p>}</div><Reach p={p} /></li>
);

export default function Team() {
  const { can } = useAuth();
  const [f, set] = useFilters({ view: "people", q: "" });
  const g = useGet("/team/org");
  const box = useRef(null);
  const people = useMemo(() => [...(g.data?.people || [])].sort((a, b) => a.name.localeCompare(b.name)), [g.data]);
  const names = useMemo(() => Object.fromEntries((g.data?.branches || []).map((b) => [b.id, b.name])), [g.data]);
  const branch = (p) => (p.branch_ids?.length ? p.branch_ids.map((b) => names[b]).filter(Boolean).join(", ") : "All branches");
  const under = useMemo(() => { const k = {}; people.forEach((p) => { if (p.reports_to) (k[p.reports_to] ||= []).push(p); }); return k; }, [people]);
  const q = f.q.trim().toLowerCase();
  const fits = (p) => !q || `${p.name} ${p.designation || ""} ${p.role_label} ${p.department || ""} ${branch(p)} ${p.phone || ""} ${p.email || ""}`.toLowerCase().includes(q);
  const some = people.filter(fits);
  const found = new Set(q ? some.map((p) => p.id) : []);
  // the chart is wider than the screen: it opens at the top person, and moves to the one that was looked for
  useEffect(() => {
    const el = box.current;
    if (!el || f.view !== "chart") return;
    const hit = q && some[0] && el.querySelector(`[data-testid="org-node-${some[0].id}"]`);
    if (hit) hit.scrollIntoView({ block: "center", inline: "center" }); else el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2;
  }, [f.view, g.data, q]); // eslint-disable-line react-hooks/exhaustive-deps
  const boss = (p) => people.find((x) => x.id === p.reports_to)?.name;
  return (
    <div data-testid="team-page">
      <PageHeader title="Team" sub={g.data && `${plural(people.length, "person", "people")} in ${plural(g.data.branches.length, "branch", "branches")}`}>
        <button type="button" className="btn-line" onClick={() => openFile("/team/org.pdf", null, "Organisation chart")} data-testid="org-pdf-btn"><FileDown size={15} />Chart as PDF</button>
        <Link to="/erp/account" className="btn-line" data-testid="edit-my-contact-btn">My details</Link>
      </PageHeader>
      <Chips value={f.view} onChange={(view) => set({ view })} testid="team-view" items={[["people", "People"], ["branches", "By branch"], ["chart", "Who reports to whom"]]} />
      <Filters><SearchBox value={f.q} onChange={(x) => set({ q: x })} placeholder="Name, job, branch or number" className="sm:!w-80" /></Filters>
      <Load of={g}>{(d) => (f.view === "chart" ? <div ref={box} className="panel overflow-x-auto p-4" data-testid="org-chart"><div className="org-tree min-w-max"><ul>{people.filter((p) => !p.reports_to).map((p) => <Node key={p.id} p={p} under={under} branch={branch} found={found} />)}</ul></div></div>
        : f.view === "branches" ? <div className="grid items-start gap-4 lg:grid-cols-2" data-testid="team-branches">
          {d.branches.map((b) => { const staff = some.filter((p) => p.branch_ids?.includes(b.id)); const head = people.find((p) => p.id === b.manager_id); return (
            <Section key={b.id} title={b.name} note={b.address} actions={b.is_head_office && <Badge v="head_office" tone="grey" />}>
              <p className="text-sm text-slate-600">{[b.phone || d.company.phone, b.email || d.company.email].filter(Boolean).join(" · ")}</p>{head && <p className="mt-1 text-sm">Manager: <b>{head.name}</b></p>}
              <ul className="mt-2 divide-y divide-slate-100">{staff.map((p) => <Person key={p.id} p={p} />)}{!staff.length && <li className="py-3 text-sm text-slate-500">{q ? "Nobody here fits." : "Nobody works only here yet."}</li>}</ul>
            </Section>); })}
          <Section title="Across all branches"><ul className="divide-y divide-slate-100">{some.filter((p) => !p.branch_ids?.length).map((p) => <Person key={p.id} p={p} />)}</ul></Section>
        </div>
          : <div className="panel px-4" data-testid="team-directory"><ul className="divide-y divide-slate-100 lg:grid lg:grid-cols-2 lg:gap-x-8 lg:divide-y-0">{some.map((p) => <Person key={p.id} p={p} note={[branch(p), boss(p) && `reports to ${boss(p)}`].filter(Boolean).join(" · ")} />)}{!some.length && <li className="py-8 text-center text-sm text-slate-500">Nobody fits.</li>}</ul></div>)}</Load>
      {can("users", "w") && <p className="mt-4 text-sm text-slate-500">Jobs, branches and who reports to whom are set under <Link to="/erp/users" className="underline">Users & roles</Link>.</p>}
    </div>
  );
}
