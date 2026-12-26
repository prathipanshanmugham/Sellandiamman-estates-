// One saved login: what is on it, and showing or copying its secrets.
import { useEffect, useState } from "react";
import { Copy, ExternalLink, Eye, EyeOff, Timer } from "lucide-react";
import { post } from "../../../shared/api";
import { act, toast } from "../../../shared/dialogs";
import { fmtDate } from "../../../shared/format";
import { copyLater, copyText } from "../../../shared/links";
import { Badge, Do } from "../../../shared/view";
import { More } from "../../../shared/ui/more";
import { useSecondsTo, useVault } from "./lock";

const SHOWN_FOR = 20; // seconds
const icon = "p-2 text-slate-500 hover:text-slate-900 disabled:opacity-40";

function Code({ item }) {
  const { withVault, open } = useVault();
  const [c, setC] = useState(null);
  const left = useSecondsTo(c?.until);
  useEffect(() => { if (!open || (c && !left)) setC(null); }, [left, open]); // eslint-disable-line react-hooks/exhaustive-deps
  const ask = () => act(async () => { const r = await withVault(() => post(`/vault/items/${item.id}/code`)); if (r) setC({ code: r.code, until: Date.now() / 1000 + r.seconds_left }); });
  if (!c) return <Do className="btn-line btn-sm" onClick={ask} data-testid={`vault-code-${item.id}`}><Timer size={14} />2-step code</Do>;
  return <span className="inline-flex items-center gap-1.5"><code className="rounded-sm bg-slate-900 px-2 py-1 font-mono text-sm tracking-[0.2em] text-white" data-testid="vault-totp">{c.code}</code><span className="w-7 text-xs tabular text-slate-500">{left}s</span><button type="button" className={icon} onClick={async () => { if (await copyText(c.code)) toast.success("Code copied"); }} aria-label="Copy the code"><Copy size={15} /></button></span>;
}

function Row({ name, children, onShow, shown, onCopy, test }) {
  return (
    <div className="flex min-h-9 items-center gap-2 text-sm"><span className="w-20 shrink-0 text-xs text-slate-500">{name}</span><div className="min-w-0 flex-1 break-all">{children}</div>
      {onShow && <Do className={icon} onClick={onShow} aria-label={shown ? `Hide ${name}` : `Show ${name}`} data-testid={test && `vault-show-${test}`}>{shown ? <EyeOff size={15} /> : <Eye size={15} />}</Do>}
      {onCopy && <Do className={icon} onClick={onCopy} aria-label={`Copy ${name}`} data-testid={test && `vault-copy-${test}`}><Copy size={15} /></Do>}</div>
  );
}

export function Entry({ item: it, shares, onEdit, onHistory, onDelete }) {
  const { withVault, unlock, open } = useVault();
  const [seen, setSeen] = useState(null); // {field, value}
  // a shown secret disappears by itself, and at once when the vault closes
  useEffect(() => { if (!seen) return undefined; const t = setTimeout(() => setSeen(null), SHOWN_FOR * 1000); return () => clearTimeout(t); }, [seen]);
  useEffect(() => { if (!open) setSeen(null); }, [open]);
  const reveal = (field, purpose) => withVault(() => post(`/vault/items/${it.id}/reveal`, { field, purpose })).then((r) => r?.value);
  const show = (field) => (seen?.field === field ? setSeen(null) : act(async () => { const value = await reveal(field, "view"); if (value !== undefined) setSeen({ field, value }); }));
  const copy = (field, what) => act(async () => {
    if (!await unlock()) return;
    if (await copyLater(() => reveal(field, "copy").then((v) => v || ""))) toast.success(`${what} copied`); else { await show(field); toast.success("Your browser did not let us copy. It is shown here instead."); }
  });
  const secret = (field) => (seen?.field === field ? <code className="rounded-sm bg-slate-100 px-1.5 py-0.5 font-mono" data-testid="vault-revealed">{seen.value || "(empty)"}</code> : <span className="tracking-widest text-slate-400" aria-label="hidden">••••••••</span>);
  return (
    <article className="panel min-w-0 p-4" data-testid={`vault-item-${it.preset}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0"><h2 className="font-heading text-base font-semibold text-slate-900">{it.title}</h2><p className="mt-0.5 text-xs text-slate-500">{it.category_label} · {shares(it)}</p></div>
        {it.rotate_due && <Badge v="due" text="Change it soon" />}
      </div>
      <div className="mt-2">
        {it.username && <Row name="Login" onCopy={async () => { if (await copyText(it.username)) toast.success("Login copied"); }}>{it.username}</Row>}
        {it.has_password && <Row name="Password" test={it.preset} shown={seen?.field === "password"} onShow={() => show("password")} onCopy={() => copy("password", "Password")}>{secret("password")}</Row>}
        {(it.fields_public || []).map((x) => <Row key={x.label} name={x.label} onCopy={async () => { if (await copyText(x.value)) toast.success(`${x.label} copied`); }}>{x.value}</Row>)}
        {(it.secret_labels || []).map((l) => <Row key={l} name={l} shown={seen?.field === `field:${l}`} onShow={() => show(`field:${l}`)} onCopy={() => copy(`field:${l}`, l)}>{secret(`field:${l}`)}</Row>)}
        {it.has_notes && <Row name="Notes" shown={seen?.field === "notes"} onShow={() => show("notes")}>{seen?.field === "notes" ? <p className="whitespace-pre-wrap rounded-sm bg-slate-50 p-2 text-sm">{seen.value}</p> : <span className="text-slate-500">Hidden</span>}</Row>}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        {it.url && <a className="btn-line btn-sm" href={it.url} target="_blank" rel="noopener noreferrer"><ExternalLink size={14} />Open the site</a>}
        {it.has_totp && <Code item={it} />}
        {it.can_edit && <More testid={`vault-more-${it.preset}`} items={[["Edit", onEdit, { testid: `vault-edit-${it.preset}` }], ["Old passwords", onHistory], ["Delete", onDelete, { danger: true }]]} />}
      </div>
      {(it.password_changed_at || it.last_used_at) && <p className="mt-2 text-xs text-slate-500">{it.password_changed_at && `Changed ${fmtDate(it.password_changed_at)}`}{it.password_changed_at && it.last_used_at && " · "}{it.last_used_at && `last used ${fmtDate(it.last_used_at)} by ${it.last_used_by}`}</p>}
    </article>
  );
}
