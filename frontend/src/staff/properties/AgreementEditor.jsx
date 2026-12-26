// Writing an agreement: choose the kind, fill in from a record, check the clauses beside the page as it will print.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { FileDown, FileText, Plus, RotateCcw, Trash2, Upload } from "lucide-react";
import { del, errMsg, get, openDocument, openFile, patch, post, upload } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { Field, Finder, FormDialog, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, inr, options } from "../../shared/format";
import { useUnsaved } from "../../shared/guard";
import { useDebounced, useGet, useMedia } from "../../shared/load";
import { PORTAL_NAME, useAuth } from "../../shared/session";
import { Do, ErrorBox, Line, Load, PageHeader, Section, Tabs } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { AgreementBadge } from "../parts/Agreements";

const FROM = { lease: ["Lease", "leases"], property: ["Property", "properties"], deal: ["Deal", "deals"], owner: ["Owner", "owners"], investment: ["Investment", "investors"], investor: ["Investor", "investors"] };
const SENT = ["title", "entity_type", "entity_id", "data", "clauses", "extra_clauses", "paper", "stamp_top_mm", "stamp_value", "estamp_no", "estamp_date"];
const EMPTY = { template: "", title: "", entity_type: null, entity_id: null, data: {}, clauses: null, extra_clauses: [], paper: "legal", stamp_top_mm: 100, stamp_value: null, estamp_no: null, estamp_date: null };
const bodyOf = (v) => ({ template: v.template, ...Object.fromEntries(SENT.map((k) => [k, v[k] === "" ? null : v[k] ?? null])), stamp_top_mm: Number(v.stamp_top_mm) || 0, stamp_value: v.stamp_value === "" || v.stamp_value == null ? null : Number(v.stamp_value), data: v.data || {}, extra_clauses: v.extra_clauses || [] });

/** The agreement as it prints, with the empty band for the stamp paper at the top. */
export function Paper({ blocks, top = 100, stampLine }) {
  return (
    <div className="agreement-paper mx-auto max-w-[44rem] bg-white px-5 py-8 text-[13px] leading-6 text-slate-900 shadow-sm sm:px-12" data-testid="agreement-preview">
      {top > 0 && <div className="mb-6 flex items-center justify-center border-2 border-dashed border-slate-300 px-3 text-center font-body text-xs text-slate-500" style={{ height: Math.min(260, top * 1.6) }}>Empty for the stamp paper, {top} mm</div>}
      {stampLine && <p className="mb-4 text-xs italic text-slate-600">{stampLine}</p>}
      {blocks.map((b, i) => {
        if (b.t === "title") return <h2 key={i} className="text-center text-lg font-bold tracking-wide underline underline-offset-4" style={{ fontFamily: "inherit" }}>{b.text}</h2>;
        if (b.t === "subtitle") return <p key={i} className="mb-4 text-center text-xs text-slate-600">{b.text}</p>;
        if (b.t === "center") return <p key={i} className="my-2 text-center font-semibold">{b.text}</p>;
        if (b.t === "heading") return <p key={i} className="mt-6 font-semibold underline">{b.text}</p>;
        if (b.t === "clause") return <p key={i} className="my-2 text-justify"><span className="mr-1 font-semibold">{b.n}.</span>{b.text}</p>;
        if (b.t === "signatures") return <div key={i} className="mt-10 grid gap-8 sm:grid-cols-2">{b.parties.map((p) => <div key={p.label}><div className="h-12" /><p className="border-t border-slate-400 pt-1 text-xs font-semibold">{p.label}</p><p className="text-xs">{p.name}</p>{p.sub && <p className="text-xs text-slate-600">{p.sub}</p>}</div>)}</div>;
        if (b.t === "witnesses") return <div key={i} className="mt-10"><p className="text-xs font-semibold">WITNESSES:</p><div className="mt-2 grid gap-8 text-xs sm:grid-cols-2"><p>1. Name & address: ____________________</p><p>2. Name & address: ____________________</p></div></div>;
        return <p key={i} className="my-2 text-justify">{b.text}</p>;
      })}
    </div>
  );
}

