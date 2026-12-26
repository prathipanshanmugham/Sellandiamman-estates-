// AI agents: Claude, or any app that speaks MCP, working in the staff app as one staff login.
import { useMemo, useState } from "react";
import { Bot, Check, Copy, ShieldCheck } from "lucide-react";
import { patch, post } from "../../shared/api";
import { IS_DEMO } from "../../shared/base";
import { act, toast, useDialog } from "../../shared/dialogs";
import { Fields, FormError, useForm } from "../../shared/form";
import { fmtDate, fmtDateTime, fmtWhen, num, options, today } from "../../shared/format";
import { copyText } from "../../shared/links";
import { useFilters, useGet, usePaged } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, DataTable, Do, Facts, Filters, Load, Modal, More, PageHeader, Pick, Section, Tabs } from "../../shared/view";

const STATUS = { active: ["green", "Working"], paused: ["amber", "Paused"], revoked: ["red", "Ended"], expired: ["grey", "Expired"] };
const NEVER = "delete anything, decide approvals, record money (rent, payments, invoices, expenses, payouts, prices), change logins, settings or the website, or open the passwords";
const ACCESS = [["read", "Look only", "Looks things up, reads reports and lists. Changes nothing."], ["write", "Look and change", "Can also add and change records and act on them, such as noting a call or answering a request, as the person could."]];

function CopyText({ label, value }) {
  const [done, setDone] = useState(false);
  const copy = async () => { if (await copyText(value)) { setDone(true); setTimeout(() => setDone(false), 1500); } else toast.error("Copying did not work. Select the text and copy it."); };
  return (
    <div className="min-w-0">{label && <p className="lbl">{label}</p>}
      <div className="flex items-stretch gap-2"><code className="block min-w-0 flex-1 select-all break-all rounded-sm border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-[12.5px] leading-snug">{value}</code><button type="button" className="btn-line btn-sm shrink-0" onClick={copy} aria-label={`Copy ${label || "the text"}`}>{done ? <Check size={15} /> : <Copy size={15} />}</button></div></div>
  );
}

function HowTo({ url, secret }) {
  const k = secret || "sae_…your key…";
  const head = "font-heading text-[15px] font-semibold text-slate-900";
  return (
    <div className="space-y-6 text-sm text-slate-700">
      <section className="space-y-3"><h3 className={head}>Claude on the web, computer and phone</h3>
        <ol className="list-decimal space-y-1.5 pl-5"><li>In Claude open <b>Customize → Connectors</b>, choose <b>+ Add</b>, then <b>Add custom connector</b>. On a Team or Enterprise plan an owner does it under <b>Organization settings → Connectors</b>.</li><li>Name it <b>Sellandiamman Estates</b> and paste the address below.</li><li>For authentication choose <b>No sign in</b>. Under <b>Request headers</b> add <code className="bg-slate-100 px-1">Authorization</code> with the second line below.</li><li>Add it, then switch it on in a chat under <b>+ → Connectors</b>.</li></ol>
        <CopyText label="Address" value={url} /><CopyText label="Authorization header" value={`Bearer ${k}`} /></section>
      <section className="space-y-3"><h3 className={head}>Claude Code</h3><CopyText value={`claude mcp add --transport http --scope user sellandiamman-estates ${url} --header "Authorization: Bearer ${k}"`} /></section>
      <section className="space-y-3"><h3 className={head}>Apps that take only an address</h3><p>This address has the key in it. It then also shows in the web server's log, so use the header where you can.</p><CopyText value={`${url}?key=${k}`} /></section>
    </div>
  );
}

