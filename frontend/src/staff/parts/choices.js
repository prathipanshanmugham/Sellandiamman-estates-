// Words offered in forms, in one place.
import { options } from "../../shared/format";

export const STAGES = ["new", "contacted", "qualified", "requirements", "matched", "site_visit", "negotiation", "won", "lost"];
export const OPEN_STAGES = STAGES.slice(0, 7);
export const SOURCES = options([["phone", "Phone call"], "whatsapp", ["walk_in", "Walk-in"], "website", "referral", ["portal", "Property portal"], ["social", "Social media"], "broker", "existing_customer", "campaign"]);
export const INTERESTS = options(["buy", "rent", ["lease", "Lease"], ["short_stay", "Short stay"], "sell", ["management", "Property management"], ["commercial", "Commercial space"], "other"]);
export const LEAD_TYPES = options(["buyer", "seller", "tenant", "landlord", "guest", "investor", "business"]);
export const CUSTOMER_TYPES = options(["buyer", "seller", "tenant", "landlord", "owner", "guest", "investor", "business"]);
export const CONTACT = options([["phone", "Phone"], ["whatsapp", "WhatsApp"], ["email", "Email"]]);
export const LANGUAGES = options(["english", "tamil", "hindi", "malayalam", "telugu", "kannada", "other"]);
export const LOST = options([["budget_mismatch", "Budget did not fit"], ["bought_elsewhere", "Bought or rented elsewhere"], ["not_responding", "Not responding"], ["requirement_changed", "Requirement changed"], ["location_mismatch", "Location did not fit"], ["duplicate", "Duplicate"], ["other", "Other"]]);
export const DEAL_TYPES = options([["sale", "Sale"], ["rent", "Rent"], ["lease", "Lease"]]);
export const VISIT_TIMES = { morning: "in the morning", afternoon: "in the afternoon", evening: "in the evening" };
export const INVOICE_FOR = options([["brokerage", "Commission"], ["management", "Property management"], ["shortstay", "Short stays"], ["marketing", "Marketing"], ["other", "Other"]]);
