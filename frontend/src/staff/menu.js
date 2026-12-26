// The staff menu, grouped by the work people do. `rights`: who sees it; `counts`: which to-do numbers show beside it.
import {
  BarChart3, Bot, Building2, Calculator, CalendarDays, CalendarRange, CheckSquare, ClipboardList, Contact, FileSignature, FileText, FolderLock, Gauge, HandCoins, Handshake, Home, KeyRound, LifeBuoy, LineChart, LockKeyhole,
  MapPin, MapPinned, Megaphone, Network, Newspaper, PanelsTopLeft, PiggyBank, Receipt, ReceiptText, ScrollText, Settings, ShieldCheck, Stamp, Users, UserSquare, Wallet, Wrench,
} from "lucide-react";

export const MENU = [
  { name: "Today", items: [
    { to: "/erp", text: "To do", icon: ClipboardList, end: true },
    { to: "/erp/calendar", text: "Calendar", icon: CalendarRange },
    { to: "/erp/tasks", text: "Tasks", icon: CheckSquare, rights: "tasks", counts: ["tasks", "cleaning"] },
    { to: "/erp/approvals", text: "Approvals", icon: Stamp, rights: "deals:w|finance:w|shortstay:w", counts: ["approvals"] }] },
  { name: "Sales", items: [
    { to: "/erp/leads", text: "Enquiries", icon: Users, rights: "leads", counts: ["follow_ups", "new_leads", "unassigned"] },
    { to: "/erp/visits", text: "Site visits", icon: MapPin, rights: "leads", counts: ["visit_requests", "visits_done"] },
    { to: "/erp/deals", text: "Deals", icon: Handshake, rights: "deals" },
    { to: "/erp/customers", text: "Customers", icon: Contact, rights: "customers" }] },
  { name: "Properties", items: [
    { to: "/erp/properties", text: "Properties", icon: Building2, rights: "properties", counts: ["to_verify", "to_publish"] },
    { to: "/erp/owners", text: "Owners", icon: UserSquare, rights: "owners" },
    { to: "/erp/agreements", text: "Agreements", icon: FileSignature, rights: "agreements" },
    { to: "/erp/documents", text: "Documents", icon: FolderLock, rights: "documents", counts: ["documents_ending"] }] },
  { name: "Rentals", items: [
    { to: "/erp/collections", text: "Rent & bills due", short: "Rent", icon: HandCoins, rights: "leases", counts: ["payments_to_check", "rent_late"] },
    { to: "/erp/leases", text: "Leases", icon: FileText, rights: "leases", counts: ["leases_ending"] },
    { to: "/erp/statements", text: "Owner payouts", short: "Payouts", icon: ReceiptText, rights: "leases|finance", counts: ["statements_to_pay"] }] },
  { name: "Care", items: [
    { to: "/erp/tickets", text: "Service requests", short: "Requests", icon: LifeBuoy, rights: "maintenance", counts: ["requests_new", "requests_unread"] },
    { to: "/erp/maintenance", text: "Repairs & vendors", icon: Wrench, rights: "maintenance", counts: ["repairs_late"] }] },
  { name: "Short stays", items: [
    { to: "/erp/short-stay", text: "Short stays", icon: CalendarDays, rights: "shortstay", counts: ["stay_requests", "stay_conflicts", "arrivals", "departures", "no_check_in"] }] },
  { name: "Money", items: [
    { to: "/erp/finance", text: "Invoices", icon: Receipt, rights: "finance", counts: ["invoices_late"] },
    { to: "/erp/expenses", text: "Expenses", icon: Wallet, rights: "finance" },
    { to: "/erp/ledger", text: "Ledger", icon: ScrollText, rights: "finance" },
    { to: "/erp/investors", text: "Investors", icon: PiggyBank, rights: "investors" },
    { to: "/erp/business", text: "Business figures", icon: LineChart, rights: "dashboard" },
    { to: "/erp/ceo", text: "Company health", icon: Gauge, rights: "ceo" },
    { to: "/erp/reports", text: "Reports", icon: BarChart3, rights: "reports" },
    { to: "/erp/tools", text: "Calculators", icon: Calculator }] },
  { name: "Website", items: [
    { to: "/erp/website", text: "Website editor", short: "Website", icon: PanelsTopLeft, rights: "cms" },
    { to: "/erp/insights", text: "Insights", icon: Newspaper, rights: "cms" },
    { to: "/erp/campaigns", text: "Campaigns", icon: Megaphone, rights: "cms|leads:e" }] },
  { name: "Company", items: [
    { to: "/erp/team", text: "Team", icon: Network },
    { to: "/erp/places", text: "Branches & places", icon: MapPinned, rights: "settings|properties" },
    { to: "/erp/users", text: "Users & roles", icon: ShieldCheck, rights: "users" },
    { to: "/erp/vault", text: "Passwords", icon: LockKeyhole, rights: "vault" },
    { to: "/erp/ai-agents", text: "AI agents", icon: Bot, rights: "ai" },
    { to: "/erp/settings", text: "Settings", icon: Settings, rights: "settings" },
    { to: "/erp/audit", text: "Activity log", short: "Activity", icon: KeyRound, rights: "audit" }] },
];
export const TODO_ICON = Home;

const has = (can, rights) => !rights || rights.split("|").some((r) => can(...r.split(":")));
export const menuFor = (can) => MENU.map((g) => ({ ...g, items: g.items.filter((i) => has(can, i.rights)) })).filter((g) => g.items.length);
export const countFor = (item, counts) => (item.counts || []).reduce((n, k) => n + (counts[k] || 0), 0);

// The four places on the phone's bottom bar, beside the menu: what each role uses all day.
const BAR = {
  sales_agent: ["/erp/leads", "/erp/visits", "/erp/properties"], property_manager: ["/erp/collections", "/erp/tickets", "/erp/leases"], accountant: ["/erp/collections", "/erp/statements", "/erp/finance"],
  shortstay_ops: ["/erp/short-stay", "/erp/tasks", "/erp/tickets"], marketing: ["/erp/insights", "/erp/website", "/erp/properties"], auditor: ["/erp/ledger", "/erp/reports", "/erp/audit"],
};
export function barFor(role, groups) {
  const all = groups.flatMap((g) => g.items);
  const want = ["/erp", ...(BAR[role] || ["/erp/leads", "/erp/collections", "/erp/tickets"])];
  return want.map((to) => all.find((i) => i.to === to)).filter(Boolean);
}
