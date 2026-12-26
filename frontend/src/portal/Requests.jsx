// Asking us for something, and following it: the same for every kind of customer.
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ChevronLeft } from "lucide-react";
import { errMsg, post, upload } from "../shared/api";
import { act, useDialog } from "../shared/dialogs";
import { FormDialog } from "../shared/form";
import { fmtDate, fmtDateTime, fmtWhen, options, plural } from "../shared/format";
import { useFilters, useGet, useShared } from "../shared/load";
import { GROUPS, PRIORITY, Reply, Stars, STATUS_TEXT, Talk, TicketBadge, TicketFiles, TicketSteps } from "../shared/tickets";
import { Do, Load, Section } from "../shared/view";
import { Empty, Title } from "./parts";

const OPEN = ["open", "acknowledged", "in_progress", "on_hold"];

/** preset: {category, property_id, title}. onSent(request) after it was sent. */
export function NewRequest({ open, onClose, preset = {}, entry = true, onSent }) {
  const o = useShared(open ? "/my/ticket-options" : null, null);
  const { notice } = useDialog();
  if (!open || !o) return null;
  const homes = o.properties;
  return (
    <FormDialog open onClose={onClose} title="Ask us for something" submitLabel="Send" initial={{ priority: "medium", property_id: homes.length === 1 ? homes[0].id : "", ...preset }}
      fields={[{ name: "category", label: "What is it about?", type: "select", required: true, full: true, options: o.categories.map((c) => ({ value: c.key, label: c.label, group: GROUPS[c.group] || c.group })) },
        homes.length > 1 && { name: "property_id", label: "Which home or shop?", type: "select", empty: "None in particular", full: true, options: homes.map((p) => [p.id, `${p.title}, ${p.locality || p.city}`]) },
        { name: "title", label: "In a few words", required: true, full: true, max: 160, placeholder: "The kitchen tap is leaking" }, { name: "description", label: "Tell us more", type: "textarea", max: 3000, placeholder: "Where exactly, since when" },
        { name: "priority", label: "How soon?", type: "select", required: true, options: options(PRIORITY) }, { name: "preferred_time", label: "Best time to come or call", max: 120, placeholder: "Weekdays after 6 pm" },
        { name: "files", label: "Photos", type: "file", accept: "image/*,.pdf", multiple: true, full: true, hint: "Up to 5. A photo helps us send the right person." }, entry && { name: "permission_to_enter", label: "You may go in with the spare key when nobody is home", type: "checkbox" }].filter(Boolean)}
      onSubmit={async ({ files, ...v }, once) => {
        const r = await post("/my/tickets", { ...v, permission_to_enter: !!v.permission_to_enter }, { once });
        let left = "";
        for (const file of (files || []).slice(0, 5)) { try { await upload(`/my/tickets/${r.id}/files`, { file }); } catch (e) { left = errMsg(e); } } // eslint-disable-line no-await-in-loop
        if (left) notice({ title: "Sent, but a photo is missing", body: `${left} Your request reached us. You can add the photo in the conversation.` });
        onSent(r);
      }} />
  );
}

