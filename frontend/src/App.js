import { Suspense } from "react";
import { createBrowserRouter, createHashRouter, Navigate, Outlet, RouterProvider, useParams } from "react-router-dom";
import { Toaster } from "sonner";
import { DemoLayer } from "@demo";
import { IS_DEMO } from "./shared/base";
import { DialogProvider } from "./shared/dialogs";
import { page, RouteFault } from "./shared/errors";
import { AuthProvider, Gate, Portal, PORTALS, SignedIn, Staff } from "./shared/session";
import { Missing, Waiting } from "./shared/view";

// Every page is its own small file, loaded when it is opened.
const at = (load, name) => page(load, name);
const signin = () => import("./signin/SignIn");
const StaffSignIn = at(signin, "StaffSignIn");
const CustomerChoice = at(signin, "CustomerChoice");
const CustomerSignIn = at(signin, "CustomerSignIn");
const NewPassword = at(signin, "NewPassword");
const TwoStepFirst = at(() => import("./signin/Security"), "TwoStepFirst");

// The website: the frame and the home page come first, the rest when it is opened
const SiteLayout = at(() => import("./site/Layout"));
const NoPage = at(() => import("./site/parts"), "NotFound");
const texts = () => import("./site/Pages");
const guides = () => import("./site/Insights");
const Place = at(() => import("./site/Place"));
const SITE = [
  ["properties", at(() => import("./site/Catalogue"))], ["properties/:listingId", at(() => import("./site/PropertyPage"))], ["properties-in/:city", Place], ["properties-in/:city/:locality", Place],
  ["shortlist", at(() => import("./site/Saved"))], ["list-property", at(() => import("./site/ListProperty"))], ["requirement", at(texts, "Requirement")], ["contact", at(texts, "Contact")],
  ["services", at(texts, "Services")], ["services/:slug", at(texts, "Service")], ["about", at(texts, "About")], ["faq", at(texts, "Faq")], ["legal/:slug", at(texts, "Legal")],
  ["insights", at(guides, "Insights")], ["insights/:slug", at(guides, "Article")],
];
const Home = at(() => import("./site/Home"));

const StaffLayout = at(() => import("./staff/Layout"));
// [path, what the role needs, page]
const STAFF = [
  ["calendar", null, at(() => import("./staff/today/Calendar"))],
  ["tasks", "tasks", at(() => import("./staff/today/Tasks"))],
  ["approvals", "deals:w|finance:w|shortstay:w", at(() => import("./staff/today/Approvals"))],
  ["leads", "leads", at(() => import("./staff/sales/Leads"))],
  ["leads/:id", "leads", at(() => import("./staff/sales/LeadDetail"))],
  ["visits", "leads", at(() => import("./staff/sales/Visits"))],
  ["deals", "deals", at(() => import("./staff/sales/Deals"))],
  ["deals/:id", "deals", at(() => import("./staff/sales/DealDetail"))],
  ["customers", "customers", at(() => import("./staff/sales/Customers"))],
  ["customers/:id", "customers", at(() => import("./staff/sales/CustomerDetail"))],
  ["properties", "properties", at(() => import("./staff/properties/Properties"))],
  ["properties/new", "properties:w", at(() => import("./staff/properties/PropertyForm"))],
  ["properties/:id", "properties", at(() => import("./staff/properties/PropertyDetail"))],
  ["properties/:id/edit", "properties:w", at(() => import("./staff/properties/PropertyForm"))],
  ["owners", "owners", at(() => import("./staff/properties/Owners"))],
  ["owners/:id", "owners", at(() => import("./staff/properties/OwnerDetail"))],
  ["agreements", "agreements", at(() => import("./staff/properties/Agreements"))],
  ["agreements/new", "agreements:w", at(() => import("./staff/properties/AgreementEditor"))],
  ["agreements/:id", "agreements", at(() => import("./staff/properties/AgreementEditor"))],
  ["documents", "documents", at(() => import("./staff/properties/Documents"))],
  ["collections", "leases", at(() => import("./staff/rentals/Collections"))],
  ["leases", "leases", at(() => import("./staff/rentals/Leases"))],
  ["leases/:id", "leases", at(() => import("./staff/rentals/LeaseDetail"))],
  ["statements", "leases|finance", at(() => import("./staff/rentals/Statements"))],
  ["tickets", "maintenance", at(() => import("./staff/care/Tickets"))],
  ["tickets/:id", "maintenance", at(() => import("./staff/care/TicketDesk"))],
  ["maintenance", "maintenance", at(() => import("./staff/care/Repairs"))],
  ["short-stay", "shortstay", at(() => import("./staff/stays/Stays"))],
  ["finance", "finance", at(() => import("./staff/money/Invoices"))],
  ["expenses", "finance", at(() => import("./staff/money/Expenses"))],
  ["ledger", "finance", at(() => import("./staff/money/Ledger"))],
  ["investors", "investors", at(() => import("./staff/money/Investors"))],
  ["investors/projects/:id", "investors", at(() => import("./staff/money/ProjectDetail"))],
  ["investors/:id", "investors", at(() => import("./staff/money/InvestorDetail"))],
  ["business", "dashboard", at(() => import("./staff/figures/Business"))],
  ["ceo", "ceo", at(() => import("./staff/figures/Health"))],
  ["reports", "reports", at(() => import("./staff/figures/Reports"))],
  ["tools", null, at(() => import("./staff/tools/Calculators"))],
  ["website", "cms", at(() => import("./staff/website/Website"))],
  ["insights", "cms", at(() => import("./staff/website/Insights"))],
  ["insights/:id", "cms", at(() => import("./staff/website/InsightEditor"))],
  ["campaigns", "cms", at(() => import("./staff/website/Campaigns"))],
  ["team", null, at(() => import("./staff/company/Team"))],
  ["places", "settings|properties", at(() => import("./staff/company/Places"))],
  ["users", "users", at(() => import("./staff/company/Users"))],
  ["vault", "vault", at(() => import("./staff/company/vault/Vault"))],
  ["ai-agents", "ai", at(() => import("./staff/company/AiAgents"))],
  ["settings", "settings", at(() => import("./staff/company/Settings"))],
  ["audit", "audit", at(() => import("./staff/company/Audit"))],
  ["account", null, at(() => import("./staff/company/Account"))],
];
const Todo = at(() => import("./staff/today/Todo"));

