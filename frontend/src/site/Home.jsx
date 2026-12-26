// The home page: a search, then the sections in the order chosen in the website editor.
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, Search } from "lucide-react";
import { SITE_URL } from "../shared/base";
import { fmtDate, plural } from "../shared/format";
import { photoSet, placeUrl } from "../shared/links";
import { useGet, useShared } from "../shared/load";
import { Markdown } from "../shared/markdown";
import { useMeta } from "../shared/meta";
import { Chips, ErrorBox } from "../shared/view";
import { Cards } from "./Card";
import { Opt } from "./Enquiry";
import { BranchCards } from "./parts";
import { BUDGETS, HOMES, LAND, OFFICES, searchUrl, TYPES, useSite, WAYS, WORKS } from "./site";

function SearchForm() {
  const go = useNavigate();
  const towns = useShared("/public/locations", []);
  const [v, setV] = useState({ transaction: "sale", category: "", city: "", max_price: "" });
  const set = (k) => (e) => setV({ ...v, [k]: e.target.value, ...(k === "transaction" ? { max_price: "" } : {}) });
  const box = "w-full min-w-0 appearance-none bg-white px-4 pb-3 pt-7 text-[15px] font-medium text-slate-900 focus:outline-none focus-visible:outline-2 focus-visible:-outline-offset-2";
  const field = (k, name, children, testid) => <label className="relative block"><span className="pointer-events-none absolute left-4 top-2.5 text-xs text-slate-500">{name}</span><select className={box} value={v[k]} onChange={set(k)} data-testid={testid}>{children}</select></label>;
  return (
    <form onSubmit={(e) => { e.preventDefault(); go(searchUrl(v)); }} className="grid grid-cols-2 gap-px overflow-hidden rounded-sm bg-slate-200 shadow-xl lg:grid-cols-[1fr_1fr_1fr_1fr_auto]" role="search" data-testid="hero-search-form">
      {field("transaction", "I want to", <Opt list={WAYS.map((w) => [w.value, w.label])} />, "hero-transaction-select")}
      {field("category", "What", <><option value="">Anything</option><Opt list={TYPES.map((t) => [t.value, t.label])} /></>, "hero-category-select")}
      {field("city", "Where", <><option value="">All towns</option>{towns.map((t) => <option key={t.id} value={t.name}>{t.name}</option>)}</>, "hero-city-select")}
      {field("max_price", { sale: "Price up to", short_stay: "A night, up to" }[v.transaction] || "A month, up to", <><option value="">Any</option><Opt list={BUDGETS[v.transaction]} /></>, "hero-maxprice-input")}
      <button className="col-span-2 flex min-h-[3.25rem] items-center justify-center gap-2 bg-slate-900 px-8 text-[15px] font-medium text-white hover:bg-slate-700 lg:col-span-1" data-testid="hero-search-btn"><Search size={17} />Search</button>
    </form>
  );
}

function Block({ s, fallback, link, linkText, children, dark, className = "", testid }) {
  return (
    <section className={`py-12 sm:py-16 ${className}`} data-testid={testid}>
      <div className="container-x">
        <div className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-2 sm:mb-8">
          <div className="max-w-2xl"><h2 className="font-heading text-2xl font-semibold leading-snug sm:text-3xl">{s.title || fallback}</h2>{s.subtitle && <p className={`mt-2 text-[15px] ${dark ? "text-slate-300" : "text-slate-600"}`}>{s.subtitle}</p>}</div>
          {link && <Link to={link} className={`tap inline-flex items-center gap-1.5 text-sm font-medium ${dark ? "text-slate-300 hover:text-white" : "text-slate-700 hover:text-slate-900"}`}>{linkText}<ArrowRight size={15} /></Link>}
        </div>
        {children}
      </div>
    </section>
  );
}