function AgentForm({ agent, info, onClose, onSaved }) {
  const { user } = useAuth();
  const { confirm } = useDialog();
  const editing = !!agent.id;
  const f = useForm(editing ? { name: agent.name, purpose: agent.purpose || "", access: agent.access, user_id: agent.user_id, expires_on: agent.expires_on || "", template: agent.template } : { name: "", purpose: "", access: "read", user_id: user.id, expires_on: "", template: null });
  const v = f.values;
  const job = (t) => f.setValues((s) => ({ ...s, template: t.key, name: t.name, purpose: t.purpose, access: t.access, user_id: t.roles.map((r) => info.staff.find((u) => u.role === r)).find(Boolean)?.id || s.user_id }));
  const close = async () => { if (!f.busy && (!f.changed || await confirm({ title: "Close without saving?", body: "What you typed will be lost.", okLabel: "Close", cancelLabel: "Keep editing", tone: "danger" }))) onClose(); };
  const save = async (e) => { e.preventDefault(); const body = { ...v, expires_on: v.expires_on || null }; const r = await f.send((once) => (editing ? patch(`/ai/agents/${agent.id}`, body) : post("/ai/agents", body, { once }))); if (r) onSaved(r, editing); };
  return (
    <Modal open onClose={close} title={editing ? `Change ${agent.name}` : "New AI agent"} note={editing ? "The key stays the same." : "Choose its job, whose login it works as, then copy its key."} wide>
      <form onSubmit={save} className="space-y-5" data-testid="ai-agent-form">
        {!editing && <div><p className="lbl">Its job</p><div className="grid gap-2 sm:grid-cols-2">{info.templates.map((t) => (
          <button key={t.key} type="button" onClick={() => job(t)} aria-pressed={v.template === t.key} data-testid={`ai-template-${t.key}`} className={`rounded-sm border px-3 py-2.5 text-left ${v.template === t.key ? "border-slate-900 bg-slate-50" : "border-slate-200 hover:border-slate-400"}`}><span className="block text-sm font-semibold text-slate-900">{t.name}</span><span className="mt-0.5 line-clamp-2 text-xs text-slate-600">{t.purpose}</span></button>))}</div><p className="hint">Or write another job below.</p></div>}
        <Fields values={v} set={f.set} fields={[{ name: "name", label: "Name", required: true, max: 60, placeholder: "Sales assistant" }, { name: "user_id", label: "Works as", type: "select", required: true, options: info.staff.map((u) => [u.id, u.id === user.id ? `${u.name} (me)` : `${u.name}, ${u.role_label}`]), hint: "It sees and does only what this person may." }, { name: "purpose", label: "What it should look after, and leave alone", type: "textarea", rows: 4, max: 2000, hint: "The AI reads this when it connects." }]} />
        <fieldset><legend className="lbl">What it may do</legend><div className="grid gap-2 sm:grid-cols-2">{ACCESS.map(([k, title, text]) => <label key={k} className={`flex cursor-pointer gap-2.5 rounded-sm border px-3 py-2.5 ${v.access === k ? "border-slate-900 bg-slate-50" : "border-slate-200"}`}><input type="radio" name="access" className="mt-1" checked={v.access === k} onChange={() => f.set("access", k)} data-testid={`ai-access-${k}`} /><span><span className="block text-sm font-semibold text-slate-900">{title}</span><span className="block text-xs text-slate-600">{text}</span></span></label>)}</div></fieldset>
        <div className="sm:w-1/2 sm:pr-2"><Fields values={v} set={f.set} fields={[{ name: "expires_on", label: "Stops working after", type: "date", min: today(), full: true, hint: "Blank: it goes on. A date is useful for a trial." }]} /></div>
        <FormError error={f.error} />
        <div className="grid grid-cols-2 gap-2 border-t border-slate-100 pt-4 sm:flex sm:justify-end"><button type="button" className="btn-line" onClick={close}>Cancel</button><button className="btn-dark" disabled={f.busy} data-testid="ai-agent-save">{f.busy ? "Saving…" : editing ? "Save" : "Make the agent"}</button></div>
      </form>
    </Modal>
  );
}