/** Copies names, addresses, rent and dates from a record. */
function FillFrom({ kinds, onPick, busy }) {
  const { can } = useAuth();
  const mine = kinds.filter((k) => can(FROM[k]?.[1]));
  const [kind, setKind] = useState(mine[0]);
  const [investor, setInvestor] = useState(null);
  const holdings = useGet(kind === "investment" && investor ? `/investors/${investor}` : null);
  if (!mine.length) return null;
  return (
    <Section title="Fill in from a record" note="Names, addresses, rent, dates and the property are copied in. Check them and complete the rest." testid="agreement-source">
      {mine.length > 1 && <div className="mb-3 flex flex-wrap gap-1.5">{mine.map((k) => <button key={k} type="button" className={`chip ${kind === k ? "chip-on" : ""}`} onClick={() => { setKind(k); setInvestor(null); }}>{FROM[k][0]}</button>)}</div>}
      {kind === "investment" ? <div className="space-y-3"><Finder key="inv" kind="investor" value={investor} onChange={setInvestor} testid="agreement-source-record" />{investor && <Load of={holdings} compact>{(d) => (d.holdings.length ? d.holdings.map((h) => <Line key={h.id} onClick={() => onPick("investment", h.id)} title={h.project_name} sub={`${inr(h.amount)} · ${fmtDate(h.date)}`} />) : <p className="text-sm text-slate-500">This investor has no investments yet.</p>)}</Load>}</div>
        : <Finder key={kind} kind={kind} value={null} disabled={busy} onChange={(id) => id && onPick(kind, id)} testid="agreement-source-record" />}
    </Section>
  );
}

export default function AgreementEditor() {
  const { id } = useParams();
  const kinds = useGet("/agreements/templates");
  const g = useGet(id ? `/agreements/${id}` : null);
  if (!id) return <Load of={kinds}>{(t) => <Start kinds={t} />}</Load>;
  return <Load of={g} what="This agreement" back="/erp/agreements">{(a) => <Load of={kinds}>{(t) => <Editor key={a.id} a={a} kinds={t} reload={g.reload} />}</Load>}</Load>;
}

function Start({ kinds }) {
  const [params] = useSearchParams();
  const from = Object.keys(FROM).find((k) => params.get(k));
  const [chosen, setChosen] = useState(null);
  if (chosen) return <Editor key={chosen.key} kinds={kinds} tpl={chosen} from={from ? [from, params.get(from)] : null} />;
  const fits = from ? kinds.filter((t) => t.sources.includes(from)) : kinds;
  return (
    <div data-testid="agreement-templates">
      <PageHeader back={["/erp/agreements", "Agreements"]} title="Which agreement?" sub={from ? `The details of the ${FROM[from][0].toLowerCase()} are filled in.` : undefined} />
      {[...new Set(fits.map((t) => t.group))].map((group) => <section key={group} className="mb-6"><h2 className="mb-2 font-heading text-base font-semibold">{group}</h2><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{fits.filter((t) => t.group === group).map((t) => (
        <button key={t.key} type="button" className="panel p-4 text-left hover:border-slate-400" onClick={() => setChosen(t)} data-testid={`template-${t.key}`}><span className="block font-heading font-semibold text-slate-900">{t.title}</span><span className="mt-1 block text-sm text-slate-600">{t.summary}</span><span className="mt-2 block text-xs text-slate-500">Between {t.parties.map(partyWord).join(" and ")}</span></button>))}</div></section>)}
    </div>
  );
}

const partyWord = (p) => { const w = (/\((.+)\)/.exec(p)?.[1] || p).toLowerCase(); return w.startsWith("sellandiamman") ? "us" : w; };

