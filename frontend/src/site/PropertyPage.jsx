// One listing: photos, price, facts, the approximate place, and the way to ask, visit or book.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Check, MapPin, MessageCircle, Phone, Play } from "lucide-react";
import { SITE_URL } from "../shared/base";
import { areaLabel, CATEGORIES, FOR, inr, label, phoneText, placeOf, priceLabel } from "../shared/format";
import { photo, placeUrl, shareUrl, telLink, waLink } from "../shared/links";
import { useGet } from "../shared/load";
import { useMeta } from "../shared/meta";
import Share from "../shared/Share";
import { Basics, Cards, Save } from "./Card";
import Enquiry from "./Enquiry";
import Gallery from "./Gallery";
import ListingMap from "./ListingMap";
import { Crumbs, Loaded } from "./parts";
import StayBox from "./StayBox";
import { real, useSite } from "./site";

const FURNITURE = { furnished: "Furnished", semi_furnished: "Partly furnished", unfurnished: "Not furnished" };

function Ask({ p, open, tab, setTab }) {
  const site = useSite();
  const stay = p.transaction === "short_stay";
  const wa = waLink(real(site.whatsapp), `Hello, I am interested in ${p.listing_id}: ${p.title}`);
  const phone = real(site.phone);
  const tabs = !open ? [["ask", "Ask about it"]] : stay ? [["stay", "Choose dates"], ["ask", "Ask a question"]] : [["ask", "Ask about it"], ["visit", "Come and see it"]];
  const now = tabs.some(([k]) => k === tab) ? tab : tabs[0][0];
  return (
    <div className="border border-slate-200 bg-white">
      {tabs.length > 1 && <div className="grid grid-cols-2 border-b border-slate-200" role="tablist">{tabs.map(([k, text]) => <button type="button" key={k} role="tab" aria-selected={now === k} onClick={() => setTab(k)} className={`min-h-12 border-b-2 px-3 text-[15px] font-medium ${now === k ? "border-slate-900 text-slate-900" : "border-transparent text-slate-500 hover:text-slate-900"}`} data-testid={`property-tab-${k}`}>{text}</button>)}</div>}
      <div className="p-4 sm:p-6">
        {!open && <p className="mb-4 text-sm text-slate-600">Someone has made an offer for this one. Leave your number and we will call you if it comes back, or show you something like it.</p>}
        {now === "stay" ? <StayBox p={p} /> : now === "visit" ? <Enquiry key="visit" listing={p.listing_id} kind="visit" testid="property-visit" /> : <Enquiry key="ask" listing={p.listing_id} testid="property-enquiry" />}
        {(wa || phone) && <div className="mt-4 grid gap-2 border-t border-slate-100 pt-4">
          {wa && <a href={wa} target="_blank" rel="noopener noreferrer" className="btn-line" data-testid="property-whatsapp-btn"><MessageCircle size={16} />Ask on WhatsApp</a>}
          {phone && <a href={telLink(phone)} className="btn-line"><Phone size={16} />Call {phoneText(phone)}</a>}
        </div>}
      </div>
    </div>
  );
}

