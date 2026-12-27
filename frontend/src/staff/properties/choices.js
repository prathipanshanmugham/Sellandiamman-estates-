import { CATEGORIES, FOR, options } from "../../shared/format";

export const CATEGORY = options(Object.entries(CATEGORIES));
export const KIND = options(Object.entries(FOR));
export const SERVICE = options([["brokerage", "Find a buyer or tenant"], ["management", "Look after it: rent, tenant, repairs"], ["short_stay", "Run it as a short stay"]]);
export const PRICE_UNIT = options([["total", "in total"], ["per_month", "a month"], ["per_night", "a night"], ["per_sqft", "per sq.ft"], ["per_cent", "per cent"], ["per_acre", "per acre"]]);
export const AREA_UNIT = options([["sq.ft", "sq.ft"], ["cents", "cents"], ["acres", "acres"], ["grounds", "grounds"], ["sq.m", "sq.m"]]);
export const USUAL_UNIT = { sale: "total", rent: "per_month", lease: "per_month", short_stay: "per_night" };
export const isLand = (v) => ["land", "agricultural"].includes(v.category);
export const isHome = (v) => ["residential", "apartment", "villa"].includes(v.category) || v.transaction === "short_stay";
export const isWork = (v) => ["commercial", "shop", "office", "industrial", "warehouse", "factory_shed"].includes(v.category);

export const STATUS = { draft: "Draft", verification_pending: "To verify", verified: "Verified", ready_to_market: "Ready to publish", published: "On the website", under_offer: "Under offer", closed: "Sold or let", inactive: "Set aside", archived: "Archived" };
/** What the button of each step says, and what is said when it worked. */
export const STEP = {
  verification_pending: ["Send for verification", "Sent for verification"], ready_to_market: ["Ready to publish", "Ready to publish"], published: ["Put on the website", "It is on the website now"],
  under_offer: ["Mark as under offer", "Marked as under offer"], closed: ["Sold or let", "Closed"], draft: ["Back to draft", "Back to draft"], inactive: ["Set aside", "Set aside"], archived: ["Archive", "Archived"],
};
export const stepText = (from, to) => (from === "published" && to === "ready_to_market" ? ["Take off the website", "It is off the website"] : from === "under_offer" && to === "published" ? ["Offer is off: back on the website", "Back on the website"] : from === "closed" && to === "ready_to_market" ? ["Back on the market", "Back on the market"] : STEP[to]);
