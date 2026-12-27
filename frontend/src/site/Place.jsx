// A page for every town and locality: what is listed there, what it costs, and who looks after it.
import { useMemo } from "react";
import { Link, useParams } from "react-router-dom";
import { SITE_URL } from "../shared/base";
import { num, plural } from "../shared/format";
import { placeUrl } from "../shared/links";
import { useGet } from "../shared/load";
import { useMeta } from "../shared/meta";
import { Cards } from "./Card";
import ListingMap from "./ListingMap";
import { BranchCards, Crumbs, Empty, Loaded, Questions } from "./parts";
import { searchUrl, useSite } from "./site";

function Town({ d }) {
  const { branches } = useSite();
  const town = d.town.name;
  const loc = d.locality?.name;
  const branch = branches.find((b) => b.id === d.branch_id);
  const centre = useMemo(() => { const at = d.locality?.lat ? d.locality : d.town; return at.lat ? { lat: at.lat, lng: at.lng, zoom: 12 } : undefined; }, [d]);
  const trail = [["Home", "/"], [town, placeUrl(town)], ...(loc ? [[loc, placeUrl(town, loc)]] : [])];
  useMeta({
    title: `Property in ${d.name}: sale, rent and lease`, description: `${d.count} in ${d.name}. ${d.intro}`.slice(0, 300), path: placeUrl(town, loc),
    jsonLd: { "@context": "https://schema.org", "@graph": [{ "@type": "BreadcrumbList", itemListElement: trail.map(([name, to], i) => ({ "@type": "ListItem", position: i + 1, name, item: `${SITE_URL}${to}` })) }, { "@type": "FAQPage", mainEntity: d.faq.map((x) => ({ "@type": "Question", name: x.q, acceptedAnswer: { "@type": "Answer", text: x.a } })) }] },
  });
  const find = searchUrl({ city: town, locality: loc });
  return (
    <div className="container-x py-8 sm:py-10" data-testid="place-page">
      <Crumbs items={trail.map(([t, to], i) => (i === trail.length - 1 ? [t] : [t, to]))} />
      <div className="grid gap-8 lg:grid-cols-[1.4fr_1fr]">
        <div><h1 className="font-heading text-3xl font-semibold leading-tight sm:text-4xl" data-testid="place-title">Properties in {d.name}</h1><p className="mt-4 max-w-2xl text-base leading-relaxed text-slate-600">{d.intro}</p>
          {d.facts.length > 0 && <ul className="mt-4 space-y-1 text-[15px] text-slate-800" data-testid="place-summary">{d.facts.map((f) => <li key={f}>{f}</li>)}</ul>}
          <div className="mt-6 flex flex-wrap gap-2">{d.total > 0 && <Link to={find} className="btn-dark">Search here</Link>}<Link to="/requirement" className={d.total ? "btn-line" : "btn-dark"}>Tell us what you look for</Link><Link to="/list-property" className="btn-line">List a property here</Link></div></div>
        {d.items.some((p) => p.public_lat) && <ListingMap items={d.items} centre={centre} className="h-64 lg:h-72" />}
      </div>
      {d.localities.length > 0 && <section className="mt-9"><h2 className="font-heading text-lg font-semibold">{loc ? `Also in ${town}` : `Parts of ${town}`}</h2><div className="mt-3 flex flex-wrap gap-2">{d.localities.map((l) => <Link key={l.name} to={placeUrl(town, l.name)} className="chip">{l.name}<span className="text-slate-500">{num(l.listings)}</span></Link>)}</div></section>}
      <section className="mt-9">{d.items.length ? <><Cards items={d.items.slice(0, 12)} />{d.total > 12 && <Link to={find} className="btn-line mt-6">See all {plural(d.total, "property", "properties")}</Link>}</> : <Empty>Nothing is listed in {d.name} right now. Tell us what you look for and we will call you when something comes up.</Empty>}</section>
      <section className="mt-14 max-w-3xl"><h2 className="mb-4 font-heading text-2xl font-semibold">Questions about {d.name}</h2><Questions items={d.faq} /></section>
      {branch && <section className="mt-14"><h2 className="mb-4 font-heading text-2xl font-semibold">Your branch</h2><BranchCards branches={[branch]} /></section>}
    </div>
  );
}

export default function Place() {
  const { city, locality } = useParams();
  const g = useGet(`/public/places/${city}${locality ? `/${locality}` : ""}`);
  return <Loaded of={g} missing={{ title: "We have no page for this place", text: "Try the search, or tell us where you are looking." }}>{(d) => <Town d={d} />}</Loaded>;
}