function Listing({ p, similar }) {
  const site = useSite();
  const [tab, setTab] = useState("");
  const form = useRef(null);
  const stay = p.transaction === "short_stay";
  const open = p.status === "Available";
  const area = p.built_area || p.plot_area;
  const each = p.transaction === "sale" && p.price && (p.price_unit || "total") === "total" && area && p.area_unit === "sq.ft" ? inr(Math.round(p.price / area)) : null;
  const wa = waLink(real(site.whatsapp), `Hello, I am interested in ${p.listing_id}: ${p.title}`);
  const here = useMemo(() => [p], [p]);
  useEffect(() => { document.body.dataset.ctabar = "1"; return () => { delete document.body.dataset.ctabar; }; }, []);
  useMeta({
    title: `${p.title}, ${p.locality}`, description: `${priceLabel(p)}. ${FOR[p.transaction]} in ${placeOf(p)}. ${(p.description_public || "").slice(0, 120)}`, image: p.images?.[0] && photo(p.images[0], 960), path: `/properties/${p.listing_id}`,
    jsonLd: { "@context": "https://schema.org", "@type": "RealEstateListing", name: p.title, url: `${SITE_URL}/properties/${p.listing_id}`, description: p.description_public, datePosted: p.published_at, image: (p.images || []).map((u) => (u.startsWith("http") ? u : `${SITE_URL}${u}`)),
      provider: { "@id": `${SITE_URL}/#org` }, address: { "@type": "PostalAddress", addressLocality: p.locality, addressRegion: "Tamil Nadu", postalCode: p.pincode, addressCountry: "IN" },
      offers: p.price ? { "@type": "Offer", price: p.price, priceCurrency: "INR", availability: `https://schema.org/${open ? "InStock" : "LimitedAvailability"}`, businessFunction: `http://purl.org/goodrelations/v1#${p.transaction === "sale" ? "Sell" : "LeaseOut"}` } : undefined },
  });
  const facts = [["Kind", CATEGORIES[p.category]], ["Building", areaLabel(p.built_area, p.area_unit)], ["Land", areaLabel(p.plot_area, p.area_unit)], ["Price per sq.ft", each], ["Bedrooms", p.bedrooms], ["Baths", p.bathrooms], ["Furniture", p.furnishing && (FURNITURE[p.furnishing] || label(p.furnishing))], ["Guests", p.max_guests && `Up to ${p.max_guests}`],
    ["Ready", p.availability], ["Power", p.power_supply], ["Loading and access", p.loading_access], ["Parking", p.parking], ["PIN code", p.pincode], ["Listing number", p.listing_id]].filter(([, v]) => v);
  const ask = () => { setTab(stay && open ? "stay" : "ask"); form.current?.scrollIntoView({ behavior: "smooth", block: "start" }); };
  const head = "font-heading text-xl font-semibold";
  return (
    <div className="container-x py-6 sm:py-10" data-testid="property-detail">
      <Crumbs items={[["Properties", "/properties"], [p.city, placeUrl(p.city)], [p.locality, placeUrl(p.city, p.locality)]].filter(([t], i, all) => all.findIndex((x) => x[0] === t) === i)} />
      <div className="grid gap-x-10 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        <div className="min-w-0">
          <div className="-mx-4 sm:mx-0"><Gallery images={p.images} title={p.title} /></div>
          <div className="mt-5 sm:mt-7">
            <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600">{FOR[p.transaction]}{!open && <span className="rounded-sm bg-slate-900 px-2 py-0.5 text-xs font-semibold text-white" data-testid="under-offer">Under offer</span>}</p>
            <h1 className="mt-1 font-heading text-2xl font-semibold leading-tight sm:text-4xl" data-testid="property-title">{p.title}</h1>
            <p className="mt-2 flex items-center gap-1.5 text-[15px] text-slate-600"><MapPin size={16} className="shrink-0 text-slate-400" />{placeOf(p)}</p>
            <p className="mt-4 font-heading text-2xl font-semibold sm:text-3xl" data-testid="property-price">{priceLabel(p)}{p.transaction === "lease" && p.price_unit === "total" && p.price && <span className="ml-2 font-sans text-sm font-normal text-slate-500">lease amount, once</span>}</p>
            <Basics p={p} className="mt-3 !text-[15px]" />
          </div>
          <div className="mt-5 flex flex-wrap gap-2"><Save id={p.listing_id} title={p.title} text className="btn-line btn-sm" /><Share url={shareUrl("p", p.listing_id)} text={`${p.title}, ${priceLabel(p)} (${placeOf(p)})`} brochure={{ path: `/public/properties/${p.listing_id}/brochure.pdf`, name: `${p.listing_id} brochure` }} testid="property-share" className="!contents" /></div>
          {(p.description_public || p.video_url) && <section className="mt-9"><h2 className={head}>About it</h2>{p.description_public && <p className="mt-3 max-w-[68ch] whitespace-pre-line text-[15px] leading-7 text-slate-700">{p.description_public}</p>}{p.video_url && <a href={p.video_url} target="_blank" rel="noopener noreferrer" className="btn-line mt-4"><Play size={15} />Watch the video</a>}</section>}
          <section className="mt-9"><h2 className={head}>Details</h2><dl className="mt-3 grid border-t border-slate-200 sm:grid-cols-2 sm:gap-x-10">{facts.map(([k, v]) => <div key={k} className="flex justify-between gap-5 border-b border-slate-200 py-2.5 text-[15px]"><dt className="text-slate-500">{k}</dt><dd className="text-right font-medium text-slate-900">{v}</dd></div>)}</dl></section>
          {p.amenities?.length > 0 && <section className="mt-9"><h2 className={head}>What it has</h2><ul className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2.5 sm:grid-cols-3">{p.amenities.map((a) => <li key={a} className="flex items-start gap-2 text-[15px] text-slate-700"><Check size={16} className="mt-1 shrink-0 text-slate-400" />{a}</li>)}</ul></section>}
          {p.public_lat && <section className="mt-9"><h2 className={head}>Where it is</h2><p className="mb-3 mt-1 text-sm text-slate-600">About here. We give you the exact address when you ask.</p><ListingMap items={here} className="h-64 sm:h-80" /></section>}
          <p className="mb-10 mt-8 max-w-[68ch] text-[13px] leading-relaxed text-slate-500">The owner gave us these details. Please check them yourself before you pay or sign. <Link to="/legal/disclaimer" className="underline">More about our listings</Link></p>
        </div>
        <aside ref={form} id="property-form" className="scroll-mt-20 lg:sticky lg:top-24 lg:self-start"><Ask p={p} open={open} tab={tab} setTab={setTab} /></aside>
      </div>
      {similar.length > 0 && <section className="mt-14 border-t border-slate-200 pt-10"><h2 className="font-heading text-2xl font-semibold">More like this</h2><div className="mt-6"><Cards items={similar} /></div></section>}
      {/* phones: the price and the next step stay in reach */}
      <div className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-2 border-t border-slate-200 bg-white px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 lg:hidden" data-testid="property-cta-bar">
        <p className="min-w-0 flex-1 truncate font-heading text-lg font-semibold">{priceLabel(p)}</p>
        {wa && <a href={wa} target="_blank" rel="noopener noreferrer" className="btn-line !px-3" aria-label="Ask on WhatsApp"><MessageCircle size={18} /></a>}
        <button type="button" className="btn-dark" onClick={ask} data-testid="property-cta-enquire">{stay && open ? "Choose dates" : "Ask about it"}</button>
      </div>
    </div>
  );
}

export default function PropertyPage() {
  const { listingId } = useParams();
  const g = useGet(`/public/properties/${listingId}`);
  return <Loaded of={g} missing={{ title: "This property is no longer listed", text: "It may have been sold or let, or the owner took it back." }}>{(d) => <Listing key={listingId} p={d.property} similar={d.similar} />}</Loaded>;
}
