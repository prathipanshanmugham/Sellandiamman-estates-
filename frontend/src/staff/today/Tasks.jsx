import { useState } from "react";
import { del, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, recordUrl } from "../../shared/form";
import { fmtDate, fmtDateTime, label, options, today } from "../../shared/format";
import { useGet, useListPage } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Do, Facts, Filters, History, Load, Modal, PageHeader, Pick, SearchBox } from "../../shared/view";
import { Link } from "react-router-dom";
import { useCounts } from "../Layout";

const KINDS = options(["general", "follow_up", "documentation", "inspection", "maintenance", "cleaning", "accounts"]);
const FIELDS = [{ name: "title", label: "What needs doing", required: true, full: true, max: 200 }, { name: "assigned_to", label: "Who", type: "find", kind: "staff" }, { name: "due_date", label: "By when", type: "date" },
  { name: "priority", label: "Priority", type: "select", required: true, options: options(["low", "medium", "high", "urgent"]) }, { name: "kind", label: "Kind", type: "select", required: true, options: KINDS }, { name: "description", label: "Details", type: "textarea" }];

export default function Tasks() {
  const { can, user } = useAuth();
  const { refresh } = useCounts();
  const { f, set, list } = useListPage("/tasks", { status: "open", mine: "", kind: "", q: "", open: "", new: "" }, { ui: ["open", "new"], every: { status: "all" } });
  const again = () => { list.reload(); refresh(); };
  const done = (t) => act(async () => { await patch(`/tasks/${t.id}`, { status: t.status === "done" ? "open" : "done" }); again(); }, t.status === "done" ? "Open again" : "Done");
  return (
    <div>
      <PageHeader title="Tasks">{can("tasks", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="add-task-btn">Add a task</button>}</PageHeader>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="task-status" items={[["open", "To do"], ["today", "Today"], ["overdue", "Late", list.extra.overdue], ["done", "Done"], ["all", "All"]]} />
      <Filters>
        <SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Find a task" />
        <Pick all="Every kind" value={f.kind} onChange={(kind) => set({ kind })} options={KINDS} />
        <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={!!f.mine} onChange={(e) => set({ mine: e.target.checked ? "1" : "" })} /> Only mine</label>
      </Filters>
      <DataTable list={list} onRow={(t) => set({ open: t.id, page: f.page })} testid="tasks-table" empty={f.status === "open" ? "Nothing to do. Well done." : "No tasks here."} columns={[
        { key: "title", label: "Task", m: "title", render: (t) => <span className={t.status === "done" ? "text-slate-500 line-through" : ""}>{t.title}</span> },
        { key: "assigned_name", label: "Who", render: (t) => t.assigned_name || <span className="text-amber-700">Nobody yet</span> },
        { key: "due_date", label: "By", render: (t) => (t.due_date ? <span className={t.status !== "done" && t.due_date < today() ? "font-medium text-red-700" : ""}>{fmtDate(t.due_date)}</span> : "-") },
        { key: "priority", label: "Priority", m: "badge", render: (t) => <Badge v={t.priority} /> },
        { key: "kind", label: "Kind", render: (t) => label(t.kind) },
        { key: "do", label: "", render: (t) => can("tasks", "w") && <Do className="btn-line btn-sm" onClick={() => done(t)} data-testid="task-done-btn">{t.status === "done" ? "Open again" : "Mark as done"}</Do> }]} />
      <FormDialog open={!!f.new} onClose={() => set({ new: "", page: f.page })} title="Add a task" fields={FIELDS} initial={{ priority: "medium", kind: "general", assigned_to: user.id }} onSubmit={async (v, once) => { await post("/tasks", v, { once }); again(); }} />
      {f.open && <Task id={f.open} onClose={() => set({ open: "", page: f.page })} onChange={again} />}
    </div>
  );
}

function Task({ id, onClose, onChange }) {
  const g = useGet(`/tasks/${id}`);
  const { can, user } = useAuth();
  const { confirm } = useDialog();
  const [edit, setEdit] = useState(false);
  const [text, setText] = useState("");
  const save = (body, said) => act(async () => { await patch(`/tasks/${id}`, body); await g.reload(); onChange(); }, said);
  const remove = async (t) => { if (await confirm({ title: "Delete this task?", body: t.title, okLabel: "Delete", tone: "danger" })) { if (await act(() => del(`/tasks/${id}`), "Deleted")) { onChange(); onClose(); } } };
  return (
    <Modal open onClose={onClose} title={g.data?.title || "Task"}>
      <Load of={g} what="This task" compact>{(t) => (
        <div className="space-y-4">
          <Facts items={[["Who", t.assigned_name || "Nobody yet"], ["By", fmtDate(t.due_date)], ["Status", <Badge key="s" v={t.status} />], ["Priority", label(t.priority)], ["Kind", label(t.kind)], ["Added by", t.created_by_name || "The app"],
            t.related_id && ["About", <Link key="l" className="underline" to={recordUrl(t.related_type, t.related_id) || "#"}>Open the {label(t.related_type).toLowerCase()}</Link>]]} />
          {t.description && <p className="whitespace-pre-line text-sm text-slate-700">{t.description}</p>}
          <History items={(t.comments || []).map((c) => ({ text: c.text, meta: `${c.by} · ${fmtDateTime(c.at)}` })).reverse()} empty="No comments yet." />
          {can("tasks", "w") && <>
            <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); if (text.trim() && await save({ comment: text.trim() }, "Comment added")) setText(""); }}><input className="inp" value={text} onChange={(e) => setText(e.target.value)} placeholder="Write a comment" aria-label="Comment" /><button className="btn-line shrink-0" disabled={!text.trim()}>Add</button></form>
            <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
              {(t.created_by === user.id || can("users")) && <button type="button" className="btn-ghost text-red-700" onClick={() => remove(t)}>Delete</button>}
              <button type="button" className="btn-line" onClick={() => setEdit(true)}>Edit</button>
              {t.status === "open" && <Do onClick={() => save({ status: "in_progress" }, "Started")}>Start</Do>}
              <Do className="btn-dark" onClick={() => save({ status: t.status === "done" ? "open" : "done" }, t.status === "done" ? "Open again" : "Done")}>{t.status === "done" ? "Open again" : "Mark as done"}</Do>
            </div></>}
          <FormDialog open={edit} onClose={() => setEdit(false)} title="Edit the task" edit fields={FIELDS.filter((x) => x.name !== "kind").map((x) => (x.name === "assigned_to" ? { ...x, text: t.assigned_name } : x))} initial={t} onSubmit={async (v) => { await patch(`/tasks/${id}`, v); await g.reload(); onChange(); }} />
        </div>)}</Load>
    </Modal>
  );
}
