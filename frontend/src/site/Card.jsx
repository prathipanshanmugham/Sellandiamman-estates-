// A listing in a grid, and the heart that saves it.
import { Link } from "react-router-dom";
import { Bath, BedDouble, Heart, MapPin, Maximize } from "lucide-react";
import { areaLabel, CATEGORIES, FOR, placeOf, plural, priceLabel } from "../shared/format";
import { photoSet } from "../shared/links";
import { savedList, useSaved } from "./site";

export function Save({ id, title, text, className = "" }) {
  const on = useSaved().includes(id);
  return (
    <button type="button" onClick={() => savedList.toggle(id)} aria-pressed={on} aria-label={text ? undefined : `${on ? "Remove from" : "Add to"} saved: ${title}`} className={className} data-testid={`save-btn-${id}`}>
      <Heart size={text ? 15 : 18} className={on ? "fill-red-700 text-red-700" : ""} />{text && (on ? "Saved" : "Save")}
    </button>
  );
}

const bit = (Icon, text) => text && <span className="flex items-center gap-1.5"><Icon size={14} className="text-slate-400" />{text}</span>;
export const Basics = ({ p, className = "" }) => (
  <p className={`flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-slate-600 ${className}`}>
    {bit(BedDouble, p.bedrooms && plural(p.bedrooms, "bedroom"))}{bit(Bath, p.bathrooms && plural(p.bathrooms, "bath"))}{bit(Maximize, areaLabel(p.built_area || p.plot_area, p.area_unit))}
    {!p.bedrooms && !p.built_area && !p.plot_area && <span>{CATEGORIES[p.category] || "Property"}</span>}
  </p>
);

export function PropertyCard({ p }) {
  return (
    <article className="group relative flex flex-col border border-slate-200 bg-white transition-colors focus-within:border-slate-500 hover:border-slate-400" data-testid={`property-card-${p.listing_id}`}>
      <div className="relative aspect-[4/3] overflow-hidden bg-slate-100">
        <img {...photoSet(p.images?.[0], "(min-width: 1280px) 400px, (min-width: 640px) 50vw, 100vw")} alt="" loading="lazy" className="h-full w-full object-cover" />
        <span className="absolute left-3 top-3 rounded-sm bg-white px-2 py-1 text-xs font-semibold text-slate-800">{FOR[p.transaction]}</span>
        {p.status === "Under offer" && <span className="absolute bottom-3 left-3 rounded-sm bg-slate-900 px-2 py-1 text-xs font-semibold text-white">Under offer</span>}
      </div>
      <div className="flex flex-1 flex-col p-4 sm:p-5">
        <p className="font-heading text-xl font-semibold text-slate-900" data-testid="property-card-price">{priceLabel(p)}</p>
        <h3 className="mt-1 line-clamp-2 text-[15px] font-medium leading-snug text-slate-800"><Link to={`/properties/${p.listing_id}`} className="after:absolute after:inset-0">{p.title}</Link></h3>
        <p className="mb-3 mt-1 flex items-center gap-1.5 text-[13px] text-slate-500"><MapPin size={14} className="shrink-0" />{placeOf(p)}</p>
        <Basics p={p} className="mt-auto border-t border-slate-100 pt-3" />
      </div>
      <Save id={p.listing_id} title={p.title} className="absolute right-2 top-2 rounded-full bg-white p-2.5 text-slate-700 shadow-sm hover:text-slate-900" />
    </article>
  );
}
/** In rows; `swipe` puts them side by side on a phone, to be moved with a finger, so a page of several lists stays short. */
export const Cards = ({ items, swipe = false }) => (
  <div className={`${swipe ? "swipe" : "grid gap-5 sm:grid-cols-2"} sm:gap-6 lg:grid-cols-3`}>{items.map((p) => <PropertyCard key={p.listing_id} p={p} />)}</div>
);