export function RequestList({ base, note, entry = true, children }) {
  const nav = useNavigate();
  const g = useGet("/my/tickets");
  const [f, set] = useFilters({ new: "", kind: "", property: "" });
  const card = (r) => (
    <Link key={r.id} to={`${base}/${r.id}`} className="panel block p-4 hover:border-slate-400" data-testid={`request-${r.code}`}>
      <div className="flex items-start justify-between gap-3"><p className="min-w-0 flex-1 break-words font-medium text-slate-900">{r.unread_customer && r.can_reply && <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-red-600 align-middle" aria-label="New answer" />}{r.title}</p><span className="shrink-0"><TicketBadge status={r.status} /></span></div>
      <p className="mt-1 text-xs text-slate-500">{[r.category_label, r.property_title, !r.can_reply && "asked by your tenant"].filter(Boolean).join(" · ")}</p>
      <p className="mt-1 text-xs text-slate-500">{fmtWhen(r.last_message_at)}{r.message_count > 0 && ` · ${plural(r.message_count, "message")}`}{r.rating && ` · you gave ${r.rating.stars} of 5`}</p>
    </Link>
  );
  return (
    <div>
      <Title sub={note} action={<button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-request-btn">Ask us for something</button>}>Requests</Title>
      <Load of={g} what="Your requests">{(rows) => { const open = rows.filter((r) => OPEN.includes(r.status)); const done = rows.filter((r) => !OPEN.includes(r.status)); return (
        <div className="space-y-6">
          {open.length ? <div className="grid gap-3 md:grid-cols-2" data-testid="requests-open">{open.map(card)}</div> : <Empty>Nothing open. When something is broken, or you need a paper or an answer, ask us here.</Empty>}
          {done.length > 0 && <section><h2 className="mb-3 font-heading text-base font-semibold">Finished</h2><div className="grid gap-3 md:grid-cols-2">{done.map(card)}</div></section>}
        </div>); }}</Load>
      {children}
      <NewRequest open={!!f.new} onClose={() => set({ new: "", kind: "", property: "" })} entry={entry} preset={{ ...(f.kind && { category: f.kind }), ...(f.property && { property_id: f.property }) }} onSent={(r) => nav(`${base}/${r.id}`, { replace: true })} />
    </div>
  );
}

function Rate({ onDone, id, again }) {
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  return (
    <section className="rounded-sm border border-emerald-200 bg-emerald-50 p-4" data-testid="rate-box">
      <p className="font-medium text-emerald-900">We think this is done. Is it?</p>
      <div className="mt-2"><Stars value={stars} onChange={setStars} /></div>
      {stars > 0 && <textarea className="inp mt-2" rows={2} maxLength={1000} placeholder="Anything you want to tell us" value={comment} onChange={(e) => setComment(e.target.value)} aria-label="Comment" data-testid="rate-comment" />}
      <div className="mt-3 flex flex-wrap gap-2"><Do className="btn-dark btn-sm" disabled={!stars} onClick={() => act(async () => { await post(`/my/tickets/${id}/rate`, { stars, comment: comment.trim() || null }); await onDone(); }, "Thank you")} data-testid="rate-submit">Yes, it is done</Do><button type="button" className="btn-line btn-sm" onClick={again} data-testid="reopen-btn">No, not yet</button></div>
    </section>
  );
}

export function RequestPage({ base }) { const { id } = useParams(); return <Request key={id} id={id} base={base} />; }
function Request({ id, base }) {
  const { ask } = useDialog();
  const g = useGet(`/my/tickets/${id}`);
  const path = `/my/tickets/${id}`;
  const again = async () => { const text = await ask({ title: "What is still wrong?", type: "textarea", label: "Tell us", okLabel: "Send" }); if (text) act(async () => { await post(`${path}/reopen`, { text }); await g.reload(); }, "We look at it again"); };
  const cancel = async () => { const reason = await ask({ title: "Not needed any more?", label: "Why", required: false, okLabel: "Cancel the request", cancelLabel: "Keep it", tone: "danger" }); if (reason !== null) act(async () => { await post(`${path}/cancel`, { reason: reason || null }); await g.reload(); }, "Cancelled"); };
  return (
    <Load of={g} what="This request" back={base}>{(t) => {
      const live = !["cancelled", "closed"].includes(t.status);
      return (
        <div className="space-y-4" data-testid="request-detail">
          <div><Link to={base} className="tap inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900"><ChevronLeft size={14} />Requests</Link>
            <div className="mt-1 flex flex-wrap items-start justify-between gap-2"><h1 className="min-w-0 break-words font-heading text-2xl font-semibold" data-testid="request-title">{t.title}</h1><TicketBadge status={t.status} testid="request-status" /></div>
            <p className="mt-1 text-sm text-slate-600">{[t.code, t.category_label, t.property_title, `asked ${fmtDate(t.created_at)}${t.raised_by?.me ? "" : ` by ${t.raised_by?.name}`}`].filter(Boolean).join(" · ")}</p></div>
          {t.status === "resolved" && t.can_reply && <Rate id={id} onDone={g.reload} again={again} />}
          <div className="panel space-y-3 p-4 sm:p-5"><TicketSteps status={t.status} />
            {(t.assigned_name || t.work_order) && <p className="text-sm text-slate-700">{[t.assigned_name && `${t.assigned_name} is looking after it`, t.work_order?.due_date && ["open", "assigned", "in_progress"].includes(t.work_order.status) && `planned for ${fmtDate(t.work_order.due_date)}`].filter(Boolean).join(", ")}</p>}
            {(t.preferred_time || t.permission_to_enter) && <p className="text-xs text-slate-500">{[t.preferred_time && `Best time: ${t.preferred_time}`, t.permission_to_enter && "we may use the spare key"].filter(Boolean).join(" · ")}</p>}
            {t.owner_sees && t.raised_by?.role === "tenant" && t.raised_by?.me && <p className="text-xs text-slate-500">The owner of the home can read this request.</p>}
            {t.rating && <p className="flex flex-wrap items-center gap-2 text-sm text-slate-700"><Stars value={t.rating.stars} size={15} />{t.rating.comment}</p>}</div>
          <Section title="Conversation">
            {t.description && !t.messages.some((m) => m.text === t.description) && <p className="mb-4 whitespace-pre-line rounded-sm bg-slate-50 p-3 text-sm text-slate-800">{t.description}</p>}
            <Talk messages={t.messages} /><TicketFiles files={t.files} link={(f) => `${path}/files/${f.id}/link`} />
            {t.can_reply && live && <Reply path={path} to="us" onSent={g.reload} />}
            {!t.can_reply && <p className="mt-4 text-xs text-slate-500">Your tenant asked for this. You can follow it here, and we keep you posted.</p>}
          </Section>
          <div className="flex flex-wrap gap-4 text-sm">{t.can_reply && ["open", "acknowledged", "on_hold"].includes(t.status) && <button type="button" className="tap text-slate-600 underline" onClick={cancel} data-testid="cancel-request">Not needed any more</button>}{t.can_reply && t.status === "closed" && <button type="button" className="tap text-slate-600 underline" onClick={again}>It is not fixed after all</button>}{t.closed_at && <span className="text-slate-500">{STATUS_TEXT.closed} {fmtDateTime(t.closed_at)}</span>}</div>
        </div>);
    }}</Load>
  );
}
