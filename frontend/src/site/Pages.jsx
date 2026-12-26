// Services, about us, contact, questions, legal pages and "tell us what you look for".
import { useMemo } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowRight, Check, Mail, MapPin, Phone } from "lucide-react";
import { SITE_URL } from "../shared/base";
import { phoneText } from "../shared/format";
import { photoSet, telLink } from "../shared/links";
import { useGet } from "../shared/load";
import { Markdown, plainText } from "../shared/markdown";
import { useMeta } from "../shared/meta";
import Enquiry from "./Enquiry";
import ListingMap from "./ListingMap";
import { BranchCards, Crumbs, Heading, Loaded, NotFound, Questions } from "./parts";
import { real, useSite } from "./site";

const Ticks = ({ items }) => <ul className="mt-7 space-y-3">{items.map((t) => <li key={t} className="flex gap-3 text-[15px] leading-relaxed text-slate-700"><Check size={18} className="mt-0.5 shrink-0 text-slate-400" />{t}</li>)}</ul>;
const Side = ({ children }) => <aside className="border border-slate-200 p-4 sm:p-6 lg:sticky lg:top-24 lg:self-start">{children}</aside>;

export function Services() {
  const { services } = useSite().content;
  useMeta({ title: "Services", description: "Buying, selling, renting and leasing, property management, help for owners abroad, short stays, commercial leasing and co-investment.", path: "/services" });
  return (
    <div className="container-x py-10 sm:py-14"><Heading title="What we do" sub="One team for owners, buyers and tenants, from the first visit to the monthly rent." />
      <div className="grid gap-x-10 border-b border-slate-200 sm:grid-cols-2 lg:grid-cols-3">{services.map((s) => <Link key={s.slug} to={`/services/${s.slug}`} className="group border-t border-slate-200 py-6" data-testid={`services-card-${s.slug}`}><h2 className="flex items-center justify-between gap-3 font-heading text-xl font-semibold group-hover:underline">{s.title}<ArrowRight size={18} className="shrink-0 text-slate-400" /></h2><p className="mt-2 text-[15px] leading-relaxed text-slate-600">{s.summary}</p></Link>)}</div></div>
  );
}

// what the form asks for on each service's page
const WANTS = { "buy-sell": "buy", "rental-brokerage": "rent", "commercial-industrial": "lease", "short-stay": "management", "property-management": "management", "nri-services": "management" };
export function Service() {
  const { slug } = useParams();
  const s = useSite().content.services.find((x) => x.slug === slug);
  useMeta({ title: s?.title || "Service", description: s?.summary, path: `/services/${slug}`, noindex: !s, jsonLd: s && { "@context": "https://schema.org", "@type": "Service", name: s.title, description: s.summary, provider: { "@id": `${SITE_URL}/#org` } } });
  if (!s) return <NotFound title="We no longer offer this" text="See what else we do, or ask us." />;
  const wants = WANTS[slug] || "other";
  return (
    <div className="container-x grid gap-x-14 gap-y-10 py-8 sm:py-12 lg:grid-cols-[1.4fr_1fr]" data-testid={`service-page-${slug}`}>
      <div><Crumbs items={[["Services", "/services"], [s.title]]} /><Heading title={s.title} sub={s.summary} className="!mb-0" />{s.points.length > 0 && <Ticks items={s.points} />}<p className="mt-8 text-[15px] text-slate-600">We agree fees and terms with you in writing before we start.</p></div>
      <Side><Enquiry key={slug} kind={wants === "management" ? "management" : "enquiry"} wants={wants} title="Talk to us" testid="service-enquiry" /></Side>
    </div>
  );
}

export function About() {
  const site = useSite();
  const a = site.content.about;
  useMeta({ title: "About us", description: plainText(a.body).slice(0, 160), path: "/about" });
  return (
    <div className="container-x py-10 sm:py-14">
      <div className="grid gap-10 lg:grid-cols-[1.2fr_1fr]"><div><h1 className="font-heading text-3xl font-semibold leading-tight sm:text-4xl" data-testid="site-title">{a.title}</h1><div className="mt-5"><Markdown text={a.body} className="prose-article !text-base" /></div></div><img {...photoSet(a.image, "(min-width: 1024px) 45vw, 100vw")} alt="" className="aspect-[4/3] w-full object-cover" /></div>
      {site.branches.length > 0 && <section className="mt-14"><h2 className="mb-5 font-heading text-2xl font-semibold">Where we are</h2><BranchCards branches={site.branches} /></section>}
    </div>
  );
}

