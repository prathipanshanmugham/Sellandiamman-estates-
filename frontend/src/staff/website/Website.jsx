// The website's own words and pictures. Everything stays a draft until it is put on the website.
import { useEffect, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { post, put } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { fmtDateTime } from "../../shared/format";
import { useUnsaved } from "../../shared/guard";
import { slugify } from "../../shared/links";
import { forget, useFilters, useGet } from "../../shared/load";
import { Markdown } from "../../shared/markdown";
import { useAuth } from "../../shared/session";
import { Badge, Do, Line, Load, PageHeader, Section, Tabs } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { ListEdit, PhotoPick, swap, Text, UpDown } from "./parts";

const BLOCKS = {
  featured: ["Chosen properties", "The ones marked “on the home page”"], category_tabs: ["Browse by kind", "Homes, land, commercial, rentals, short stays"], locations: ["Towns", "Every town with its number of listings"], recent: ["New listings", "The latest six"],
  services: ["Services", "From the Services tab"], stats: ["Numbers", "Up to six, such as “5 branches”"], why: ["Why us", "From the Why us tab, with a photo"], insights: ["Insights", "The latest three articles"], testimonials: ["Reviews", "From the Reviews tab"], text: ["Your own text", "A heading and text"], cta: ["For buyers, tenants and owners", "Three boxes with a button"], branches: ["Branches", "With phone, WhatsApp and the way there"],
};
const FORMAT = "## makes a heading, - a list, **bold**, [words](/contact) a link";
const LEGAL = [["privacy", "Privacy policy"], ["terms", "Terms"], ["disclaimer", "About the listings"], ["cookies", "Cookies"]];

export default function Website() {
  const g = useGet("/cms/site");
  return <Load of={g} what="The website">{(d) => <Editor key={d.draft_saved_at || d.published_at || "first"} d={d} reload={g.reload} />}</Load>;
}

function Editor({ d, reload }) {
  const { can } = useAuth();
  const { confirm } = useDialog();
  const [tab, setTab] = useFilters({ tab: "home" });
  const [c, setC] = useState(d.draft);
  const [kept, setKept] = useState(d.draft);
  const [dirty, setDirty] = useState(d.dirty);
  const [legal, setLegal] = useState("privacy");
  const w = can("cms", "w");
  const no = !w;
  const typed = JSON.stringify(c) !== JSON.stringify(kept);
  useUnsaved(typed, "what you changed on the website");
  useEffect(() => { setDirty(d.dirty); }, [d.dirty]);
  const set = (change) => setC((s) => ({ ...s, ...change }));
  const save = async (said = "Draft saved") => { const r = await act(() => put("/cms/site/draft", c), said); if (!r) return false; setC(r.draft); setKept(r.draft); setDirty(true); return true; };
  const look = async () => {
    const tabOpened = window.open("", "_blank"); // opened at once: a phone's browser refuses a window that comes later
    if (typed && !await save(null)) { tabOpened?.close(); return; }
    const url = `${process.env.PUBLIC_URL || ""}/?preview=draft`;
    if (tabOpened) { tabOpened.opener = null; tabOpened.location.href = url; } else window.location.assign(url);
  };
  const publish = async () => {
    if (!await confirm({ title: "Put this on the website?", body: "Everyone sees it at once. What was there before is kept under Earlier versions.", okLabel: "Put it on the website" })) return;
    if (typed && !await save(null)) return;
    if (await act(() => post("/cms/site/publish"), "It is on the website now")) { forget("/public/"); await reload(); }
  };
  const drop = async () => { if (await confirm({ title: "Throw the draft away?", body: "It goes back to what the website shows now.", okLabel: "Throw it away", tone: "danger" }) && await act(() => post("/cms/site/discard"), "Draft thrown away")) { setKept(c); reload(); } };
  const restore = async (h) => { if (await confirm({ title: "Bring this version back?", body: `From ${fmtDateTime(h.published_at)}. It becomes the draft: look at it, then put it on the website.${typed ? " What you have not saved is lost." : ""}`, okLabel: "Bring it back" }) && await act(() => post(`/cms/site/restore/${h.id}`), "It is the draft now")) { setKept(c); reload(); } };
  const waiting = dirty || typed;
  const block = (i, change) => set({ sections: c.sections.map((s, j) => (j === i ? { ...s, ...change } : s)) });
  const missing = Object.keys(BLOCKS).filter((t) => t === "text" || !c.sections.some((s) => s.type === t));
  const hero = (change) => set({ hero: { ...c.hero, ...change } });
  const about = (change) => set({ about: { ...c.about, ...change } });
  const seo = (change) => set({ seo: { ...c.seo, ...change } });
  const two = "grid gap-4 sm:grid-cols-2";
  return (
    <div data-testid="website-editor">
      <PageHeader title="Website" sub={d.published_at ? `Last changed ${fmtDateTime(d.published_at)} by ${d.published_by}` : undefined}>
        <Badge v="x" tone={waiting ? "amber" : "green"} text={typed ? "Not saved" : waiting ? "Draft, not on the website" : "On the website"} testid="cms-status" />
        {can("cms", "p") && <Do className="btn-dark" disabled={!waiting} onClick={publish} data-testid="cms-publish-btn">Put it on the website</Do>}
        {w && <Do className="btn-line" disabled={!typed} busyText="Saving…" onClick={() => save()} data-testid="cms-save-btn">Save the draft</Do>}
        <button type="button" className="btn-line" onClick={look} data-testid="cms-preview-btn">See it</button>
        <More name="" small={false} items={[w && waiting && ["Throw the draft away", drop, { danger: true }]]} />
      </PageHeader>
      <Tabs value={tab.tab} onChange={(t) => setTab({ tab: t })} items={[["home", "Home page"], ["services", "Services"], ["why", "Why us"], ["faq", "Questions"], ["about", "About and contact"], ["reviews", "Reviews"], ["legal", "Legal pages"], ["search", "Google"], ["versions", "Earlier versions"]]} />

      {tab.tab === "home" && <div className="space-y-4 sm:space-y-6">
        <Section title="Top of the page"><div className="grid gap-5 lg:grid-cols-2">
          <div className="space-y-4"><Text label="Small line above" value={c.hero.eyebrow} max={120} disabled={no} onChange={(eyebrow) => hero({ eyebrow })} /><Text label="Headline" value={c.hero.title} max={140} disabled={no} onChange={(title) => hero({ title })} testid="cms-hero-title" /><Text label="Line below" value={c.hero.subtitle} max={300} rows={2} disabled={no} onChange={(subtitle) => hero({ subtitle })} />
            <label className="tap flex items-center gap-2 text-sm"><input type="checkbox" checked={c.hero.show_search !== false} disabled={no} onChange={(e) => hero({ show_search: e.target.checked })} />Show the property search</label></div>
          <div><p className="lbl">Photo behind it</p><PhotoPick wide value={c.hero.image} disabled={no} onChange={(image) => hero({ image })} /></div></div></Section>
        <Section title="Notice on every page"><Text label="A thin line at the very top. Blank: none" value={c.announcement} max={200} disabled={no} onChange={(announcement) => set({ announcement })} hint="Such as: the office is closed for Pongal" /></Section>
        <Section title="The rest of the page, from top to bottom" testid="cms-sections"><ol className="space-y-2">{c.sections.map((s, i) => { const [name, what] = BLOCKS[s.type] || [s.type, ""]; return (
          <li key={s.id} className={`rounded-sm border p-3 ${s.visible ? "border-slate-200" : "border-dashed border-slate-300 bg-slate-50"}`} data-testid={`cms-section-${s.type}`}>
            <div className="flex flex-wrap items-center gap-2"><span className="min-w-0 flex-1 basis-40"><span className="text-sm font-medium">{name}</span><span className="block text-xs text-slate-500">{what}</span></span>
              {w && <><button type="button" className="btn-line btn-sm" onClick={() => block(i, { visible: !s.visible })} aria-pressed={s.visible} data-testid={`cms-toggle-${s.type}`}>{s.visible ? <><Eye size={14} />Shown</> : <><EyeOff size={14} />Hidden</>}</button><UpDown i={i} n={c.sections.length} onMove={(step) => set({ sections: swap(c.sections, i, step) })} onRemove={s.type === "text" ? () => set({ sections: c.sections.filter((_, j) => j !== i) }) : undefined} /></>}</div>
            {s.visible && s.type !== "cta" && <div className={`mt-3 ${two}`}><Text label="Heading" value={s.title} max={160} disabled={no} onChange={(title) => block(i, { title })} />{!["category_tabs", "testimonials", "stats"].includes(s.type) && <Text label="Small line above" value={s.eyebrow} max={60} disabled={no} onChange={(eyebrow) => block(i, { eyebrow })} />}
              {["locations", "featured", "recent", "insights", "branches"].includes(s.type) && <div className="sm:col-span-2"><Text label="Line below" value={s.subtitle} max={300} disabled={no} onChange={(subtitle) => block(i, { subtitle })} /></div>}
              {s.type === "why" && <div><p className="lbl">Photo</p><PhotoPick value={s.image} disabled={no} onChange={(image) => block(i, { image })} /></div>}
              {s.type === "text" && <div className="sm:col-span-2"><Text label="Text" value={s.body} rows={6} max={6000} disabled={no} onChange={(body) => block(i, { body })} hint={FORMAT} /></div>}
              {s.type === "stats" && <div className="sm:col-span-2"><ListEdit items={s.items || []} disabled={no} max={6} add="Another number" blank={() => ({ value: "", label: "" })} onChange={(items) => block(i, { items })}>{(x, change) => <div className="grid grid-cols-[6rem_1fr] gap-2"><Text label="Number" value={x.value} max={12} disabled={no} onChange={(value) => change({ value })} /><Text label="Of what" value={x.label} max={40} disabled={no} onChange={(label) => change({ label })} /></div>}</ListEdit></div>}</div>}
          </li>); })}</ol>
          {w && missing.length > 0 && <select className="inp mt-3 sm:!w-auto" value="" onChange={(e) => { const t = e.target.value; if (t) set({ sections: [...c.sections, { id: `${t}-${Date.now().toString(36)}`, type: t, visible: true, title: t === "text" ? "" : BLOCKS[t][0], eyebrow: "", subtitle: "", body: "", items: [] }] }); }} aria-label="Add a part" data-testid="cms-add-section"><option value="">Add a part…</option>{missing.map((t) => <option key={t} value={t}>{BLOCKS[t][0]}</option>)}</select>}</Section>
      </div>}
      {tab.tab === "services" && <Section title="Services" note="Each has its own page."><ListEdit items={c.services} disabled={no} max={16} add="Another service" blank={() => ({ slug: "", title: "", summary: "", points: [], fresh: true })} onChange={(services) => set({ services })}>{(s, change) => <>
        <div className={two}><Text label="Name" value={s.title} max={80} disabled={no} onChange={(title) => change({ title, ...(s.fresh ? { slug: slugify(title) } : {}) })} /><Text label="Address of its page" value={s.slug} max={60} disabled={no} onChange={(slug) => change({ slug: slug.toLowerCase().replace(/[^a-z0-9-]/g, ""), fresh: false })} hint={`/services/${s.slug || "…"}`} /></div>
        <Text label="In short" value={s.summary} max={300} rows={2} disabled={no} onChange={(summary) => change({ summary })} /><Text label="What we do, one on each line" value={(s.points || []).join("\n")} rows={4} disabled={no} onChange={(x) => change({ points: x.split("\n") })} /></>}</ListEdit></Section>}
      {tab.tab === "why" && <Section title="Why us"><ListEdit items={c.why} disabled={no} max={8} add="Another point" blank={() => ({ title: "", body: "" })} onChange={(why) => set({ why })}>{(x, change) => <div className="grid gap-3 sm:grid-cols-[1fr_2fr]"><Text label="Point" value={x.title} max={80} disabled={no} onChange={(title) => change({ title })} /><Text label="More about it" value={x.body} max={300} rows={2} disabled={no} onChange={(body) => change({ body })} /></div>}</ListEdit></Section>}
      {tab.tab === "faq" && <Section title="Questions people ask" note="Short, clear answers are also what Google and AI assistants quote."><ListEdit items={c.faq} disabled={no} max={30} add="Another question" blank={() => ({ q: "", a: "" })} onChange={(faq) => set({ faq })}>{(x, change) => <><Text label="Question" value={x.q} max={200} disabled={no} onChange={(q) => change({ q })} /><Text label="Answer" value={x.a} max={1200} rows={3} disabled={no} onChange={(a) => change({ a })} /></>}</ListEdit></Section>}
      {tab.tab === "about" && <div className="space-y-4 sm:space-y-6"><Section title="About page"><div className="grid gap-5 lg:grid-cols-[2fr_1fr]"><div className="space-y-4"><Text label="Heading" value={c.about.title} max={120} disabled={no} onChange={(title) => about({ title })} /><Text label="Text" value={c.about.body} rows={12} max={6000} disabled={no} onChange={(body) => about({ body })} hint={FORMAT} /></div><div><p className="lbl">Photo</p><PhotoPick wide value={c.about.image} disabled={no} onChange={(image) => about({ image })} /></div></div></Section>
        <Section title="Contact page and footer" note="Addresses and phone numbers are under Branches & places."><div className={two}><Text label="Contact page, first line" value={c.contact_intro} max={300} rows={2} disabled={no} onChange={(contact_intro) => set({ contact_intro })} /><Text label="Footer, line about the company" value={c.footer_tagline} max={300} rows={2} disabled={no} onChange={(footer_tagline) => set({ footer_tagline })} /></div></Section></div>}
      {tab.tab === "reviews" && <Section title="Reviews" note="Only real ones, with the customer's permission."><ListEdit items={c.testimonials} disabled={no} max={9} add="Another review" blank={() => ({ quote: "", name: "" })} onChange={(testimonials) => set({ testimonials })}>{(x, change) => <div className="grid gap-3 sm:grid-cols-[2fr_1fr]"><Text label="What they said" value={x.quote} max={400} rows={2} disabled={no} onChange={(quote) => change({ quote })} /><Text label="Name and place" value={x.name} max={80} disabled={no} onChange={(name) => change({ name })} /></div>}</ListEdit></Section>}
      {tab.tab === "legal" && <Section title="Legal pages" note="Have a lawyer read them before you rely on them."><div className="mb-4 flex flex-wrap gap-2">{LEGAL.map(([k, name]) => <button key={k} type="button" className={`chip ${legal === k ? "chip-on" : ""}`} aria-pressed={legal === k} onClick={() => setLegal(k)}>{name}</button>)}</div>
        <div className="grid gap-5 lg:grid-cols-2"><Text label="Text" value={c.legal[legal]} rows={22} max={20000} disabled={no} onChange={(x) => set({ legal: { ...c.legal, [legal]: x } })} hint={FORMAT} /><div className="min-w-0"><p className="lbl">How it looks</p><div className="max-h-[34rem] overflow-y-auto rounded-sm border border-slate-200 p-4"><Markdown text={c.legal[legal]} /></div></div></div></Section>}
      {tab.tab === "search" && <Section title="How the home page looks on Google"><div className="grid gap-5 lg:grid-cols-2"><div className="space-y-4"><Text label="Title" value={c.seo.title} max={70} disabled={no} onChange={(title) => seo({ title })} hint="Blank: made from your towns" /><Text label="Description" value={c.seo.description} max={170} rows={3} disabled={no} onChange={(description) => seo({ description })} /></div>
        <div className="h-fit rounded-sm border border-slate-200 p-4"><p className="truncate text-lg text-[#1a0dab]">{c.seo.title || "Property services in Perundurai, Erode, Kadambur"} | Sellandiamman Estates</p><p className="text-xs text-[#006621]">{window.location.host}</p><p className="mt-1 text-sm text-slate-600">{c.seo.description || "Homes, plots, shops, offices and factory sheds for sale, rent and lease"}</p></div></div>
        <p className="mt-4 border-t border-slate-100 pt-4 text-sm text-slate-600">Listings, towns, articles and branches are described for Google and AI assistants by themselves. What helps most: register the site in Google Search Console with /sitemap.xml, make a Google Business Profile for each branch, and answer the questions on this website plainly.</p></Section>}
      {tab.tab === "versions" && <Section title="Earlier versions" note="The last 15 that were on the website.">{d.history.length ? d.history.map((h, i) => <Line key={h.id} title={fmtDateTime(h.published_at)} sub={`${h.by}${i ? "" : " · on the website now"}`} right={w && i > 0 && <Do className="btn-line btn-sm" onClick={() => restore(h)}>Bring it back</Do>} />) : <p className="text-sm text-slate-500">Nothing yet.</p>}</Section>}
    </div>
  );
}