const TABS = [["Homes", { category: HOMES, transaction: "sale" }], ["Plots and land", { category: LAND, transaction: "sale" }], ["Business space", { category: `${OFFICES},${WORKS}` }], ["To rent", { transaction: "rent,lease" }], ["Short stays", { transaction: "short_stay" }]];
function ByKind({ s }) {
  const [tab, setTab] = useState("Homes");
  const q = TABS.find(([t]) => t === tab)[1];
  const g = useGet("/public/properties", { ...q, limit: 3 });
  return (
    <Block s={s} fallback="Find by kind" link={searchUrl(q)} linkText="See all of these" className="border-y border-slate-200 bg-slate-50" testid="category-tabs-section">
      <Chips value={tab} onChange={setTab} items={TABS.map(([t]) => [t, t])} testid="home-tab" className="!mb-6" />
      {g.error && !g.data ? <ErrorBox error={g.error} onRetry={g.reload} /> : g.data?.items.length ? <div className={g.stale ? "opacity-50 transition-opacity" : ""}><Cards items={g.data.items} swipe /></div>
        : <p className="min-h-32 text-[15px] text-slate-600">{g.data ? <>Nothing of this kind right now. <Link to="/requirement" className="underline">Tell us what you look for</Link> and we will call you.</> : "Loading…"}</p>}
    </Block>
  );
}

function Towns({ s }) {
  const towns = useShared("/public/locations", []);
  if (!towns.length) return null;
  return (
    <Block s={s} fallback="Properties by town" testid="towns-section">
      <div className="grid grid-cols-2 gap-px border border-slate-200 bg-slate-200 lg:grid-cols-5">
        {towns.map((t) => <Link key={t.id} to={placeUrl(t.name)} className="group bg-white p-4 last:odd:col-span-2 hover:bg-slate-50 sm:p-5 lg:last:odd:col-span-1" data-testid={`town-link-${t.slug}`}><h3 className="font-heading text-lg font-semibold group-hover:underline">{t.name}</h3><p className="mt-0.5 text-sm text-slate-500">{t.listings ? plural(t.listings, "listing") : "Nothing right now"}</p>
          <p className="mt-2 hidden text-sm text-slate-500 sm:line-clamp-2">{t.localities.filter((l) => l.listings).slice(0, 4).map((l) => l.name).join(", ")}</p></Link>)}
      </div>
    </Block>
  );
}

const Services = ({ s, list }) => (
  <Block s={s} fallback="What we do" link="/services" linkText="All services" dark className="bg-slate-900 text-white" testid="services-section">
    <div className="grid gap-x-10 sm:grid-cols-2 lg:grid-cols-3">{list.map((x) => <Link key={x.slug} to={`/services/${x.slug}`} className="group border-t border-slate-700 py-3.5 sm:py-5" data-testid={`service-link-${x.slug}`}><h3 className="flex items-center justify-between gap-3 font-heading text-lg font-medium">{x.title}<ArrowRight size={16} className="shrink-0 text-slate-500 transition-transform group-hover:translate-x-1 group-hover:text-white" /></h3><p className="mt-1.5 hidden text-sm leading-relaxed text-slate-400 sm:block">{x.summary}</p></Link>)}</div>
  </Block>
);

const Why = ({ s, list }) => (
  <Block s={s} fallback="Why people come to us" className="border-t border-slate-200 bg-slate-50" testid="why-section">
    <div className={s.image ? "grid gap-10 lg:grid-cols-[1fr_1.3fr] lg:items-center" : ""}>
      {s.image && <img {...photoSet(s.image, "(min-width: 1024px) 40vw, 100vw")} alt="" loading="lazy" className="aspect-[4/3] w-full object-cover" />}
      <div className="grid gap-x-10 gap-y-7 sm:grid-cols-2">{list.map((w) => <div key={w.title}><h3 className="font-heading text-lg font-semibold">{w.title}</h3><p className="mt-1.5 text-[15px] leading-relaxed text-slate-600">{w.body}</p></div>)}</div>
    </div>
  </Block>
);