export function Contact() {
  const site = useSite();
  const phone = real(site.phone);
  useMeta({ title: "Contact us", description: `Branches in ${site.branches.map((b) => b.name).join(", ") || "Perundurai and Erode"}. ${site.content.contact_intro || ""}`, path: "/contact" });
  const pins = useMemo(() => site.branches.filter((b) => b.lat).map((b) => ({ listing_id: b.id, title: b.name, public_lat: b.lat, public_lng: b.lng, pin: b.name })), [site.branches]);
  const row = "flex gap-3 text-[15px]";
  return (
    <div className="container-x py-10 sm:py-14">
      <div className="grid gap-x-14 gap-y-10 lg:grid-cols-[1.2fr_1fr]">
        <div><Heading title="Talk to us" sub={site.content.contact_intro} className="!mb-7" />
          <div className="space-y-3" data-testid="contact-details">{phone && <a href={telLink(phone)} className={`${row} hover:underline`}><Phone size={18} className="mt-0.5 shrink-0 text-slate-400" />{phoneText(phone)}</a>}{site.email && <a href={`mailto:${site.email}`} className={`${row} break-all hover:underline`}><Mail size={18} className="mt-0.5 shrink-0 text-slate-400" />{site.email}</a>}{site.address && <p className={row}><MapPin size={18} className="mt-0.5 shrink-0 text-slate-400" />{site.address}</p>}{site.office_hours && <p className="pl-[1.875rem] text-[15px] text-slate-600">{site.office_hours}</p>}</div>
          {pins.length > 0 && <div className="mt-8"><ListingMap items={pins} className="h-72" testid="branch-map" /></div>}
        </div>
        <Side><Enquiry kind="callback" title="Shall we call you?" about="Leave your number and we call at the time you choose." testid="callback" /></Side>
      </div>
      {site.branches.length > 0 && <section className="mt-14" data-testid="contact-branches"><h2 className="mb-5 font-heading text-2xl font-semibold">Our branches</h2><BranchCards branches={site.branches} /></section>}
    </div>
  );
}

export function Faq() {
  const { faq } = useSite().content;
  useMeta({ title: "Questions and answers", description: "About listings, fees, checking papers, owners abroad, short stays and investing.", path: "/faq", jsonLd: faq.length ? { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: faq.map((x) => ({ "@type": "Question", name: x.q, acceptedAnswer: { "@type": "Answer", text: x.a } })) } : undefined });
  return <div className="container-x max-w-3xl py-10 sm:py-14"><Heading title="Questions and answers" /><Questions items={faq} /><p className="mt-8 text-[15px] text-slate-600">Something else? <Link to="/contact" className="font-medium text-slate-900 underline">Ask us</Link>.</p></div>;
}

function LegalText({ d }) {
  useMeta({ title: d.title, path: `/legal/${d.page}` });
  return <div className="container-x max-w-3xl py-10 sm:py-14" data-testid={`legal-${d.page}`}><h1 className="font-heading text-3xl font-semibold sm:text-4xl">{d.title}</h1><div className="mt-6"><Markdown text={d.body} /></div></div>;
}
export function Legal() {
  const { slug } = useParams();
  const g = useGet(`/public/legal/${slug}`);
  return <Loaded of={g}>{(d) => <LegalText d={d} />}</Loaded>;
}

export function Requirement() {
  useMeta({ title: "Tell us what you look for", description: "The home, plot, shop, office or factory shed you need in Perundurai, Erode, Kadambur, Sathyamangalam or Namakkal: tell us, and we call you when something fits.", path: "/requirement" });
  return (
    <div className="container-x grid gap-x-14 gap-y-8 py-10 sm:py-14 lg:grid-cols-[1fr_1.3fr]" data-testid="requirement-page">
      <div><Heading title="Tell us what you look for" sub="Many properties are gone before they are advertised. Tell us the area, your budget and what matters to you, and we call you when something fits." className="!mb-0" /><Ticks items={["Homes and plots to buy", "Homes for families and people who work here", "Shops, offices and showrooms", "Factory sheds and warehouses near SIPCOT and Chithode"]} /></div>
      <Side><Enquiry kind="requirement" testid="requirement" /></Side>
    </div>
  );
}
