// Searching the listings: the filters live in the address, so a search can be sent to someone and the back button works.
import { useState } from "react";
import { Link } from "react-router-dom";
import { LayoutGrid, Map as MapIcon, SlidersHorizontal, X } from "lucide-react";
import { CATEGORIES, inrShort, label, num, plural } from "../shared/format";
import { placeUrl } from "../shared/links";
import { useFilters, useGet, usePaged, useShared } from "../shared/load";
import { useMeta } from "../shared/meta";
import { Chips, ErrorBox, Pager, Pick, SearchBox, Waiting } from "../shared/view";
import { Dialog } from "../shared/ui/dialog";
import { Cards, PropertyCard } from "./Card";
import { Box, Opt } from "./Enquiry";
import ListingMap from "./ListingMap";
import { Empty } from "./parts";
import { BUDGETS, TYPES, useSite, WAYS } from "./site";

const BLANK = { transaction: "", category: "", city: "", locality: "", pincode: "", min_price: "", max_price: "", bedrooms: "", bathrooms: "", min_area: "", max_area: "", furnishing: "", feature: "", q: "", sort: "latest" };
const FEATURES = ["Car parking", "Power backup", "Lift", "Gated community", "Borewell", "3-phase power", "Container access", "DTCP approved", "Wi-Fi"];
const SORT = [["latest", "Newest first"], ["price_asc", "Lowest price first"], ["price_desc", "Highest price first"], ["area_desc", "Largest first"]].map(([value, text]) => ({ value, label: text }));
const HEAD = { sale: "for sale", rent: "for rent", lease: "for lease", "rent,lease": "for rent and lease", short_stay: "for short stays" };
const typeName = (v) => TYPES.find((t) => t.value === v)?.label || (v === [TYPES[2].value, TYPES[3].value].join(",") ? "Business space" : CATEGORIES[v]);
const money = (v) => inrShort(v).replace(" L", " lakh").replace(" Cr", " crore");
const SAID = { q: (v) => `“${v}”`, category: typeName, city: (v) => v, locality: (v) => v, pincode: (v) => `PIN ${v}`, min_price: (v) => `From ${money(v)}`, max_price: (v) => `Up to ${money(v)}`, bedrooms: (v) => `${v}+ bedrooms`, bathrooms: (v) => `${v}+ baths`,
  min_area: (v) => `From ${num(v)} sq.ft`, max_area: (v) => `Up to ${num(v)} sq.ft`, furnishing: label, feature: (v) => v };

/** The less common filters, in a window; nothing changes until they are used. */
function More({ f, set, towns, onClose }) {
  const [v, setV] = useState(f);
  const town = towns.find((t) => t.name === v.city);
  const sel = (k, name, list, any = "Any") => <Box label={name}>{(id) => <select id={id} className="inp" value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value, ...(k === "city" ? { locality: "" } : {}) })} data-testid={`filter-${k}`}><option value="">{any}</option><Opt list={list} /></select>}</Box>;
  const inp = (k, name, extra = {}) => <Box label={name}>{(id) => <input id={id} type="number" min="0" inputMode="numeric" className="inp" value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} data-testid={`filter-${k}`} {...extra} />}</Box>;
  const clear = Object.fromEntries(Object.keys(BLANK).filter((k) => !["q", "sort", "transaction"].includes(k)).map((k) => [k, ""]));
  return (
    <form onSubmit={(e) => { e.preventDefault(); set(v); onClose(); }} className="space-y-4" data-testid="catalogue-filters">
      <div className="grid grid-cols-2 gap-x-4 gap-y-3.5">
        <div className="col-span-2 sm:col-span-1">{sel("category", "Kind", TYPES.map((t) => [t.value, t.label]))}</div>
        <div className="col-span-2 sm:col-span-1">{sel("city", "Town", towns.map((t) => t.name), "All towns")}</div>
        {town?.localities.length > 0 && <div className="col-span-2">{sel("locality", "Locality", town.localities.map((l) => [l.name, l.listings ? `${l.name} (${l.listings})` : l.name]), "All of the town")}</div>}
        {inp("min_price", "Price from (₹)")}{inp("max_price", "Price up to (₹)")}
        {sel("bedrooms", "Bedrooms", [1, 2, 3, 4, 5].map((n) => [String(n), `${n} or more`]))}{sel("bathrooms", "Baths", [1, 2, 3, 4].map((n) => [String(n), `${n} or more`]))}
        {inp("min_area", "Size from (sq.ft)")}{inp("max_area", "Size up to (sq.ft)")}
        {sel("furnishing", "Furniture", [["furnished", "Furnished"], ["semi_furnished", "Partly furnished"], ["unfurnished", "Not furnished"]])}{sel("feature", "It must have", FEATURES)}
        {inp("pincode", "PIN code", { type: "text", maxLength: 6, pattern: "\\d{6}", title: "Six digits" })}
      </div>
      <div className="form-end"><button type="button" className="btn-line" onClick={() => { set(clear); onClose(); }} data-testid="filter-reset-btn">Clear all</button><button className="btn-dark" data-testid="apply-filters-btn">Show them</button></div>
    </form>
  );
}

