// The listings a visitor saved, side by side.
import { Link } from "react-router-dom";
import { MessageCircle, X } from "lucide-react";
import { SITE_URL } from "../shared/base";
import { areaLabel, CATEGORIES, FOR, inr, label, placeOf, plural, priceLabel } from "../shared/format";
import { photoSet, waShare } from "../shared/links";
import { useGet } from "../shared/load";
import { useMeta } from "../shared/meta";
import { ErrorBox, Waiting } from "../shared/view";
import { Empty, Heading } from "./parts";
import { savedList, useSaved } from "./site";

const ROWS = [["Price", priceLabel], ["", (p) => FOR[p.transaction]], ["Kind", (p) => CATEGORIES[p.category]], ["Where", placeOf], ["Building", (p) => areaLabel(p.built_area, p.area_unit)], ["Land", (p) => areaLabel(p.plot_area, p.area_unit)],
  ["Per sq.ft", (p) => (p.transaction === "sale" && p.price && (p.price_unit || "total") === "total" && p.area_unit === "sq.ft" && (p.built_area || p.plot_area) ? inr(Math.round(p.price / (p.built_area || p.plot_area))) : null)],
  ["Bedrooms", (p) => p.bedrooms], ["Baths", (p) => p.bathrooms], ["Furniture", (p) => p.furnishing && label(p.furnishing)], ["Ready", (p) => p.availability], ["It has", (p) => (p.amenities || []).join(", ")]];

export default function Saved() {
  useMeta({ title: "Saved properties", noindex: true, path: "/shortlist" });
  const ids = useSaved();
  const g = useGet(ids.length ? "/public/properties" : null, { ids: ids.join(","), limit: 50 });
  const items = (g.data?.items || []).filter((p) => ids.includes(p.listing_id)).sort((a, b) => ids.indexOf(a.listing_id) - ids.indexOf(b.listing_id));
  const gone = g.data && !g.stale ? ids.filter((id) => !g.data.items.some((p) => p.listing_id === id)) : [];
  const rows = ROWS.filter(([, f]) => items.some((p) => f(p)));
  const text = `Properties I like:\n${items.map((p) => `${p.title}, ${priceLabel(p)}\n${SITE_URL}/properties/${p.listing_id}`).join("\n")}`;
  return (
    <div className="container-x py-10 sm:py-14" data-testid="shortlist-page">
      <Heading title="Saved properties" sub="Kept on this phone or computer only. Tap the heart of a listing to add it, up to 12." className="!mb-6" />
      {!ids.length ? <Empty to="/properties" button="See all properties" testid="shortlist-empty">You have not saved anything yet.</Empty> : g.error && !g.data ? <ErrorBox error={g.error} onRetry={g.reload} /> : !g.data ? <Waiting /> : <>
        {items.length > 0 && <div className="mb-5 flex flex-wrap gap-2"><a className="btn-line btn-sm" href={waShare(text)} target="_blank" rel="noopener noreferrer" data-testid="shortlist-share"><MessageCircle size={14} />Send on WhatsApp</a><button type="button" className="btn-line btn-sm" onClick={savedList.clear} data-testid="shortlist-clear">Remove all</button></div>}
        {gone.length > 0 && <p className="mb-5 border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">{plural(gone.length, "saved property is", "saved properties are")} no longer listed. <button type="button" className="font-semibold underline" onClick={() => savedList.drop(gone)}>Take {gone.length === 1 ? "it" : "them"} off</button></p>}
        {items.length > 0 && <div className="-mx-4 overflow-x-auto px-4 sm:mx-0 sm:px-0" data-testid="compare-table">
          <table className="border-collapse text-left text-sm">
            <thead><tr><th className="sticky left-0 z-[1] w-24 min-w-24 bg-white sm:w-36"><span className="sr-only">Compare</span></th>{items.map((p) => (
              <th key={p.listing_id} className="relative w-56 min-w-44 pb-3 pr-4 align-top font-normal sm:min-w-56"><Link to={`/properties/${p.listing_id}`} className="group block"><img {...photoSet(p.images?.[0], "240px", 480)} alt="" loading="lazy" className="aspect-[4/3] w-full object-cover" /><span className="mt-2 block font-heading text-[15px] font-semibold leading-snug group-hover:underline">{p.title}</span></Link>
                <button type="button" onClick={() => savedList.drop([p.listing_id])} className="absolute right-6 top-2 rounded-full bg-white p-2 text-slate-700 shadow-sm" aria-label={`Remove ${p.title}`}><X size={16} /></button></th>))}</tr></thead>
            <tbody>{rows.map(([name, f]) => <tr key={name || "for"} className="border-t border-slate-200"><th className="sticky left-0 z-[1] bg-white py-2.5 pr-3 align-top text-[13px] font-normal text-slate-500">{name || "Offered"}</th>{items.map((p) => <td key={p.listing_id} className={`py-2.5 pr-4 align-top ${name === "Price" ? "font-semibold text-slate-900" : "text-slate-700"}`}>{f(p) || "-"}</td>)}</tr>)}</tbody>
          </table>
        </div>}
      </>}
    </div>
  );
}
