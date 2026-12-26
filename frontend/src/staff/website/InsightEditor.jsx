import { useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Bold, Heading2, Heading3, ImageIcon, Italic, Link2, List, ListOrdered, Quote } from "lucide-react";
import { del, patch, upload } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDateTime, nowLocal, plural } from "../../shared/format";
import { useUnsaved } from "../../shared/guard";
import { photo, shareUrl } from "../../shared/links";
import { forget, useGet } from "../../shared/load";
import { Markdown } from "../../shared/markdown";
import { POST_KINDS } from "../../shared/posts";
import { useAuth } from "../../shared/session";
import Share from "../../shared/Share";
import { Do, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { AUDIENCE, PostBadge } from "./Insights";
import { PICTURES, Text } from "./parts";

const KEYS = ["title", "slug", "excerpt", "body", "category", "audience", "seo_title", "seo_description", "tags"];
const pickKeys = (p) => ({ ...Object.fromEntries(KEYS.map((k) => [k, p[k] || ""])), tags: (p.tags || []).join(", ") });

export default function InsightEditor() {
  const { id } = useParams();
  const g = useGet(`/posts/${id}`);
  return <Load of={g} what="This article" back="/erp/insights">{(p) => <Editor key={id} p={p} setP={g.set} />}</Load>;
}

function Editor({ p, setP }) {
  const nav = useNavigate();
  const { can } = useAuth();
  const { ask, confirm } = useDialog();
  const win = useWindow();
  const [v, setV] = useState(() => pickKeys(p));
  const [kept, setKept] = useState(v);
  const [see, setSee] = useState(false);
  const [gone, setGone] = useState(false);
  const area = useRef(null);
  const w = can("cms", "w");
  const no = !w;
  const typed = !gone && JSON.stringify(v) !== JSON.stringify(kept);
  useUnsaved(typed, "what you wrote");
  const set = (k) => (x) => setV((s) => ({ ...s, [k]: x }));
  const save = (more, said) => act(async () => {
    const next = await patch(`/posts/${p.id}`, { ...v, tags: v.tags.split(",").map((t) => t.trim()).filter(Boolean), ...more });
    setP(next); setV(pickKeys(next)); setKept(pickKeys(next)); forget("/public/");
    return next;
  }, said);
  const cover = async (e) => { const file = e.target.files[0]; e.target.value = ""; if (file) act(async () => { const r = await upload(`/posts/${p.id}/cover`, { file }); setP({ ...p, ...r }); }, "Cover changed"); };
  const remove = async () => { if (!await confirm({ title: "Delete this article?", body: "It disappears from the website too.", okLabel: "Delete it", tone: "danger" })) return; if (await act(() => del(`/posts/${p.id}`), "Deleted")) { setGone(true); setKept(v); setTimeout(() => nav("/erp/insights", { replace: true }), 0); } };

  // The buttons above the text put its marks around the chosen words, or at the start of the line
  const mark = (before, after = "", line = false) => {
    const el = area.current; if (!el) return;
    const { selectionStart: a, selectionEnd: b, value } = el;
    const words = value.slice(a, b) || (line ? "" : "text");
    const from = line ? value.lastIndexOf("\n", a - 1) + 1 : a;
    const next = line ? value.slice(0, from) + before + value.slice(from) : value.slice(0, a) + before + words + after + value.slice(b);
    const at = line ? b + before.length : a + before.length + words.length;
    set("body")(next);
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(at, at); });
  };
  const picture = async (e) => {
    const file = e.target.files[0]; e.target.value = ""; if (!file) return;
    const at = area.current ? area.current.selectionStart : v.body.length;
    const r = await act(() => upload(`/posts/${p.id}/image`, { file }), "Photo added to the text");
    if (r) setV((s) => ({ ...s, body: `${s.body.slice(0, at).trimEnd()}\n\n${r.markdown}\n\n${s.body.slice(at).trimStart()}` }));
  };
  const link = async () => { const url = await ask({ title: "Add a link", label: "Address", placeholder: "https://… or /contact", okLabel: "Add it" }); if (url) mark("[", `](${url})`); };
  const bar = [[Heading2, "Heading", () => mark("## ", "", true)], [Heading3, "Small heading", () => mark("### ", "", true)], [Bold, "Bold", () => mark("**", "**")], [Italic, "Italics", () => mark("_", "_")], [List, "List", () => mark("- ", "", true)], [ListOrdered, "Numbered list", () => mark("1. ", "", true)], [Quote, "Quote", () => mark("> ", "", true)], [Link2, "Link", link]];
  const icon = "rounded-sm p-2 text-slate-600 hover:bg-white hover:text-slate-900";
  const words = v.body.trim().split(/\s+/).filter(Boolean).length;
  const live = p.status === "published";
  return (
    <div data-testid="post-editor">
      <PageHeader title={v.title || "Article"} back={["/erp/insights", "Insights"]} sub={live ? (p.audience === "investors" ? "In the investors' portal" : <a className="underline" href={`/insights/${p.slug}`} target="_blank" rel="noopener noreferrer">/insights/{p.slug}</a>) : p.status === "scheduled" ? `Goes on the website ${fmtDateTime(p.publish_at)}` : "Only staff can see it"}>
        <PostBadge p={p} testid="post-status" />
        {can("cms", "p") && !live && <Do className="btn-dark" onClick={() => save({ status: "published" }, "Published")} data-testid="post-publish-btn">Publish</Do>}
        {w && <Do className={live ? "btn-dark" : "btn-line"} disabled={!typed} busyText="Saving…" onClick={() => save({}, "Saved")} data-testid="post-save-btn">{typed ? "Save" : "Saved"}</Do>}
        <More items={[can("cms", "p") && !live && [p.status === "scheduled" ? "Another time" : "Publish later", () => win.open("later"), { testid: "post-schedule-btn" }], can("cms", "p") && p.status !== "draft" && [live ? "Take it off the website" : "Do not publish it", () => save({ status: "draft" }, "A draft again"), { testid: "post-unpublish-btn" }], w && ["Delete", remove, { danger: true, testid: "post-delete-btn" }]]} />
      </PageHeader>
      <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[minmax(0,1fr)_19rem]">
        <Section title="Text" actions={<button type="button" className="btn-line btn-sm" onClick={() => setSee(!see)}>{see ? "Write" : "See how it looks"}</button>}>
          <div className="space-y-4">
            <Text label="Title" value={v.title} max={160} disabled={no} onChange={set("title")} testid="post-title-input" /><Text label="In short, for lists and Google" value={v.excerpt} rows={2} max={400} disabled={no} onChange={set("excerpt")} />
            {see ? <div className="min-h-[24rem] rounded-sm border border-slate-200 p-4 sm:p-6"><Markdown text={v.body} /></div> : <div>
              {w && <div className="flex flex-wrap items-center gap-0.5 rounded-t-sm border border-b-0 border-slate-300 bg-slate-50 p-1" role="toolbar" aria-label="Text marks">{bar.map(([I, name, fn]) => <button key={name} type="button" className={icon} onClick={fn} title={name} aria-label={name}><I size={16} /></button>)}<label className={`${icon} cursor-pointer`} title="Photo"><ImageIcon size={16} /><span className="sr-only">Photo</span><input type="file" accept={PICTURES} className="hidden" onChange={picture} data-testid="post-image-input" /></label></div>}
              <textarea ref={area} className={`inp min-h-[26rem] text-[15px] leading-7 ${w ? "!rounded-t-none" : ""}`} value={v.body} maxLength={40000} onChange={(e) => set("body")(e.target.value)} disabled={no} aria-label="Text" data-testid="post-body-input" /><p className="hint">{plural(words, "word")}, about {plural(Math.max(1, Math.round(words / 200)), "minute")} to read</p></div>}
          </div>
        </Section>
        <div className="space-y-4 sm:space-y-6">
          <Section title="Cover photo">{p.cover_image ? <img src={photo(p.cover_image, 960)} alt="" className="aspect-[16/10] w-full rounded-sm object-cover" /> : <p className="text-sm text-slate-500">None yet. Articles with a photo are opened more.</p>}{w && <label className="btn-line btn-sm mt-3 cursor-pointer">{p.cover_image ? "Another photo" : "Add a photo"}<input type="file" accept={PICTURES} className="hidden" onChange={cover} data-testid="post-cover-input" /></label>}</Section>
          {live && p.audience !== "investors" && <Section title="Share it"><Share url={shareUrl("i", p.slug)} text={p.title} social testid="post-share" /></Section>}
          <Section title="Details"><div className="space-y-3">
            <label className="block"><span className="lbl">Kind</span><select className="inp" value={v.category} onChange={(e) => set("category")(e.target.value)} disabled={no}>{POST_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}</select></label>
            <label className="block"><span className="lbl">Who can read it</span><select className="inp" value={v.audience} onChange={(e) => set("audience")(e.target.value)} disabled={no} data-testid="post-audience">{AUDIENCE.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}</select></label>
            <Text label="Words to find it by" value={v.tags} disabled={no} onChange={set("tags")} hint="With commas between them" />
            <Text label="Address of the page" value={v.slug} max={90} disabled={no} onChange={set("slug")} mono hint={live ? "Links already sent stop working when you change it." : ""} />
            <Text label="Title on Google" value={v.seo_title} max={160} disabled={no} onChange={set("seo_title")} hint="Blank: the title above" /><Text label="Description on Google" value={v.seo_description} rows={3} max={300} disabled={no} onChange={set("seo_description")} hint="Blank: the short text above" />
            <p className="text-xs text-slate-500">By {p.author_name}, changed {fmtDateTime(p.updated_at)}</p></div></Section>
        </div>
      </div>
      <FormDialog {...win.is("later")} title="Publish later" submitLabel="Plan it" fields={[{ name: "publish_at", label: "Day and time", type: "datetime-local", required: true, full: true, min: nowLocal(), hint: "It appears within 15 minutes of that time." }]} onSubmit={async (x) => { if (!await save({ status: "scheduled", publish_at: `${x.publish_at}:00+05:30` }, "Planned")) throw new Error("It could not be planned."); }} />
    </div>
  );
}