export function PostCard({ p }) {
  return (
    <article className="group relative" data-testid={`post-card-${p.slug}`}>
      <div className="aspect-[16/10] overflow-hidden bg-slate-100">{p.cover_image && <img {...photoSet(p.cover_image, "(min-width: 768px) 33vw, 100vw")} alt="" loading="lazy" className="h-full w-full object-cover" />}</div>
      <p className="mt-4 text-[13px] text-slate-500">{fmtDate(p.published_at)} · {plural(p.reading_minutes, "minute")} to read</p>
      <h3 className="mt-1 font-heading text-lg font-semibold leading-snug"><Link to={`/insights/${p.slug}`} className="after:absolute after:inset-0 group-hover:underline">{p.title}</Link></h3><p className="mt-1.5 line-clamp-3 text-[15px] leading-relaxed text-slate-600">{p.excerpt}</p>
    </article>
  );
}
function Guides({ s }) {
  const g = useGet("/public/posts", { limit: 3 });
  if (!g.data?.items.length) return null;
  return <Block s={s} fallback="Guides" link="/insights" linkText="All guides" testid="insights-teaser"><div className="swipe md:!grid-cols-3 md:gap-8">{g.data.items.map((p) => <PostCard key={p.slug} p={p} />)}</div></Block>;
}

const WAYS_IN = [["Looking for a property?", "Tell us the area and your budget. We call you when something fits.", "/requirement", "Tell us what you look for", "buyers"], ["Have a property?", "We sell it, let it or look after it for you.", "/list-property", "List your property", "owners"], ["Rather talk?", "Ask for a call, or visit a branch near you.", "/contact", "Contact us", "contact"]];

const rows = (list) => (list.length > 3 ? list.slice(0, list.length - (list.length % 3)) : list); // no half-empty last row

