// What every website page shares: the company's details, saved listings, where a visitor came from, and search links.
import { createContext, useContext, useSyncExternalStore } from "react";
import { store, visitStore } from "../shared/base";

export const Site = createContext({ content: null, branches: [] });
export const useSite = () => useContext(Site);
/** Sample numbers of the preview are not shown as a phone to call. */
export const real = (phone) => (phone && !phone.includes("00000") ? phone : "");

// ---------- Saved listings (on this device only) ----------
const KEY = "se_shortlist";
const MOST = 12;
let saved = store.get(KEY, []);
const ears = new Set();
const keep = (next) => { saved = next; store.set(KEY, saved); ears.forEach((f) => f()); };
export const savedList = {
  toggle: (id) => keep(saved.includes(id) ? saved.filter((x) => x !== id) : [...saved, id].slice(-MOST)),
  drop: (ids) => keep(saved.filter((x) => !ids.includes(x))),
  clear: () => keep([]),
};
export const useSaved = () => useSyncExternalStore((f) => { ears.add(f); return () => ears.delete(f); }, () => saved, () => saved);

// ---------- Advertisements: the campaign of the link a visitor came in with goes along with their enquiry ----------
export function rememberCampaign() {
  const q = new URLSearchParams(window.location.search);
  if (q.get("utm_campaign") || q.get("utm_source")) visitStore.set("se_utm", { utm_source: q.get("utm_source"), utm_campaign: q.get("utm_campaign") });
}
export const campaign = () => visitStore.get("se_utm", {});

// ---------- Searching ----------
export const HOMES = "residential,apartment,villa";
export const LAND = "land,agricultural";
export const OFFICES = "commercial,shop,office";
export const WORKS = "industrial,warehouse,factory_shed";
export const TYPES = [[HOMES, "Homes"], [LAND, "Plots and land"], [OFFICES, "Shops and offices"], [WORKS, "Factories and godowns"]].map(([value, label]) => ({ value, label }));
export const WAYS = [["sale", "Buy"], ["rent,lease", "Rent or lease"], ["short_stay", "Stay by the night"]].map(([value, label]) => ({ value, label }));
export const searchUrl = (q) => { const s = new URLSearchParams(Object.entries(q).filter(([, v]) => v)).toString(); return `/properties${s ? `?${s}` : ""}`; };
export const MENU = [["Buy", { transaction: "sale" }], ["Rent", { transaction: "rent,lease" }], ["Commercial", { category: `${OFFICES},${WORKS}` }], ["Short stays", { transaction: "short_stay" }]].map(([text, q]) => ({ text, to: searchUrl(q), q }));
export const BUDGETS = {
  sale: [[25e5, "₹25 lakh"], [50e5, "₹50 lakh"], [75e5, "₹75 lakh"], [1e7, "₹1 crore"], [2e7, "₹2 crore"], [5e7, "₹5 crore"]],
  "rent,lease": [[10000, "₹10,000"], [15000, "₹15,000"], [25000, "₹25,000"], [50000, "₹50,000"], [1e5, "₹1 lakh"], [3e5, "₹3 lakh"]],
  short_stay: [[1500, "₹1,500"], [2500, "₹2,500"], [4000, "₹4,000"], [7000, "₹7,000"]],
};