// The customer portals: one frame, one set of pages for requests, papers and the account
const PortalFrame = at(() => import("./portal/Frame"));
const RequestPage = at(() => import("./portal/Requests"), "RequestPage");
const Account = at(() => import("./portal/Account"));
const words = () => import("./portal/pages");
const PORTAL = {
  tenant: [["", at(() => import("./portal/tenant/Home"))], ["rent", at(() => import("./portal/tenant/Rent"))], ["bills", at(() => import("./portal/tenant/Bills"))], ["requests", at(words, "TenantRequests")], ["documents", at(words, "TenantDocuments")]],
  owner: [["", at(() => import("./portal/owner/Home"))], ["rent", at(() => import("./portal/owner/Rent"))], ["statements", at(() => import("./portal/owner/Statements"))], ["bills", at(() => import("./portal/owner/Bills"))], ["stays", at(() => import("./portal/owner/Stays"))], ["requests", at(() => import("./portal/owner/Requests"))], ["documents", at(words, "OwnerDocuments")]],
  buyer: [["", at(() => import("./portal/buyer/Home"))], ["requests", at(words, "BuyerRequests")], ["documents", at(words, "BuyerDocuments")]],
  investor: [["", at(() => import("./portal/investor/Home"))], ["holdings/:id", at(() => import("./portal/investor/Holding"))], ["payouts", at(() => import("./portal/investor/Payouts"))], ["updates", at(() => import("./portal/investor/Updates"))], ["requests", at(words, "InvestorRequests")], ["documents", at(() => import("./portal/investor/Papers"))]],
};
const portal = (kind) => ({
  path: `/${kind}`, element: <Portal role={kind}><PortalFrame kind={kind} /></Portal>, children: [
    ...PORTAL[kind].map(([path, Page]) => (path ? { path, element: <Page /> } : { index: true, element: <Page /> })),
    { path: "requests/:id", element: <RequestPage base={`/${kind}/requests`} /> }, { path: "account", element: <Account /> },
    { path: "*", element: <Missing what="This page" back={`/${kind}`} backLabel="Home" /> },
  ],
});

function Frame() {
  return (
    <AuthProvider><DialogProvider>
      <Suspense fallback={<Waiting full />}><Outlet /></Suspense>
      <Toaster position="bottom-center" richColors closeButton />
      {DemoLayer && <DemoLayer />}
    </DialogProvider></AuthProvider>
  );
}
function Moved({ to }) { const p = useParams(); return <Navigate to={to(p)} replace />; }

const routes = [{
  element: <Frame />, errorElement: <RouteFault />,
  children: [
    { path: "/erp/login", element: <StaffSignIn /> },
    { path: "/erp/reset-password", element: <NewPassword /> },
    { path: "/erp/setup-2-step", element: <SignedIn><TwoStepFirst /></SignedIn> },
    { path: "/login", element: <CustomerChoice /> },
    { path: "/login/:type", element: <CustomerSignIn /> },
    { path: "/erp", element: <Staff><StaffLayout /></Staff>, children: [
      { index: true, element: <Todo /> },
      ...STAFF.map(([path, rights, Page]) => ({ path, element: <Gate rights={rights}><Page /></Gate> })),
      { path: "security", element: <Moved to={() => "/erp/account"} /> },
      { path: "inv-projects/:id", element: <Moved to={(p) => `/erp/investors/projects/${p.id}`} /> },
      { path: "*", element: <Missing what="This page" back="/erp" backLabel="Back to the to-do list" /> },
    ] },
    ...Object.keys(PORTALS).map(portal),
    { path: "/", element: <SiteLayout />, children: [{ index: true, element: <Home /> }, ...SITE.map(([path, Page]) => ({ path, element: <Page /> })), { path: "*", element: <NoPage /> }] },
  ],
}];

// The hosted preview lives inside one page, so it keeps the place after a "#".
const router = (IS_DEMO ? createHashRouter : createBrowserRouter)(routes);
export default function App() { return <RouterProvider router={router} />; }
