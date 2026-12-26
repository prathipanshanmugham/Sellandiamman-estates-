import { useState } from "react";
import { Link } from "react-router-dom";
import { del, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, label, phoneText } from "../../shared/format";
import { forget, useListPage, useShared } from "../../shared/load";
import { PORTALS, PORTAL_NAME, useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Do, Facts, Filters, Modal, PageHeader, SearchBox } from "../../shared/view";
import { NewLogin, useLoginNotice } from "../parts/Logins";

const state = (u) => (u.active ? "active" : u.invited ? "invited" : "off");
const profile = (roles, branches, self) => [
  { name: "name", label: "Name", required: true, min: 2, max: 100 }, { name: "role", label: "Role", type: "select", required: true, readOnly: self, options: roles.map((r) => [r.key, r.label]), hint: self ? "Somebody else has to change your own role." : "The role decides what they see and may do." },
  { name: "branch_ids", label: "Works in", type: "ticks", options: branches.map((b) => [b.id, b.name]), hint: "Nothing ticked: all branches." },
  { name: "designation", label: "Job title", placeholder: "Sales manager" }, { name: "department", label: "Team", placeholder: "Sales" }, { name: "reports_to", label: "Reports to", type: "find", kind: "staff" }, { name: "joined_on", label: "Joined on", type: "date" },
  { name: "phone", label: "Work phone", type: "tel" }, { name: "whatsapp", label: "WhatsApp", type: "tel" }];