export default function Home() {
  const site = useSite();
  const c = site.content;
  const featured = useGet("/public/properties", { featured: true, limit: 6 });
  const recent = useGet("/public/properties", { limit: 6 });
  const towns = [...new Set(site.branches.map((b) => b.city))];
  const where = towns.length ? towns.join(", ") : "Perundurai, Erode, Kadambur, Sathyamangalam and Namakkal";
  useMeta({ title: c.seo?.title || `Property services in ${where}`, description: c.seo?.description || `Verified homes, plots, shops, offices, warehouses and factory sheds for sale, rent and lease in ${where}. Property management, short stays and co-investment.`, path: "/",
    jsonLd: { "@context": "https://schema.org", "@type": "RealEstateAgent", "@id": `${SITE_URL}/#org`, name: "Sellandiamman Estates", url: SITE_URL, logo: `${SITE_URL}/icon-512.png`, image: `${SITE_URL}/og-image.jpg`, telephone: site.phone, email: site.email,
      address: { "@type": "PostalAddress", streetAddress: site.address, addressRegion: "Tamil Nadu", addressCountry: "IN" }, areaServed: towns.map((t) => ({ "@type": "City", name: t })) } });
  const top = featured.data?.items || [];
  // what is already shown above is not shown again, unless little would be left
  const shows = c.sections.some((s) => s.type === "featured" && s.visible);
  const fresh = (recent.data?.items || []).filter((p) => !shows || !top.some((x) => x.listing_id === p.listing_id));
  const h = c.hero;
  const draw = (s) => {
    switch (s.type) {
      case "featured": return top.length > 0 && <Block key={s.id} s={s} fallback="Chosen for you" link="/properties" linkText="All properties" testid="section-featured"><Cards items={rows(top)} swipe /></Block>;
      case "recent": return recent.error && !recent.data ? <div key={s.id} className="container-x py-12"><ErrorBox error={recent.error} onRetry={recent.reload} /></div>
        : fresh.length > 0 && <Block key={s.id} s={s} fallback="New on the website" link="/properties" linkText="All properties" testid="section-recent"><Cards items={rows(fresh)} swipe /></Block>;
      case "category_tabs": return <ByKind key={s.id} s={s} />;
      case "locations": return <Towns key={s.id} s={s} />;
      case "services": return c.services.length > 0 && <Services key={s.id} s={s} list={c.services} />;
      case "stats": return s.items?.length > 0 && <Block key={s.id} s={{ ...s, title: s.title || "In figures" }} testid="stats-section"><dl className="grid grid-cols-2 gap-6 md:grid-cols-4">{s.items.map((i) => <div key={i.label} className="flex flex-col-reverse justify-end"><dt className="mt-1 text-sm text-slate-600">{i.label}</dt><dd className="font-heading text-3xl font-semibold tabular sm:text-4xl">{i.value}</dd></div>)}</dl></Block>;
      case "why": return c.why.length > 0 && <Why key={s.id} s={s} list={c.why} />;
      case "insights": return <Guides key={s.id} s={s} />;
      case "testimonials": return c.testimonials.length > 0 && <Block key={s.id} s={s} fallback="What people say" className="border-t border-slate-200 bg-slate-50" testid="testimonials-section"><div className="swipe md:!grid-cols-3">{c.testimonials.map((t) => <figure key={t.quote} className="flex flex-col bg-white p-5 sm:p-6"><blockquote className="text-[15px] leading-relaxed text-slate-700">“{t.quote}”</blockquote><figcaption className="mt-auto pt-4 text-sm font-semibold">{t.name}</figcaption></figure>)}</div></Block>;
      case "text": return (s.body || s.title) && <section key={s.id} className="container-x py-12 sm:py-16" data-testid="text-section">{s.title && <h2 className="font-heading text-2xl font-semibold sm:text-3xl">{s.title}</h2>}<div className="mt-4"><Markdown text={s.body} /></div></section>;
      case "branches": return site.branches.length > 0 && <Block key={s.id} s={s} fallback="Our branches" link="/contact" linkText="Contact" testid="branches-section"><BranchCards branches={site.branches} /></Block>;
      case "cta": return <section key={s.id} className="border-t border-slate-200 bg-slate-50 py-12 sm:py-16" data-testid="cta-section"><div className="container-x grid gap-8 md:grid-cols-3">{WAYS_IN.map(([title, text, to, button, id]) => <div key={to}><h2 className="font-heading text-xl font-semibold">{title}</h2><p className="mb-5 mt-1.5 text-[15px] text-slate-600">{text}</p><Link to={to} className={id === "buyers" ? "btn-dark" : "btn-line"} data-testid={`cta-${id}`}>{button}</Link></div>)}</div></section>;
      default: return null;
    }
  };
  return (
    <>
      <section className="relative isolate bg-slate-900">
        <img {...photoSet(h.image || "/images/villa.jpg", "100vw", 1600)} alt="" fetchPriority="high" className="absolute inset-0 -z-10 h-full w-full object-cover" /><div className="absolute inset-0 -z-10 bg-slate-950/60" />
        <div className="container-x py-14 sm:py-24 lg:py-28">
          <h1 className="max-w-3xl font-heading text-[2.1rem] font-semibold leading-[1.1] text-white sm:text-5xl lg:text-6xl" data-testid="hero-title">{h.title}</h1>
          {h.subtitle && <p className="mt-4 max-w-xl text-base leading-relaxed text-slate-200 sm:mt-5 md:text-lg">{h.subtitle}</p>}
          {h.show_search !== false && <div className="mt-8 max-w-5xl sm:mt-10"><SearchForm /></div>}
          <p className="mt-5 text-[15px] text-slate-200">Not what you need? <Link to="/requirement" className="font-semibold text-white underline underline-offset-4" data-testid="hero-requirement-link">Tell us what you look for</Link>.</p>
        </div>
      </section>
      {c.sections.filter((s) => s.visible).map(draw)}
    </>
  );
}
