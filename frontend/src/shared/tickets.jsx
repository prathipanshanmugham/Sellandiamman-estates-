// A service request as staff and customers both see it: its steps, the conversation, photos and the rating.
import { useRef, useState } from "react";
import { ImagePlus, Paperclip, Send, Star } from "lucide-react";
import { openDocument, post, upload } from "./api";
import { act } from "./dialogs";
import { fmtDateTime, fmtWhen, plural } from "./format";
import { photo } from "./links";
import { Badge } from "./view";

export const STATUS_TEXT = { open: "Received", acknowledged: "Seen by our team", in_progress: "Being worked on", on_hold: "On hold", resolved: "Done", closed: "Closed", cancelled: "Cancelled" };
const STAFF_TEXT = { ...STATUS_TEXT, open: "New", acknowledged: "Seen" };
export const PRIORITY = [["low", "Can wait"], ["medium", "Normal"], ["high", "Soon"], ["urgent", "Urgent: danger, no water or no power"]];
export const priorityText = (p) => ({ low: "Can wait", medium: "Normal", high: "Soon", urgent: "Urgent" })[p] || p;
export const GROUPS = { repair: "Repairs", cleaning: "Cleaning", service: "Services", account: "Account and papers", owner: "For owners", buying: "Buying" };
const STEPS = ["open", "acknowledged", "in_progress", "resolved", "closed"];

export const TicketBadge = ({ status, staff = false, testid }) => <Badge v={status} tone={status === "open" && staff ? "red" : undefined} text={(staff ? STAFF_TEXT : STATUS_TEXT)[status]} testid={testid} />;

export function TicketSteps({ status }) {
  if (status === "cancelled") return <p className="text-sm text-slate-600">This request was cancelled.</p>;
  const now = STEPS.indexOf(status === "on_hold" ? "in_progress" : status);
  return (
    <ol className="grid grid-cols-5 gap-1" data-testid="ticket-steps">{STEPS.map((s, i) => (
      <li key={s} className="min-w-0"><span className={`block h-1.5 rounded-full ${i <= now ? "bg-slate-900" : "bg-slate-200"}`} /><span className={`mt-1.5 block text-[11px] leading-tight sm:text-xs ${i === now ? "font-semibold text-slate-900" : "text-slate-500"}`}>{s === "in_progress" && status === "on_hold" ? "On hold" : STATUS_TEXT[s]}</span></li>))}</ol>
  );
}

/** Our side is on the right for staff, theirs on the right for customers. Notes for staff only are amber. */
export function Talk({ messages, staff = false }) {
  if (!messages?.length) return <p className="text-sm text-slate-500">No messages yet.</p>;
  return (
    <ol className="space-y-3" data-testid="ticket-thread">{messages.map((m) => {
      if (m.kind === "event" || m.kind === "file") return <li key={m.id} className="text-center text-xs text-slate-500">{m.text} · {m.by} · {fmtWhen(m.at)}</li>;
      const ours = m.by_role === "staff";
      const mine = staff ? ours : !ours;
      return (
        <li key={m.id} className={`flex ${mine ? "justify-end" : ""}`}><div className={`max-w-[85%] rounded-md border px-3 py-2 text-sm ${m.internal ? "border-amber-200 bg-amber-50 text-slate-900" : mine ? "border-slate-900 bg-slate-900 text-white" : "border-slate-200 bg-slate-50 text-slate-900"}`}>
          <p className="whitespace-pre-wrap break-words">{m.text}</p><p className={`mt-1 text-[11px] ${mine && !m.internal ? "text-slate-300" : "text-slate-500"}`}>{m.internal && "Only for staff · "}{m.by}{ours && !staff && ", Sellandiamman"} · {fmtDateTime(m.at)}</p></div></li>);
    })}</ol>
  );
}

