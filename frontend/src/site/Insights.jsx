// Guides and news: the list, and one article.
import { Link, useParams } from "react-router-dom";
import { SITE_URL } from "../shared/base";
import { fmtDate, plural } from "../shared/format";
import { photo, photoSet, shareUrl } from "../shared/links";
import { useFilters, useGet, usePaged } from "../shared/load";
import { Markdown } from "../shared/markdown";
import { useMeta } from "../shared/meta";
import { postKind, POST_KINDS } from "../shared/posts";
import Share from "../shared/Share";
import { Chips, ErrorBox, Pager, Waiting } from "../shared/view";
import { PostCard } from "./Home";
import { Crumbs, Heading, Loaded } from "./parts";

export function Insights() {
  useMeta({ title: "Guides and market news", description: "What to check before you buy, how owners get more from a property, and what prices do in Erode, Perundurai and around.", path: "/insights" });
  const [f, set] = useFilters({ category: "", page: "" });
  const g = usePaged("/public/posts", { category: f.category, page: f.page > 1 ? f.page : "", limit: 12 });
  return (
    <div className="container-x py-10 sm:py-14">
      <Heading title="Guides and market news" sub="What to check before you buy, how owners get more from a property, and what prices do around here." className="!mb-6" />
      <Chips value={f.category} onChange={(category) => set({ category })} items={[["", "All"], ...POST_KINDS.filter((k) => k.value !== "project_update").map((k) => [k.value, k.label])]} testid="post-cat" className="!mb-8" />
      {g.error && !g.data ? <ErrorBox error={g.error} onRetry={g.reload} /> : !g.data ? <Waiting /> : g.rows.length ? <><div className={`grid gap-x-8 gap-y-10 md:grid-cols-2 lg:grid-cols-3 ${g.stale ? "opacity-50" : ""}`}>{g.rows.map((p) => <PostCard key={p.slug} p={p} />)}</div><Pager list={{ ...g, setPage: (page) => set({ page }) }} /></>
        : <p className="text-[15px] text-slate-600">Nothing here yet. {f.category && <button type="button" className="underline" onClick={() => set({ category: "" })}>See all guides</button>}</p>}
    </div>
  );
}

function Post({ p, related }) {
  useMeta({ title: p.seo_title || p.title, description: p.seo_description || p.excerpt, image: p.cover_image && photo(p.cover_image, 960), path: `/insights/${p.slug}`,
    jsonLd: { "@context": "https://schema.org", "@type": "BlogPosting", headline: p.title, description: p.excerpt, datePublished: p.published_at, dateModified: p.updated_at, mainEntityOfPage: `${SITE_URL}/insights/${p.slug}`, keywords: (p.tags || []).join(", "),
      author: p.author_name ? { "@type": "Person", name: p.author_name } : { "@type": "Organization", name: "Sellandiamman Estates" }, publisher: { "@type": "Organization", name: "Sellandiamman Estates", logo: { "@type": "ImageObject", url: `${SITE_URL}/icon-512.png` } } } });
  return (
    <article className="container-x py-8 sm:py-12" data-testid="article-page">
      <Crumbs items={[["Guides", "/insights"], [postKind(p.category), `/insights?category=${p.category}`]]} />
      <header className="max-w-3xl"><h1 className="font-heading text-3xl font-semibold leading-tight sm:text-5xl">{p.title}</h1>{p.excerpt && <p className="mt-4 text-lg leading-relaxed text-slate-600">{p.excerpt}</p>}<p className="mt-4 text-sm text-slate-500">{p.author_name ? `${p.author_name}, ` : ""}{fmtDate(p.published_at)} · {plural(p.reading_minutes, "minute")} to read</p></header>
      {p.cover_image && <img {...photoSet(p.cover_image, "100vw", 1600)} alt="" className="mt-8 aspect-[16/9] w-full object-cover sm:aspect-[21/9]" />}
      <div className="mt-8 grid gap-12 lg:grid-cols-[minmax(0,1fr)_17rem]">
        <div className="min-w-0"><Markdown text={p.body} /><div className="mt-10 border-t border-slate-200 pt-5"><p className="mb-2 text-sm font-medium">Send it to someone</p><Share url={shareUrl("i", p.slug)} text={p.title} social testid="article-share" /></div></div>
        <aside className="space-y-8 lg:sticky lg:top-24 lg:self-start"><div><h2 className="font-heading text-lg font-semibold">A question about this?</h2><p className="mb-4 mt-1 text-[15px] text-slate-600">We are glad to help, also when you do not buy or rent with us.</p><Link to="/contact" className="btn-dark">Ask us</Link></div><div><h2 className="font-heading text-lg font-semibold">Looking for a property?</h2><p className="mb-4 mt-1 text-[15px] text-slate-600">Tell us the area and your budget.</p><Link to="/requirement" className="btn-line">Tell us what you look for</Link></div></aside>
      </div>
      {related.length > 0 && <section className="mt-14 border-t border-slate-200 pt-10"><h2 className="font-heading text-2xl font-semibold">Read next</h2><div className="mt-6 grid gap-8 md:grid-cols-3">{related.map((r) => <PostCard key={r.slug} p={r} />)}</div></section>}
    </article>
  );
}
export function Article() {
  const { slug } = useParams();
  const g = useGet(`/public/posts/${slug}`);
  return <Loaded of={g} missing={{ title: "This article is no longer here", text: "It may have been taken down or moved." }}>{(d) => <Post key={slug} p={d.post} related={d.related} />}</Loaded>;
}