function Calls({ agents, agent, setAgent, tools }) {
  const [errors, setErrors] = useState(false);
  const [page, setPage] = useState(1);
  const list = { ...usePaged("/ai/calls", { agent_id: agent, errors: errors ? "true" : "", page }), setPage };
  const names = useMemo(() => Object.fromEntries((tools || []).map((t) => [t.name, t.title])), [tools]);
  return (
    <>
      <Filters><Pick all="Every agent" value={agent} onChange={(x) => { setPage(1); setAgent(x); }} options={options(agents.map((a) => [a.id, a.name]))} className="fb-full" /><label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={errors} onChange={(e) => { setPage(1); setErrors(e.target.checked); }} />Only what was refused</label></Filters>
      <DataTable testid="ai-calls" list={list} empty="Nothing yet. Work shows here as soon as an agent connects." columns={[
        { key: "at", label: "When", m: "top", render: (c) => fmtDateTime(c.at) }, { key: "tool", label: "What", m: "title", render: (c) => <>{names[c.tool] || c.tool || (c.method === "initialize" ? "Connected" : c.method)}<span className="block text-xs text-slate-500">{c.agent_name}, as {c.user_name}</span></> },
        { key: "ok", label: "Result", m: "badge", render: (c) => <Badge v={c.ok ? "done" : "refused"} tone={c.ok ? "green" : "red"} /> }, { key: "args", label: "Details", m: "wide", render: (c) => <span className={`line-clamp-2 break-all text-xs ${c.ok ? "text-slate-500" : "text-red-700"}`}>{c.error || c.args || "-"}</span> }]} />
      <p className="mt-2 text-xs text-slate-500">Kept for 90 days.</p>
    </>
  );
}