/** Photos as small pictures, other files by name. link(file): where its address comes from. */
export function TicketFiles({ files, link }) {
  if (!files?.length) return null;
  const open = (f) => act(() => openDocument(link(f), f.original_name));
  return (
    <ul className="mt-4 flex flex-wrap gap-2" data-testid="ticket-files">{files.map((f) => (
      <li key={f.id}>{f.preview ? <button type="button" onClick={() => open(f)} className="block overflow-hidden rounded-sm border border-slate-200" title={f.original_name}><img src={photo(f.preview)} alt={f.original_name} className="h-20 w-20 object-cover" loading="lazy" />{f.internal && <span className="block bg-amber-50 px-1 text-[11px]">Staff</span>}</button>
        : <button type="button" className="btn-line btn-sm max-w-[16rem]" onClick={() => open(f)}><Paperclip size={14} className="shrink-0" /><span className="truncate">{f.original_name}</span>{f.internal && " (staff)"}</button>}</li>))}</ul>
  );
}

/** Writing in a request. path: "/tickets/ID" or "/my/tickets/ID"; notes: staff may write a note only they see. */
export function Reply({ path, to, notes = false, onSent }) {
  const [text, setText] = useState("");
  const [internal, setInternal] = useState(false);
  const [busy, setBusy] = useState("");
  const box = useRef(null);
  const send = async (e) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy("Sending…");
    if (await act(() => post(`${path}/messages`, notes ? { text, internal } : { text }), internal ? "Note kept" : "Sent")) { setText(""); await onSent(); }
    setBusy("");
  };
  const add = async (e) => {
    const files = [...e.target.files]; e.target.value = "";
    let sent = 0;
    for (const file of files) {
      setBusy(files.length > 1 ? `Sending ${sent + 1} of ${files.length}` : "Sending…");
      if (!await act(() => upload(`${path}/files`, { file, ...(internal ? { internal: "true" } : {}) }))) break; // eslint-disable-line no-await-in-loop
      sent += 1;
    }
    setBusy("");
    if (sent) { act(async () => true, `${plural(sent, "file")} added`); onSent(); }
  };
  return (
    <form onSubmit={send} className="mt-4 space-y-2 border-t border-slate-100 pt-4">
      <textarea ref={box} className={`inp ${internal ? "!border-amber-300 !bg-amber-50" : ""}`} rows={3} maxLength={3000} value={text} onChange={(e) => setText(e.target.value)} placeholder={internal ? "A note only staff see" : `Write to ${to}`} aria-label="Message" data-testid="ticket-reply" />
      {notes && <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} data-testid="ticket-internal" />Only for staff</label>}
      <div className="flex items-center justify-between gap-2"><label className={`btn-line btn-sm cursor-pointer ${busy ? "pointer-events-none opacity-60" : ""}`}><ImagePlus size={15} />Add photos<input type="file" multiple accept="image/*,.pdf" className="sr-only" onChange={add} data-testid="ticket-file-input" /></label>
        <button className="btn-dark btn-sm" disabled={!!busy || !text.trim()} data-testid="ticket-send"><Send size={14} />{busy || (internal ? "Keep the note" : "Send")}</button></div>
    </form>
  );
}

export function Stars({ value, onChange, size = 24 }) {
  const [over, setOver] = useState(0);
  return (
    <span className="inline-flex gap-1" role={onChange ? "radiogroup" : "img"} aria-label={onChange ? "Rating" : `${value} of 5 stars`}>{[1, 2, 3, 4, 5].map((n) => {
      const icon = <Star size={size} className={n <= (over || value || 0) ? "fill-amber-400 text-amber-500" : "text-slate-300"} />;
      return onChange ? <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={plural(n, "star")} className="p-1" onMouseEnter={() => setOver(n)} onMouseLeave={() => setOver(0)} onClick={() => onChange(n)} data-testid={`star-${n}`}>{icon}</button> : <span key={n}>{icon}</span>;
    })}</span>
  );
}

/** What the request is about, in groups. */
export function TypePicker({ types, value, onChange, id = "tk-type", required = true, disabled }) {
  return <select id={id} className="inp" value={value || ""} onChange={(e) => onChange(e.target.value)} required={required} disabled={disabled} data-testid="ticket-category"><option value="" disabled>Choose…</option>{[...new Set(types.map((c) => c.group))].map((g) => <optgroup key={g} label={GROUPS[g] || g}>{types.filter((c) => c.group === g).map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}</optgroup>)}</select>;
}
