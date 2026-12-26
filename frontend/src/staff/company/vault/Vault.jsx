import { useState } from "react";
import { KeyRound, Lock, LockOpen } from "lucide-react";
import { del, post } from "../../../shared/api";
import { act, useDialog } from "../../../shared/dialogs";
import { fmtDateTime, label, num } from "../../../shared/format";
import { useFilters, useGet, useShared } from "../../../shared/load";
import { DataTable, Do, Filters, Load, Modal, PageHeader, Pick, SearchBox, Section, Tabs } from "../../../shared/view";
import { Entry } from "./Entry";
import EntryForm from "./EntryForm";
import { useVault, VaultLock } from "./lock";

const DID = { vault_view: "Looked at it", vault_copy: "Copied it", vault_code: "Took a 2-step code", vault_view_old_password: "Looked at an old password", vault_item_created: "Added the login", vault_item_updated: "Changed the login", vault_item_deleted: "Deleted the login", vault_unlocked: "Unlocked the passwords", vault_unlock_failed: "Failed to unlock" };

function SwitchOn() {
  return (
    <Section title="Switch the vault on" testid="vault-setup">
      <p className="text-sm text-slate-700">The passwords are encrypted with a key that is kept on the server. A super administrator adds it once:</p>
      <pre className="mt-3 overflow-x-auto rounded-sm bg-slate-900 p-3 text-xs text-slate-100">{`cd /opt/sellandiammanestates
echo "VAULT_KEY=$(openssl rand -base64 32)" >> backend/.env
docker compose up -d backend`}</pre>
      <p className="mt-3 text-sm text-slate-700">Keep a copy of the key outside the server, in a sealed envelope for example. Without it nobody can read the passwords after the server is set up anew. Never change it once logins are saved.</p>
    </Section>
  );
}

function OldPasswords({ item, onClose }) {
  const { withVault, open } = useVault();
  const g = useGet(`/vault/items/${item.id}/history`);
  const [seen, setSeen] = useState({});
  const show = (h) => act(async () => { const r = await withVault(() => post(`/vault/items/${item.id}/history/${h.id}/reveal`)); if (r) setSeen((s) => ({ ...s, [h.id]: r.value })); });
  return (
    <Modal open onClose={onClose} title={`Old passwords of ${item.title}`}>
      <Load of={g} compact>{(rows) => (!rows.length ? <p className="text-sm text-slate-500">None. When the password changes, the old one is kept here (the last ten).</p>
        : <ul className="divide-y divide-slate-100">{rows.map((h) => <li key={h.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm"><span>Until {fmtDateTime(h.at)}<span className="block text-xs text-slate-500">changed by {h.by}</span></span>{open && seen[h.id] !== undefined ? <code className="rounded-sm bg-slate-100 px-2 py-1 font-mono">{seen[h.id]}</code> : <Do className="btn-line btn-sm" onClick={() => show(h)}>Show</Do>}</li>)}</ul>)}</Load>
    </Modal>
  );
}

function Activity() {
  const g = useGet("/vault/activity");
  return <DataTable testid="vault-activity" rows={g.data || []} loading={g.loading} list={{ rows: g.data || [], loading: g.loading, error: g.error, reload: g.reload, total: g.data?.length || 0 }} columns={[{ key: "at", label: "When", m: "top", render: (a) => fmtDateTime(a.at) }, { key: "title", label: "Login", m: "title", render: (a) => a.details?.title || "The vault" }, { key: "user_name", label: "Who" }, { key: "action", label: "What", render: (a) => <>{DID[a.action] || label(a.action)}{a.details?.field && !["password"].includes(a.details.field) && ` (${a.details.field.replace("field:", "")})`}{a.details?.changed?.length > 0 && `: ${a.details.changed.join(", ")}`}</> }]} />;
}

function Page() {
  const { confirm } = useDialog();
  const { status, open, left, unlock, lock } = useVault();
  const [f, set] = useFilters({ tab: "logins", category: "", q: "", due: "" });
  const on = !!status.data?.configured;
  const list = useGet("/vault/items", { category: f.category, q: f.q, due: f.due }, { skip: !on });
  const meta = useShared(on ? "/vault/meta" : null, null);
  const [edit, setEdit] = useState(null); // {} = a new one
  const [old, setOld] = useState(null);
  const remove = async (x) => { if (await confirm({ title: `Delete ${x.title}?`, body: "Nobody it is shared with sees it any more. Who used it stays in the activity.", okLabel: "Delete", tone: "danger" })) act(async () => { await del(`/vault/items/${x.id}`); await list.reload(); }, "Deleted"); };
  const roles = Object.fromEntries((meta?.roles || []).map((r) => [r.key, r.label]));
  const shares = (x) => [x.share_roles?.length && x.share_roles.map((r) => roles[r] || label(r)).join(", "), x.share_users?.length && `${num(x.share_users.length)} by name`].filter(Boolean).join(" and ") || "Not shared";
  return (
    <div>
      <PageHeader title="Passwords" sub="The company's logins for Airbnb, Booking.com, portals, EB and more. Encrypted, and every use is written down.">
        {on && (open ? <Do className="btn-line" onClick={lock} data-testid="vault-lock"><Lock size={15} />Lock ({Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")})</Do> : <button type="button" className="btn-line" onClick={unlock} data-testid="vault-unlock"><LockOpen size={15} />Unlock</button>)}
        {on && status.data.can_add && meta && <button type="button" className="btn-dark" onClick={() => setEdit({})} data-testid="vault-add">Add a login</button>}
      </PageHeader>
      <Load of={status}>{(s) => (!s.configured ? <SwitchOn /> : <>
        <Tabs value={f.tab} onChange={(tab) => set({ tab })} testid="vault-tab" items={[["logins", "Logins"], ["activity", "Who used what"]]} />
        {f.tab === "activity" ? <Activity /> : <>
          {!open && <p className="mb-4 flex items-start gap-2 rounded-sm bg-slate-100 p-3 text-sm text-slate-700" data-testid="vault-locked"><KeyRound size={17} className="mt-0.5 shrink-0" />Locked. You see which logins there are; unlock with your own password to show or copy one.</p>}
          <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Name, login or website" testid="vault-search" /><Pick all="Every kind" value={f.category} onChange={(category) => set({ category })} options={(meta?.categories || []).map((c) => ({ value: c.key, label: c.label }))} />
            <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={!!f.due} onChange={(e) => set({ due: e.target.checked ? "1" : "" })} />Password should be changed</label></Filters>
          <Load of={list}>{(rows) => (!rows.length ? <p className="panel p-8 text-center text-sm text-slate-500">{f.q || f.category || f.due ? "No login fits." : "No logins are shared with you yet."}</p>
            : <div className="grid items-start gap-4 lg:grid-cols-2" data-testid="vault-items">{rows.map((x) => <Entry key={x.id} item={x} shares={shares} onEdit={() => setEdit(x)} onHistory={() => setOld(x)} onDelete={() => remove(x)} />)}</div>)}</Load>
        </>}
      </>)}</Load>
      {edit && meta && <EntryForm key={edit.id || "new"} item={edit.id ? edit : null} meta={meta} onClose={() => setEdit(null)} onDone={list.reload} />}
      {old && <OldPasswords item={old} onClose={() => setOld(null)} />}
    </div>
  );
}

export default function Vault() {
  return <VaultLock><Page /></VaultLock>;
}