export default function Users() {
  const { can, user } = useAuth();
  const { confirm } = useDialog();
  const tell = useLoginNotice();
  const w = can("users", "w");
  const roles = useShared("/roles", []).filter((r) => !(r.key in PORTALS) && (r.key !== "super_admin" || user.role === "super_admin"));
  const branches = useShared("/branches", []);
  const people = useShared("/users/lite", []);
  const { f, set, list } = useListPage("/users", { kind: "staff", q: "" });
  const win = useWindow();
  const [seen, setSeen] = useState(null);
  const one = seen && (list.rows.find((u) => u.id === seen.id) || seen);
  const again = () => { forget("/users/lite"); forget("/team"); return list.reload(); };
  const where = (u) => (u.branch_ids?.length ? u.branch_ids.map((id) => branches.find((b) => b.id === id)?.name).filter(Boolean).join(", ") : "All");
  const link = (u) => act(async () => { const r = await post(`/users/${u.id}/reset-link`); tell({ activation_link: r.link, email_status: r.email_status }, `Password link for ${u.name}`); });
  const flip = async (u) => {
    if (u.active && !await confirm({ title: `Switch ${u.name} off?`, body: "They are signed out at once and cannot sign in. Their work stays, and you can switch them on again.", okLabel: "Switch off", tone: "danger" })) return;
    act(async () => { await patch(`/users/${u.id}`, { active: !u.active }); await again(); }, u.active ? "Switched off" : "Switched on");
  };
  const cancel = async (u) => { if (await confirm({ title: "Take the invitation back?", body: `The link sent to ${u.email} stops working and the login is removed.`, okLabel: "Take it back", tone: "danger" })) act(async () => { await del(`/users/${u.id}`); setSeen(null); await again(); }, "Taken back"); };
  const reset2 = async (u) => { if (await confirm({ title: `Reset 2-step sign-in for ${u.name}?`, body: "For a lost phone. They sign in with their password and set the second step up again.", okLabel: "Reset" })) act(async () => { await post(`/users/${u.id}/mfa-reset`); await again(); }, "Reset"); };
  const staff = f.kind === "staff";
  return (
    <div>
      <PageHeader title="Users & roles">
        {w && staff && <button type="button" className="btn-dark" onClick={() => win.open("new")} data-testid="new-user-btn">Add a staff member</button>}
        {w && !staff && can("customers") && <button type="button" className="btn-dark" onClick={() => win.open("customer")} data-testid="new-customer-login-btn">Create a customer login</button>}
      </PageHeader>
      <Chips value={f.kind} onChange={(kind) => set({ kind })} testid="user-kind" items={[["staff", "Staff"], ["customers", "Customer logins"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Name, email or phone" className="sm:!w-80" /></Filters>
      <DataTable list={list} testid="users-table" onRow={setSeen} columns={[
        { key: "name", label: "Name", m: "title", render: (u) => <>{u.name}{u.designation && <span className="block text-xs text-slate-500">{u.designation}</span>}</> },
        { key: "email", label: "Email", m: "wide", render: (u) => <span className="break-all">{u.email}</span> },
        { key: "role", label: staff ? "Role" : "Opens the portal for", render: (u) => PORTAL_NAME[u.role] || roles.find((r) => r.key === u.role)?.label || label(u.role) },
        staff && { key: "branches", label: "Works in", render: where },
        { key: "last_login", label: "Last signed in", render: (u) => (u.last_login ? fmtDateTime(u.last_login) : "Never") },
        { key: "active", label: "Status", m: "badge", render: (u) => <Badge v={state(u)} tone={state(u) === "off" ? "grey" : undefined} /> }]} />
      <Modal open={!!seen} onClose={() => setSeen(null)} title={one?.name || ""} note={one?.email}>
        {one && <div className="space-y-5">
          <Facts items={[["Role", PORTAL_NAME[one.role] || label(one.role)], ["Status", <Badge key="s" v={state(one)} tone={state(one) === "off" ? "grey" : undefined} />], ["Phone", phoneText(one.phone)], !(one.role in PORTALS) && ["Works in", where(one)], !(one.role in PORTALS) && ["Reports to", people.find((p) => p.id === one.reports_to)?.name || "Nobody"], one.department && ["Team", one.department], one.joined_on && ["Joined on", fmtDate(one.joined_on)], ["2-step sign-in", one.mfa_enabled ? "On" : "Off"], ["Last signed in", one.last_login ? fmtDateTime(one.last_login) : "Never"]]} />
          {one.role in PORTALS && <p className="text-sm">{one.customer_id && can("customers") ? <Link className="font-medium underline" to={`/erp/customers/${one.customer_id}`}>Open the customer record</Link> : one.owner_id && can("owners") ? <Link className="font-medium underline" to={`/erp/owners/${one.owner_id}`}>Open the owner record</Link> : one.investor_id && can("investors") && <Link className="font-medium underline" to={`/erp/investors/${one.investor_id}`}>Open the investor record</Link>}</p>}
          {w && <div className="grid grid-cols-2 gap-2 border-t border-slate-100 pt-4 sm:flex sm:flex-wrap">
            {!(one.role in PORTALS) && <button type="button" className="btn-dark btn-sm" onClick={() => win.open("edit", one)} data-testid={`user-edit-${one.email}`}>Edit</button>}
            {one.id !== user.id && <>{state(one) !== "off" && <Do className="btn-line btn-sm" onClick={() => link(one)}>Password link</Do>}{state(one) === "active" && <Do className="btn-line btn-sm" onClick={() => act(() => post(`/users/${one.id}/revoke-sessions`), "Signed out on every device")}>Sign out everywhere</Do>}{one.mfa_enabled && <Do className="btn-line btn-sm" onClick={() => reset2(one)}>Reset 2-step</Do>}<Do className={`btn-line btn-sm ${state(one) === "off" ? "" : "!text-red-700"}`} onClick={() => (one.invited ? cancel(one) : flip(one))} data-testid={`user-toggle-${one.email}`}>{one.invited ? "Take the invitation back" : one.active ? "Switch off" : "Switch on"}</Do></>}
          </div>}
        </div>}
      </Modal>
      <FormDialog {...win.is("new")} title="Add a staff member" wide initial={{ role: "", branch_ids: [] }} submitLabel="Create the login"
        fields={[{ name: "email", label: "Email", type: "email", required: true }, ...profile(roles, branches), { name: "password", label: "First password", type: "password", min: 8, autoComplete: "new-password", hint: "Leave it blank to get a link with which they choose their own (safer)." }]}
        onSubmit={async (v, once) => { const r = await post("/users", { branch_ids: [], ...v }, { once }); await again(); if (r.activation_link) tell(r, `Login made for ${r.name}`); }} />
      <FormDialog {...win.is("edit")} title={`Edit ${win.data?.name || ""}`} wide edit initial={win.data ? { ...win.data, branch_ids: win.data.branch_ids || [], show_in_directory: win.data.show_in_directory !== false } : {}}
        fields={[...profile(roles, branches, win.data?.id === user.id).map((x) => (x.name === "reports_to" ? { ...x, text: people.find((p) => p.id === win.data?.reports_to)?.name, only: (p) => p.id !== win.data?.id } : x)), { name: "show_in_directory", label: "Show on the team page", type: "checkbox" }]}
        onSubmit={async (v) => {
          if (v.role && !await confirm({ title: "Change the role?", body: "They are signed out, and see the pages of the new role when they sign in again.", okLabel: "Change it" })) throw new Error("The role was not changed. Choose the old one to save the rest.");
          await patch(`/users/${win.data.id}`, v); await again();
        }} />
      <NewLogin {...win.is("customer")} onDone={again} />
    </div>
  );
}