function Editor({ a, kinds, tpl: given, from, reload }) {
  const nav = useNavigate();
  const { can } = useAuth();
  const { confirm } = useDialog();
  const tpl = given || kinds.find((t) => t.key === a.template);
  const w = can("agreements", "w") && (!a || a.status === "draft");
  const [v, setV] = useState(() => (a ? { ...EMPTY, ...a } : { ...EMPTY, template: tpl.key, data: Object.fromEntries(tpl.fields.filter((f) => f.default !== undefined && f.default !== "").map((f) => [f.key, f.default])) }));
  const [kept, setKept] = useState(() => (a ? JSON.stringify(bodyOf({ ...EMPTY, ...a })) : ""));
  const [busy, setBusy] = useState(false);
  const [gone, setGone] = useState(null); // where to go once nothing is unsaved any more
  const [side, setSide] = useState("write");
  const wide = useMedia("(min-width: 1280px)");
  const win = useWindow();
  const body = useMemo(() => bodyOf(v), [v]);
  const text = JSON.stringify(body);
  const [touched, setTouched] = useState(false);
  const changed = w && !gone && (a ? text !== kept : touched);
  useUnsaved(changed, "your changes to this agreement");
  useEffect(() => { if (gone) nav(gone, { replace: true }); }, [gone]); // eslint-disable-line react-hooks/exhaustive-deps

  const put = useCallback((change) => setV((s) => ({ ...s, ...(typeof change === "function" ? change(s) : change) })), []);
  const set = (change) => { setTouched(true); put(change); };
  const fill = async (kind, rid) => {
    setBusy(true);
    const r = await act(() => get("/agreements/prefill", { template: tpl.key, entity_type: kind || undefined, entity_id: rid || undefined }), kind ? "Details filled in" : undefined);
    if (r) put((s) => ({ data: { ...s.data, ...r.data }, ...(kind ? { entity_type: kind, entity_id: rid, clauses: null } : {}) }));
    setBusy(false);
  };
  useEffect(() => { if (!a) fill(...(from || [])); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // the page beside the form follows what is typed; an older answer never replaces a newer one
  const asked = useDebounced(text, 450);
  const [look, setLook] = useState(null);
  const [fault, setFault] = useState(null);
  useEffect(() => {
    const stop = new AbortController();
    post("/agreements/preview", JSON.parse(asked), { signal: stop.signal }).then((r) => { setLook(r); setFault(null); }, (e) => { if (!stop.signal.aborted) setFault(e); });
    return () => stop.abort();
  }, [asked]);

  const save = async () => {
    setBusy(true);
    try {
      const { template, entity_type: et, entity_id: eid, ...rest } = body;
      if (a) { await patch(`/agreements/${a.id}`, rest); setKept(text); act(async () => true, "Saved"); } else { const r = await post("/agreements", body); act(async () => r, "Draft saved"); setGone(`/erp/agreements/${r.id}`); }
    } catch (e) { act(() => Promise.reject(e)); } finally { setBusy(false); }
  };
  const blank = tpl.fields.filter((f) => f.required && (v.data[f.key] == null || v.data[f.key] === ""));
  const signed = async (e) => { const file = e.target.files[0]; e.target.value = ""; if (file && await act(() => upload(`/agreements/${a.id}/signed`, { file }), "Signed copy saved")) reload(); };
  const file = (kind) => openFile(`/agreements/${a.id}/${kind}`, null, `${a.code} ${a.title}`);
  const remove = async () => { if (await confirm({ title: "Delete this draft?", okLabel: "Delete", tone: "danger" }) && await act(() => del(`/agreements/${a.id}`), "Deleted")) setGone("/erp/agreements"); };
  const copy = () => act(async () => { const r = await post(`/agreements/${a.id}/copy`); setGone(`/erp/agreements/${r.id}`); }, "Copy made");
  const clauses = v.clauses ?? look?.default_clauses ?? [];
  const groups = [...new Set(tpl.fields.map((f) => f.group || "Details"))];
  const clause = (list, name, i) => (
    <li key={`${name}${i}`} className="flex gap-2"><span className="mt-2 w-5 shrink-0 text-right text-xs font-semibold text-slate-500">{name === "extra_clauses" ? clauses.length + i + 1 : i + 1}.</span>
      <textarea rows={Math.max(2, Math.ceil(list[i].length / 62))} className="inp text-[13px] leading-relaxed" value={list[i]} disabled={!w} onChange={(e) => set({ [name]: list.map((x, j) => (j === i ? e.target.value : x)) })} aria-label={`Clause ${i + 1}`} />
      {w && <button type="button" className="self-start p-2 text-slate-500 hover:text-red-700" onClick={() => set({ [name]: list.filter((_, j) => j !== i) })} aria-label={`Remove clause ${i + 1}`}><Trash2 size={15} /></button>}</li>);

  const form = (
    <fieldset disabled={busy && !a} className="min-w-0 space-y-4 sm:space-y-6">
      {w && tpl.sources.length > 0 && <FillFrom kinds={tpl.sources} onPick={fill} busy={busy} />}
      {groups.map((group) => <Section key={group} title={group}><div className="grid gap-x-4 gap-y-3.5 sm:grid-cols-2">{tpl.fields.filter((f) => (f.group || "Details") === group).map((f) => <Field key={f.key} f={{ ...f, name: f.key, required: false, label: f.required ? `${f.label} *` : f.label, readOnly: !w, rows: 2, options: options((f.options || []).map((o) => [o, o])) }} value={v.data[f.key]} values={v.data} onChange={(x) => set((s) => ({ data: { ...s.data, [f.key]: (f.type === "number" || f.type === "money") ? (x === "" ? null : Number(x)) : x } }))} />)}</div></Section>)}
      <Section title={`Clauses (${clauses.length + v.extra_clauses.length})`} note="They follow the details above until you change one by hand." actions={w && v.clauses && <button type="button" className="btn-line btn-sm" onClick={() => set({ clauses: null })}><RotateCcw size={14} />Start from ours again</button>}>
        <ol className="space-y-3">{clauses.map((_, i) => clause(clauses, "clauses", i))}{v.extra_clauses.map((_, i) => clause(v.extra_clauses, "extra_clauses", i))}</ol>
        {w && <button type="button" className="btn-line btn-sm mt-3" onClick={() => set((s) => ({ extra_clauses: [...s.extra_clauses, ""] }))} data-testid="add-clause-btn"><Plus size={14} />Add a clause</button>}
      </Section>
      <Section title="Stamp paper">
        <div className="grid gap-x-4 gap-y-3.5 sm:grid-cols-2">{[{ name: "title", label: "Title in our list", full: true, placeholder: tpl.title, max: 160 }, { name: "paper", label: "Paper", type: "select", required: true, options: options([["legal", "Legal, 8.5 × 14 in (stamp paper)"], ["a4", "A4 (e-stamp)"]]) }, { name: "stamp_top_mm", label: "Empty at the top of page 1 (mm)", type: "number", min: 0, max: 180, hint: "About 100 for stamp paper; 0 when an e-stamp goes in front." }, { name: "stamp_value", label: "Stamp value paid", type: "money", min: 0 }, { name: "estamp_no", label: "Number of the e-stamp", placeholder: "IN-TN…" }, { name: "estamp_date", label: "Date of the e-stamp", type: "date" }].map((f) => <Field key={f.name} f={{ ...f, readOnly: !w }} value={v[f.name]} onChange={(x) => set({ [f.name]: x })} />)}</div>
        {look?.stamp && <div className="mt-4 rounded-sm bg-amber-50 p-3 text-sm text-amber-950" data-testid="stamp-estimate"><p className="font-semibold">Stamp duty: about {look.stamp.duty ? inr(look.stamp.duty) : "-"}{look.stamp.basis ? `, on ${inr(look.stamp.basis)}` : ""}</p><p className="mt-0.5 text-xs">{look.stamp.rate}. {look.stamp.note}</p></div>}
      </Section>
      {a?.documents?.length > 0 && <Section title="Files kept with it">{a.documents.map((d) => <Line key={d.id} title={d.original_name} sub={fmtDateTime(d.created_at)} right={<Do className="btn-line btn-sm" onClick={() => act(() => openDocument(`/documents/${d.id}/link`, d.original_name))}>Open</Do>} />)}</Section>}
    </fieldset>);
  const paper = (
    <div className="min-w-0 xl:sticky xl:top-20 xl:self-start">
      {fault && <ErrorBox error={fault} className="mb-2" />}
      <div className="max-h-[80dvh] overflow-y-auto rounded-sm bg-slate-200 p-2 sm:p-5">{look ? <Paper blocks={look.blocks} top={Number(v.stamp_top_mm) || 0} stampLine={look.stamp_line} /> : !fault && <p className="p-6 text-sm text-slate-600">Preparing the page…</p>}</div>
      <p className="hint">The files also carry “initials of the parties” and page numbers on every page. Have your lawyer read it before it is signed.</p>
    </div>);
  return (
    <div data-testid="agreement-editor">
      <PageHeader back={["/erp/agreements", "Agreements"]} title={a ? a.title : tpl.title} sub={a ? <span className="flex flex-wrap items-center gap-2"><AgreementBadge a={a} />{a.code}{a.finalised_at && ` · final since ${fmtDate(a.finalised_at)}`}</span> : "Not saved yet"}>
        {w && <Do className="btn-dark" disabled={busy || (!!a && !changed)} onClick={save} data-testid="agreement-save-btn">{busy ? "One moment…" : !a ? "Save the draft" : changed ? "Save" : "Saved"}</Do>}
        {a && <><button type="button" className="btn-line" onClick={() => file("pdf")} disabled={changed} data-testid="agreement-pdf-btn"><FileDown size={15} />PDF</button><button type="button" className="btn-line" onClick={() => file("docx")} disabled={changed} data-testid="agreement-docx-btn"><FileText size={15} />Word</button></>}
        {a && w && <button type="button" className="btn-line" disabled={changed} onClick={() => win.open("final")} data-testid="agreement-finalise-btn">Make it final</button>}
        {a && a.status !== "draft" && can("agreements", "w") && <label className="btn-line cursor-pointer" data-testid="agreement-signed-btn"><Upload size={15} />{a.status === "signed" ? "New signed copy" : "Add the signed copy"}<input type="file" accept=".pdf,.jpg,.jpeg,.png" className="sr-only" onChange={signed} /></label>}
        {a && can("agreements", "w") && <More items={[["Make a copy to change", copy], a.status === "draft" && ["Delete the draft", remove, { danger: true }]]} />}
      </PageHeader>
      {wide ? <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] items-start gap-6">{form}{paper}</div> : <><Tabs value={side} onChange={setSide} items={[["write", "Details"], ["paper", "How it prints"]]} />{side === "write" ? form : paper}</>}
      {a && <FormDialog {...win.is("final")} title="Make it final?" submitLabel="Make it final" note={`The text can no longer be changed.${blank.length ? `\n\nStill blank, printed as lines to fill in by hand: ${blank.map((f) => f.label).join(", ")}.` : ""}`} initial={{ share_with: a.viewers || [] }} fields={a.viewers?.length ? [{ name: "share_with", label: "Who sees it in their portal", type: "ticks", options: a.viewers.map((x) => [x, PORTAL_NAME[x]]) }] : []} onSubmit={async (_, once, all) => { await post(`/agreements/${a.id}/finalise`, { share_with: all.share_with || [] }, { once }); act(async () => true, "Final. The PDF is kept with the record."); reload(); }} />}
    </div>
  );
}