function OnMap({ asked }) {
  const { map_center } = useSite();
  const [on, setOn] = useState(null);
  const g = useGet("/public/properties", { ...asked, limit: 200 });
  if (!g.data) return g.error ? <ErrorBox error={g.error} onRetry={g.reload} /> : <Waiting />;
  const { items, total } = g.data;
  const placed = items.filter((p) => p.public_lat);
  const one = items.find((p) => p.listing_id === on);
  const left = total - placed.length;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
      <div><ListingMap items={items} centre={map_center} chosen={on} onChoose={(p) => setOn(p.listing_id)} className="h-[60vh] min-h-80" /><p className="hint">Places are approximate; we give the exact address when you ask.{left > 0 && ` ${plural(left, "property is", "properties are")} not on the map.`}</p></div>
      <div>{one ? <PropertyCard p={one} /> : <p className="border border-dashed border-slate-300 p-6 text-sm text-slate-600">Tap a price on the map to see the property.</p>}</div>
    </div>
  );
}

export default function Catalogue() {
  const towns = useShared("/public/locations", []);
  const [f, set] = useFilters({ ...BLANK, page: "", view: "" });
  const [more, setMore] = useState(false);
  const asked = Object.fromEntries(Object.keys(BLANK).map((k) => [k, f[k]]));
  const map = f.view === "map";
  const list = usePaged("/public/properties", { ...asked, page: f.page || 1, limit: 12 }, { skip: map });
  const what = typeName(f.category) || "Properties";
  const title = `${what}${f.transaction ? ` ${HEAD[f.transaction] || ""}` : ""}${f.city ? ` in ${f.locality ? `${f.locality}, ` : ""}${f.city}` : ""}`;
  const one = ["sale", "rent", "lease", "short_stay"].includes(f.transaction);
  useMeta({ title: f.category || f.transaction || f.city ? title : "Properties for sale, rent and lease", description: `Verified homes, plots, shops, offices, warehouses and factory sheds in ${f.city || towns.map((t) => t.name).join(", ") || "Erode and Perundurai"}.`,
    path: f.city && !one ? placeUrl(f.city) : `/properties${one && !f.city ? `?transaction=${f.transaction}` : ""}` });
  const used = Object.keys(SAID).filter((k) => f[k]);
  const hidden = used.filter((k) => !["q", "category", "city", "max_price"].includes(k)).length;
  const budget = BUDGETS[f.transaction] || BUDGETS[{ rent: "rent,lease", lease: "rent,lease" }[f.transaction]] || BUDGETS.sale;
  const odd = f.max_price && !budget.some(([v]) => String(v) === f.max_price);
  const views = [["", LayoutGrid, "Pictures"], ["map", MapIcon, "Map"]];
  return (
    <div className="container-x py-8 sm:py-10">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1"><h1 className="font-heading text-2xl font-semibold leading-tight sm:text-4xl" data-testid="site-title">{title}</h1>
        {f.city && <Link to={placeUrl(f.city, f.locality)} className="tap text-sm text-slate-600 underline" data-testid="place-guide-link">About {f.locality || f.city}</Link>}</div>
      <div className="mt-5"><Chips value={f.transaction} onChange={(v) => set({ transaction: v, min_price: "", max_price: "" })} items={[["", "Everything"], ...WAYS.map((w) => [w.value, w.label])]} testid="filter-transaction" /></div>
      <div className="flex flex-wrap gap-2">
        <SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Place or listing number" className="min-w-0 flex-1 basis-36 sm:max-w-72" testid="filter-q" />
        <Pick value={f.category} onChange={(category) => set({ category })} all="Any kind" options={[...TYPES, ...(f.category && !TYPES.some((t) => t.value === f.category) ? [{ value: f.category, label: typeName(f.category) || "Chosen kinds" }] : [])]} className="hidden sm:block" name="Kind of property" />
        <Pick value={f.city} onChange={(city) => set({ city, locality: "" })} all="All towns" options={towns.map((t) => ({ value: t.name, label: t.listings ? `${t.name} (${t.listings})` : t.name }))} className="hidden sm:block" name="Town" />
        <Pick value={f.max_price} onChange={(max_price) => set({ max_price })} all="Any price" options={[...budget.map(([value, t]) => ({ value: String(value), label: `Up to ${t}` })), ...(odd ? [{ value: f.max_price, label: SAID.max_price(f.max_price) }] : [])]} className="hidden sm:block" name="Highest price" />
        <button type="button" className={`btn-line ${used.length ? "max-sm:!border-slate-900" : ""}`} onClick={() => setMore(true)} data-testid="open-filters-btn"><SlidersHorizontal size={16} /><span className="sm:hidden">Filters{used.length ? ` (${used.length})` : ""}</span><span className="hidden sm:inline">More{hidden ? ` (${hidden})` : ""}</span></button>
      </div>
      {used.length > 0 && <div className="mt-3 flex flex-wrap items-center gap-1.5" data-testid="active-filters">{used.map((k) => <button key={k} type="button" className="chip" onClick={() => set({ [k]: "", ...(k === "city" ? { locality: "" } : {}) })} aria-label={`Remove ${SAID[k](f[k])}`}>{SAID[k](f[k])}<X size={13} /></button>)}<button type="button" className="tap px-1.5 text-[13px] text-slate-600 underline" onClick={() => set(Object.fromEntries(used.map((k) => [k, ""])))}>Clear all</button></div>}
      <div className="mb-5 mt-5 flex items-center justify-between gap-2 border-t border-slate-200 pt-4">
        <p className="shrink-0 text-sm text-slate-600" aria-live="polite" data-testid="catalogue-count">{map ? "On the map" : list.extra.total === undefined || list.stale ? "Looking…" : list.total ? plural(list.total, "property", "properties") : "Nothing found"}</p>
        <div className="flex min-w-0 items-center gap-2">{!map && <Pick value={f.sort} onChange={(sort) => set({ sort })} options={SORT} name="Order" testid="sort-select" className="min-w-0" />}
          <div className="flex shrink-0">{views.map(([v, Icon, text]) => <button key={v} type="button" className={`btn-line !px-3 first:rounded-r-none last:-ml-px last:rounded-l-none ${f.view === v ? "!border-slate-900 !bg-slate-900 !text-white" : ""}`} onClick={() => set({ view: v })} aria-pressed={f.view === v} aria-label={text} data-testid={`view-${v || "grid"}-btn`}><Icon size={16} /></button>)}</div></div>
      </div>
      {map ? <OnMap asked={asked} /> : list.error && !list.data ? <ErrorBox error={list.error} onRetry={list.reload} /> : !list.data ? <Waiting />
        : list.rows.length ? <div className={list.stale ? "opacity-50 transition-opacity" : ""}><Cards items={list.rows} /><Pager list={{ ...list, setPage: (page) => set({ page }) }} /></div>
          : <Empty testid="catalogue-empty">Nothing fits this search right now. Try fewer filters, or tell us what you look for and we will call you when it comes up.</Empty>}
      <Dialog open={more} onClose={() => setMore(false)} title="Filters">{more && <More f={asked} set={set} towns={towns} onClose={() => setMore(false)} />}</Dialog>
    </div>
  );
}
