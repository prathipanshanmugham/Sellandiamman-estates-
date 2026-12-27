import { useState } from "react";
import { fmtDateTime, label, options } from "../../shared/format";
import { useGet, useListPage } from "../../shared/load";
import { Finder } from "../../shared/form";
import { DataTable, DateRange, Facts, Filters, Modal, PageHeader, Pick, SearchBox } from "../../shared/view";

const words = (v) => (v == null || v === "" ? "-" : typeof v === "object" ? JSON.stringify(v) : String(v));

export default function Audit() {
  const { f, set, list } = useListPage("/audit", { entity: "", user_id: "", action: "", frm: "", to: "" });
  const areas = useGet("/audit/areas");
  const [seen, setSeen] = useState(null);
  return (
    <div>
      <PageHeader title="Activity log" sub="Sign-ins, important changes, downloads and refused actions. Nothing here can be changed." />
      <Filters>
        <Pick all="Every area" value={f.entity} onChange={(entity) => set({ entity })} options={options(areas.data || [])} testid="audit-entity-filter" />
        <div className="sm:w-52"><Finder kind="staff" value={f.user_id} placeholder="Everybody" onChange={(user_id) => set({ user_id })} /></div>
        <SearchBox value={f.action} onChange={(action) => set({ action: action.trim().replace(/\s+/g, "_") })} placeholder="What was done" />
        <DateRange frm={f.frm} to={f.to} onChange={set} />
      </Filters>
      <DataTable list={list} onRow={setSeen} testid="audit-table" columns={[
        { key: "at", label: "When", m: "top", render: (a) => fmtDateTime(a.at) }, { key: "action", label: "What", m: "title", render: (a) => <span className={a.action === "permission_denied" ? "text-red-700" : ""}>{label(a.action)}</span> },
        { key: "user_name", label: "Who", render: (a) => a.user_name || "Website visitor" }, { key: "role", label: "Role", render: (a) => label(a.role) }, { key: "entity", label: "Area", render: (a) => label(a.entity) },
        { key: "details", label: "Details", m: "hide", render: (a) => <span className="line-clamp-2 max-w-md break-all text-xs text-slate-500">{Object.entries(a.details || {}).map(([k, v]) => `${label(k)}: ${words(v)}`).join(" · ")}</span> }]} />
      <Modal open={!!seen} onClose={() => setSeen(null)} title={label(seen?.action)} note={seen && `${seen.user_name || "Website visitor"} · ${fmtDateTime(seen.at)}`}>
        {seen && <Facts cols="grid-cols-1" items={[["Area", label(seen.entity)], ["Record", seen.entity_id], ...Object.entries(seen.details || {}).map(([k, v]) => [label(k), <span key={k} className="break-all">{words(v)}</span>])]} />}
      </Modal>
    </div>
  );
}
