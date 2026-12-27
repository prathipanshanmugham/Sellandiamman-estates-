// Customer sign-ins, wherever they are managed: on a customer, an owner, an investor or a lease.
import { useState } from "react";
import { del, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog } from "../../shared/form";
import { fmtDate } from "../../shared/format";
import { PORTAL_NAME } from "../../shared/session";
import { Badge, Do, Section } from "../../shared/view";

export const SEES = { tenant: "their rent, receipts, EB and water bills and deposit", owner: "their properties, statements and bills", buyer: "how their purchase is going and the homes you suggest", investor: "their holdings, payouts and statements" };

/** After a login is made, or a new link is asked for: how the person gets in. */
export function useLoginNotice() {
  const { notice } = useDialog();
  return (r, title = "Login created") => setTimeout(() => notice({
    title, copy: r.activation_link,
    body: r.email_status === "sent" ? "We emailed them a link to set their password. You can also send it yourself:" : "Send them this link yourself, for example on WhatsApp. They set a password with it. It works once, for 7 days:",
  }), 60);
}

/** create(values, once) makes the login. kinds: [{type, ok, why}] when there is a choice. */
export function LoginsPanel({ logins = [], canManage, kinds, email, name, create, onChange, customerId, note }) {
  const [open, setOpen] = useState(false);
  const tell = useLoginNotice();
  const { confirm } = useDialog();
  const possible = (kinds || []).filter((k) => k.ok);
  const may = canManage && (kinds ? possible.length > 0 : !logins.some((u) => u.active || u.invited));
  const newLink = (u) => act(async () => tell(await post(`/customers/${customerId}/logins/${u.id}/link`), "New link"));
  const flip = async (u) => {
    if (u.active && !await confirm({ title: "Switch this login off?", body: `${u.email} will be signed out at once and can no longer sign in.`, okLabel: "Switch off", tone: "danger" })) return;
    act(async () => { await patch(`/customers/${customerId}/logins/${u.id}`, { active: !u.active }); onChange(); }, u.active ? "Switched off" : "Switched on");
  };
  const cancel = async (u) => { if (await confirm({ title: "Take the invitation back?", body: `The link sent to ${u.email} stops working. Then you can create the login again with the right address.`, okLabel: "Take it back", tone: "danger" })) act(async () => { await del(`/customers/${customerId}/logins/${u.id}`); onChange(); }, "Taken back"); };
  return (
    <Section title="Portal login" note={note} testid="customer-logins" actions={may && <button type="button" className="btn-line btn-sm" onClick={() => setOpen(true)} data-testid="customer-login-btn">Create a login</button>}>
      {logins.length ? <ul className="divide-y divide-slate-100">{logins.map((u) => (
        <li key={u.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
          <div className="min-w-0 flex-1"><p className="break-all font-medium">{u.email}</p><p className="text-xs text-slate-500">{u.role ? `${PORTAL_NAME[u.role] || u.role} · ` : ""}{u.last_login ? `last signed in ${fmtDate(u.last_login)}` : "has not signed in yet"}</p></div>
          <Badge v={u.invited ? "invited" : u.active ? "active" : "off"} />
          {customerId && canManage && (u.can_manage ?? true) && <span className="flex gap-1">{(u.active || u.invited) && <Do className="btn-line btn-sm" onClick={() => newLink(u)}>New link</Do>}<Do className="btn-line btn-sm" onClick={() => (u.invited ? cancel(u) : flip(u))}>{u.invited ? "Take back" : u.active ? "Switch off" : "Switch on"}</Do></span>}
        </li>))}</ul> : <p className="text-sm text-slate-500">{canManage ? "No login yet." : "No login that you can see."}</p>}
      <FormDialog open={open} onClose={() => setOpen(false)} title={`Login for ${name}`} submitLabel="Create the login" initial={{ type: possible.length === 1 ? possible[0].type : "", email: email || "" }}
        fields={[kinds && { name: "type", label: "Kind of login", type: "select", required: true, options: kinds.map((k) => ({ value: k.type, label: `${PORTAL_NAME[k.type]}${k.ok ? "" : ` (${k.why})`}`, disabled: !k.ok })), hint: (v) => (v.type ? `They will see ${SEES[v.type]}.` : ""), full: true }, { name: "email", label: "Their email address", type: "email", required: true, full: true }].filter(Boolean)}
        onSubmit={async (v, once) => { tell(await create(v, once)); onChange(); }} />
    </Section>
  );
}

/** A login for any customer: choose the person, then what they are to us. */
export function NewLogin({ open, onClose, onDone }) {
  const tell = useLoginNotice();
  const [who, setWho] = useState(null);
  return (
    <FormDialog open={open} onClose={onClose} title="Create a customer login" submitLabel="Create the login"
      onValues={(v, name, r) => { if (name !== "customer_id") return null; setWho(r); return { email: v.email || r?.email || "", type: "" }; }}
      fields={[{ name: "customer_id", label: "Customer", type: "find", kind: "customer", required: true, full: true }, { name: "type", label: "Kind of login", type: "select", required: true, options: Object.entries(PORTAL_NAME).map(([k, t]) => [k, t]), hint: (v) => (v.type ? `They will see ${SEES[v.type]}.` : "") }, { name: "email", label: "Their email address", type: "email", required: true }]}
      onSubmit={async ({ customer_id, ...v }, once) => { tell(await post(`/customers/${customer_id}/logins`, v, { once }), `Login made for ${who?.name || "the customer"}`); onDone(); }} />
  );
}