export default function AiAgents() {
  const { can } = useAuth();
  const { confirm } = useDialog();
  const w = can("ai", "w");
  const [f, set] = useFilters({ tab: "agents", agent: "" });
  const info = useGet("/ai/info");
  const g = useGet("/ai/agents");
  const [form, setForm] = useState(null);
  const [key, setKey] = useState(null);
  const agents = [...(g.data || [])].sort((a, b) => (a.status === "revoked") - (b.status === "revoked"));
  const url = info.data?.mcp_url || `${window.location.origin}/api/mcp`;
  const change = (a, body, said) => act(async () => { await patch(`/ai/agents/${a.id}`, body); await g.reload(); }, said);
  const rotate = async (a) => { if (await confirm({ title: `A new key for ${a.name}?`, body: "The key in use stops working at once. Put the new one into the connector.", okLabel: "Make a new key" })) act(async () => { setKey(await post(`/ai/agents/${a.id}/rotate`)); g.reload(); }); };
  const end = async (a) => { if (await confirm({ title: `End ${a.name}?`, body: "It stops at once and cannot be started again. What it did stays in the log.", okLabel: "End it", tone: "danger" })) act(async () => { await post(`/ai/agents/${a.id}/revoke`); await g.reload(); }, "Ended"); };
  return (
    <div data-testid="ai-agents-page">
      <PageHeader title="AI agents" sub="Claude, or another app that speaks MCP, working in this app as one of your staff logins.">{w && info.data && <button type="button" className="btn-dark" onClick={() => setForm({})} data-testid="ai-new-agent">Make an agent</button>}</PageHeader>
      {IS_DEMO && <p className="mb-4 rounded-sm border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">Agents made in this preview are only for show. On the live site they connect to https://www.sellandiammanestates.com/api/mcp.</p>}
      <Tabs value={f.tab} onChange={(tab) => set({ tab })} testid="ai-tab" items={[["agents", "Agents", agents.filter((a) => a.status === "active").length], ["activity", "What they did"], ["connect", "How to connect"]]} />
      {f.tab === "agents" && <Load of={g}>{() => <>
        {!agents.length ? <div className="panel px-6 py-12 text-center"><Bot size={26} className="mx-auto text-slate-400" /><h2 className="mt-3 font-heading text-lg font-semibold">No agents yet</h2><p className="mx-auto mt-1 max-w-md text-sm text-slate-600">Make one for each job: a sales assistant that notes follow-ups, a care desk that answers tenants, or one that only reads the figures.</p></div>
          : <div className="grid items-start gap-4 lg:grid-cols-2">{agents.map((a) => (
            <Section key={a.id} testid={`ai-agent-${a.id}`} title={a.name} note={`Works as ${a.user_name || "a removed login"}${a.user_role_label ? `, ${a.user_role_label}` : ""}${a.user_active ? "" : " (that login is off)"}`} actions={<Badge v={a.status} tone={(STATUS[a.status] || STATUS.paused)[0]} text={(STATUS[a.status] || STATUS.paused)[1]} />}>
              {a.purpose && <p className="mb-4 line-clamp-3 text-sm text-slate-700">{a.purpose}</p>}
              <Facts cols="grid-cols-2" items={[["May", a.access === "write" ? "Look and change" : "Look only"], ["Last used", a.last_used_at ? `${fmtWhen(a.last_used_at)}${a.last_client ? `, ${a.last_client}` : ""}` : "Not yet"], ["Calls", num(a.calls_total)], ["Key begins with", <code key="k" className="font-mono text-[13px]">{a.key_prefix}</code>], a.expires_on && ["Stops after", fmtDate(a.expires_on)], ["Made by", `${a.created_by_name}, ${fmtDate(a.created_at)}`]]} />
              <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-3"><button type="button" className="btn-line btn-sm" onClick={() => set({ tab: "activity", agent: a.id })}>What it did</button>
                {w && a.status !== "revoked" && <><Do className="btn-line btn-sm" onClick={() => change(a, { active: !a.active }, a.active ? "Paused" : "Working again")} data-testid="ai-agent-toggle">{a.active ? "Pause" : "Start again"}</Do><More testid="ai-agent-more" items={[["Change", () => setForm(a)], ["New key", () => rotate(a), { testid: "ai-agent-rotate" }], ["End it", () => end(a), { danger: true, testid: "ai-agent-revoke" }]]} /></>}</div>
            </Section>))}</div>}
        <p className="mt-4 flex gap-3 rounded-sm bg-slate-100 p-4 text-sm text-slate-700"><ShieldCheck size={18} className="mt-0.5 shrink-0 text-slate-500" /><span><b>What an agent can never do:</b> {NEVER}. Everything else goes through the same checks as in the app, and the activity log shows it with the agent's name.</span></p>
      </>}</Load>}
      {f.tab === "activity" && <Calls agents={agents} agent={f.agent} setAgent={(agent) => set({ agent })} tools={info.data?.tools} />}
      {f.tab === "connect" && <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Section title="Connect an agent" note="With the key you copied when you made it. If it is lost, make a new one on the agent's card."><HowTo url={url} /></Section>
        <div className="min-w-0 space-y-4">
          <Section title="What it can use"><ul className="divide-y divide-slate-100">{(info.data?.tools || []).map((t) => <li key={t.name} className="py-2.5"><p className="text-sm font-medium text-slate-900">{t.title}{t.write && <span className="ml-2 text-xs font-normal text-amber-800">only if it may change things</span>}</p><p className="text-xs text-slate-600">{t.description}</p></li>)}</ul></Section>
          {info.data?.prompts?.length > 0 && <Section title="Ready-made requests" note="In Claude's list of prompts once it is connected."><ul className="divide-y divide-slate-100">{info.data.prompts.map((p) => <li key={p.name} className="py-2.5"><p className="text-sm font-medium text-slate-900">{p.title}</p><p className="text-xs text-slate-600">{p.description}</p></li>)}</ul></Section>}
        </div></div>}
      {form && <AgentForm agent={form} info={info.data} onClose={() => setForm(null)} onSaved={(r, editing) => { setForm(null); g.reload(); if (editing) toast.success("Saved"); else setKey(r); }} />}
      <Modal open={!!key} onClose={() => setKey(null)} title={`The key of ${key?.agent?.name || "the agent"}`} note="Copy it now: it is shown only this once." wide>
        {key && <div className="space-y-5" data-testid="ai-key-issued"><CopyText label="Key" value={key.key} /><p className="rounded-sm bg-amber-50 p-3 text-sm text-amber-900">Treat it like a password: whoever has it can do what this agent may do as {key.agent?.user_name}. If it gets into the wrong hands, end the agent.</p><HowTo url={key.mcp_url} secret={key.key} /><div className="flex justify-end border-t border-slate-100 pt-4"><button type="button" className="btn-dark" onClick={() => setKey(null)} data-testid="ai-key-done">I have copied it</button></div></div>}
      </Modal>
    </div>
  );
}
