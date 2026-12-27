// Pieces several website pages use: page headings, branch cards, questions, and the four states of a page.
import { Link } from "react-router-dom";
import { ChevronDown, MapPin, MessageCircle, Phone } from "lucide-react";
import { mapsUrl, placeUrl, telLink, waLink } from "../shared/links";
import { useMeta } from "../shared/meta";
import { ErrorBox, Waiting } from "../shared/view";
import { real, useSite } from "./site";

export const Crumbs = ({ items }) => (
  <nav className="mb-3 flex flex-wrap items-center gap-x-1.5 text-[13px] text-slate-500" aria-label="Breadcrumb">
    {items.map(([text, to], i) => <span key={text} className="flex items-center gap-1.5">{i > 0 && <span aria-hidden="true">/</span>}{to ? <Link to={to} className="hover:text-slate-900 hover:underline">{text}</Link> : <span>{text}</span>}</span>)}
  </nav>
);
export function Heading({ title, sub, children, className = "" }) {
  return <header className={`mb-8 max-w-3xl sm:mb-10 ${className}`}><h1 className="font-heading text-3xl font-semibold leading-tight text-slate-900 sm:text-4xl" data-testid="site-title">{title}</h1>{sub && <p className="mt-4 text-base leading-relaxed text-slate-600">{sub}</p>}{children}</header>;
}
export const Empty = ({ children, to = "/requirement", button = "Tell us what you look for", testid = "site-empty" }) => (
  <div className="border border-dashed border-slate-300 px-5 py-12 text-center" data-testid={testid}><p className="mx-auto max-w-md text-[15px] text-slate-600">{children}</p><Link to={to} className="btn-dark mt-5">{button}</Link></div>
);

export function NotFound({ title = "This page does not exist", text = "The link may be old or mistyped." }) {
  useMeta({ title, noindex: true });
  return (
    <div className="container-x py-20 sm:py-28" data-testid="not-found"><h1 className="font-heading text-3xl font-semibold">{title}</h1><p className="mt-3 text-slate-600">{text}</p>
      <div className="mt-7 flex flex-wrap gap-2"><Link to="/properties" className="btn-dark">See all properties</Link><Link to="/requirement" className="btn-line">Tell us what you look for</Link></div></div>
  );
}
/** A page made of one loaded thing. */
export function Loaded({ of: g, missing, children }) {
  if (g.data !== undefined) return children(g.data);
  if (g.error?.status === 404) return <NotFound {...missing} />;
  return g.error ? <div className="container-x py-20"><ErrorBox error={g.error} onRetry={g.reload} /></div> : <div className="container-x py-20"><Waiting /></div>;
}

export function Questions({ items }) {
  return (
    <div className="divide-y divide-slate-200 border-y border-slate-200">
      {items.map((x, i) => <details key={x.q} className="group" data-testid={`faq-item-${i}`}><summary className="flex cursor-pointer list-none items-start justify-between gap-4 py-4 font-medium text-slate-900 [&::-webkit-details-marker]:hidden">{x.q}<ChevronDown size={18} className="mt-0.5 shrink-0 text-slate-400 transition-transform group-open:rotate-180" /></summary><p className="whitespace-pre-line pb-5 text-[15px] leading-relaxed text-slate-600">{x.a}</p></details>)}
    </div>
  );
}

export function BranchCards({ branches, className = "sm:grid-cols-2 lg:grid-cols-3" }) {
  const site = useSite();
  if (!branches.length) return null;
  return (
    <div className={`grid gap-4 ${className}`} data-testid="branch-cards">
      {branches.map((b) => {
        const phone = real(b.phone) || real(site.phone);
        const wa = waLink(real(b.whatsapp) || real(site.whatsapp), `Hello Sellandiamman Estates ${b.name}, I have a question.`);
        return (
          <div key={b.id} className="flex flex-col border border-slate-200 bg-white p-5" data-testid={`branch-${b.id}`}>
            <h3 className="font-heading text-lg font-semibold">{b.name}</h3>{b.is_head_office && <p className="text-xs text-slate-500">Head office</p>}
            {b.address && <p className="mt-2 text-sm text-slate-600">{b.address}</p>}
            <p className="mb-4 mt-1 text-sm text-slate-500">{b.office_hours || site.office_hours}</p>
            <div className="mt-auto flex flex-wrap gap-2">
              {phone && <a href={telLink(phone)} className="btn-line btn-sm"><Phone size={14} />Call</a>}
              {wa && <a href={wa} target="_blank" rel="noopener noreferrer" className="btn-line btn-sm"><MessageCircle size={14} />WhatsApp</a>}
              <a href={b.gbp_url || mapsUrl(b.lat, b.lng, `Sellandiamman Estates ${b.city}`)} target="_blank" rel="noopener noreferrer" className="btn-line btn-sm"><MapPin size={14} />Directions</a>
              <Link to={placeUrl(b.city)} className="btn-line btn-sm">Listings</Link>
            </div>
          </div>
        );
      })}
    </div>
  );
}
