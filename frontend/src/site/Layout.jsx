// The frame of the website: header with the customer login, footer with the staff sign-in.
import { Suspense, useEffect, useState } from "react";
import { Link, Outlet, ScrollRestoration, useLocation } from "react-router-dom";
import { Eye, Facebook, Globe, Heart, Instagram, Linkedin, Mail, MapPin, Menu, MessageCircle, Phone, UserRound, X, Youtube } from "lucide-react";
import { Logo } from "../components/brand/Logo";
import { visitStore } from "../shared/base";
import { Safe } from "../shared/errors";
import { phoneText } from "../shared/format";
import { photo, placeUrl, telLink, waLink } from "../shared/links";
import { forgetPageData, useGet, useShared } from "../shared/load";
import { homeFor, useAuth } from "../shared/session";
import { ErrorBox, Waiting } from "../shared/view";
import { MENU, real, rememberCampaign, Site, useSaved, useSite } from "./site";

const MORE = [["/services", "Services"], ["/insights", "Guides"], ["/contact", "Contact"]];

export function Brand({ dark = false, stacked = false, size = "md" }) {
  const { logo } = useSite();
  return logo ? <img src={photo(logo, 480)} alt="Sellandiamman Estates" className="h-10 w-auto max-w-[12rem] object-contain" /> : <Logo tone={dark ? "dark" : "light"} size={size} stacked={stacked} />;
}

/** "Customer login", or straight to their own page for someone who is signed in. */
function Login({ className, onClick, icon = false }) {
  const { user } = useAuth();
  const [to, text] = user ? [homeFor(user), user.role in { tenant: 1, owner: 1, buyer: 1, investor: 1 } ? "My page" : "Workspace"] : ["/login", "Customer login"];
  return <Link to={to} className={className} onClick={onClick} aria-label={icon ? text : undefined} data-testid="nav-customer-login"><UserRound size={icon ? 21 : 16} />{!icon && text}</Link>;
}

function Header() {
  const loc = useLocation();
  const saved = useSaved();
  const [open, setOpen] = useState(false);
  useEffect(() => { setOpen(false); }, [loc.pathname, loc.search]);
  useEffect(() => { document.body.style.overflow = open ? "hidden" : ""; return () => { document.body.style.overflow = ""; }; }, [open]);
  const asked = new URLSearchParams(loc.search);
  const on = (m) => loc.pathname === "/properties" && Object.entries(m.q).every(([k, v]) => asked.get(k) === v);
  const cls = (now) => `whitespace-nowrap text-sm transition-colors ${now ? "font-semibold text-slate-900" : "text-slate-600 hover:text-slate-900"}`;
  return (
    <header className="sticky top-0 z-40 border-b border-slate-200 bg-white">
      <div className="container-x flex h-16 items-center justify-between gap-4">
        <Link to="/" aria-label="Sellandiamman Estates, home page" data-testid="site-logo-link"><Brand /></Link>
        <nav className="hidden items-center gap-5 lg:flex xl:gap-7" aria-label="Main">{MENU.map((m) => <Link key={m.text} to={m.to} className={cls(on(m))} data-testid={`nav-${m.text.split(" ")[0].toLowerCase()}`}>{m.text}</Link>)}{MORE.map(([to, text]) => <Link key={to} to={to} className={cls(loc.pathname.startsWith(to))} data-testid={`nav-${to.slice(1)}`}>{text}</Link>)}</nav>
        <div className="flex items-center gap-0.5 sm:gap-1">
          <Link to="/shortlist" className="relative rounded-sm p-2.5 text-slate-700 hover:bg-slate-100" aria-label={`Saved properties, ${saved.length}`} data-testid="nav-shortlist"><Heart size={20} />{saved.length > 0 && <span className="absolute right-1 top-1 min-w-4 rounded-full bg-slate-900 px-1 text-center text-[10px] font-semibold leading-4 text-white">{saved.length}</span>}</Link>
          <Login icon className="rounded-sm p-2.5 text-slate-700 hover:bg-slate-100 lg:hidden" />
          <Link to="/list-property" className="btn-line btn-sm ml-1 hidden xl:inline-flex">List your property</Link>
          <Login className="btn-dark btn-sm ml-1 hidden lg:inline-flex" />
          <button type="button" className="rounded-sm p-2.5 text-slate-900 hover:bg-slate-100 lg:hidden" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={open ? "Close the menu" : "Open the menu"} data-testid="mobile-menu-toggle">{open ? <X size={22} /> : <Menu size={22} />}</button>
        </div>
      </div>
      {open && <nav className="absolute inset-x-0 top-full h-[calc(100dvh-4rem)] overflow-y-auto overscroll-contain border-t border-slate-200 bg-white px-4 pb-10 pt-2 lg:hidden" aria-label="Main" data-testid="mobile-menu">
        {[...MENU.map((m) => [m.to, m.text]), ...MORE, ["/about", "About us"], ["/requirement", "Tell us what you look for"]].map(([to, text]) => <Link key={text} to={to} className="block border-b border-slate-100 py-3.5 font-heading text-lg text-slate-900">{text}</Link>)}
        <div className="mt-6 grid gap-3"><Link to="/list-property" className="btn-dark min-h-12">List your property</Link><Login className="btn-line min-h-12" /></div>
      </nav>}
    </header>
  );
}

const SOCIAL = { facebook: Facebook, instagram: Instagram, youtube: Youtube, linkedin: Linkedin, x: Globe, google_business: MapPin };
const PAGES = [["/about", "About us"], ["/insights", "Guides"], ["/faq", "Questions and answers"], ["/requirement", "Tell us what you look for"], ["/list-property", "List your property"], ["/legal/privacy", "Privacy"], ["/legal/terms", "Terms"], ["/legal/disclaimer", "About the listings"], ["/legal/cookies", "Cookies"]];

function Footer() {
  const s = useSite();
  const social = Object.entries(s.social || {}).filter(([, url]) => url);
  const head = "font-heading text-sm font-semibold text-white";
  const item = "block py-1.5 leading-snug hover:text-white";
  return (
    <footer className="bg-slate-900 text-sm text-slate-300">
      <div className="container-x grid grid-cols-2 gap-x-6 gap-y-10 py-12 lg:grid-cols-[1.4fr_1fr_1fr_1.2fr] lg:gap-10 lg:py-16">
        <div className="col-span-2 lg:col-span-1"><Brand dark /><p className="mt-4 max-w-sm leading-relaxed text-slate-400">{s.content.footer_tagline}</p>
          {s.rera_no && <p className="mt-3 text-xs text-slate-400" data-testid="footer-rera">TNRERA agent registration: {s.rera_no}</p>}
          {social.length > 0 && <div className="mt-5 flex gap-2">{social.map(([k, url]) => { const Icon = SOCIAL[k] || Globe; return <a key={k} href={url} target="_blank" rel="noopener noreferrer" aria-label={k.replace("_", " ")} className="rounded-sm border border-slate-700 p-2.5 text-slate-400 hover:border-slate-500 hover:text-white"><Icon size={16} /></a>; })}</div>}</div>
        <div><p className={head}>Services</p><ul className="mt-3">{s.content.services.slice(0, 8).map((x) => <li key={x.slug}><Link className={item} to={`/services/${x.slug}`}>{x.title}</Link></li>)}</ul></div>
        <div><p className={head}>Company</p><ul className="mt-3">{PAGES.map(([to, text]) => <li key={to}><Link className={item} to={to}>{text}</Link></li>)}</ul></div>
        <div className="col-span-2 lg:col-span-1" data-testid="footer-contact"><p className={head}>Contact</p>
          <div className="mt-3 space-y-3">{s.address && <p className="flex gap-2.5"><MapPin size={16} className="mt-0.5 shrink-0 text-slate-500" />{s.address}</p>}
            {real(s.phone) && <a href={telLink(s.phone)} className="flex gap-2.5 hover:text-white"><Phone size={16} className="mt-0.5 shrink-0 text-slate-500" />{phoneText(s.phone)}</a>}
            {s.email && <a href={`mailto:${s.email}`} className="flex gap-2.5 break-all hover:text-white"><Mail size={16} className="mt-0.5 shrink-0 text-slate-500" />{s.email}</a>}
            {s.office_hours && <p className="text-slate-400">{s.office_hours}</p>}</div>
          {s.branches.length > 0 && <div className="mt-6"><p className={head}>Towns</p><p className="mt-2 flex flex-wrap gap-x-4" data-testid="footer-towns">{[...new Set(s.branches.map((b) => b.city))].map((city) => <Link key={city} className={item} to={placeUrl(city)}>{city}</Link>)}</p></div>}</div>
      </div>
      <div className="border-t border-slate-800"><div className="container-x flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] text-xs text-slate-400"><span>© {new Date().getFullYear()} Sellandiamman Estates</span><span className="flex gap-5"><Link to="/login" className="py-2 underline underline-offset-2 hover:text-white" data-testid="footer-customer-login">Customer login</Link><Link to="/erp/login" className="py-2 underline underline-offset-2 hover:text-white" data-testid="footer-staff-login">Staff sign in</Link></span></div></div>
    </footer>
  );
}

// Staff look at a draft of the website by opening it with ?preview=draft. It stays on until they leave the draft.
function useDraft() {
  const { search } = useLocation();
  const [on, setOn] = useState(() => visitStore.get("se_draft", false));
  useEffect(() => { if (new URLSearchParams(search).get("preview") === "draft") { visitStore.set("se_draft", true); setOn(true); } }, [search]);
  const g = useGet(on ? "/cms/site" : null);
  return { on, draft: on ? g.data?.draft : null, refused: on && !!g.error, leave: () => { visitStore.drop("se_draft"); setOn(false); } };
}

export default function SiteLayout() {
  const settings = useShared("/public/settings", {});
  const branches = useShared("/public/branches", []);
  const g = useGet("/public/site");
  const d = useDraft();
  const loc = useLocation();
  useEffect(() => { rememberCampaign(); return forgetPageData; }, []);
  const content = d.draft || g.data;
  if (!content) return g.error ? <div className="mx-auto max-w-md px-4 pt-24"><Logo /><ErrorBox error={g.error} onRetry={g.reload} className="mt-8" /></div> : <Waiting full />;
  const wa = waLink(real(settings.whatsapp), "Hello Sellandiamman Estates, I have a question.");
  const strip = "flex flex-wrap items-center justify-center gap-x-3 gap-y-1 px-4 py-2 text-center text-xs";
  return (
    <Site.Provider value={{ ...settings, branches, content }}>
      <ScrollRestoration getKey={(l) => (l.key === "default" ? `${l.pathname}${l.search}` : l.key)} />
      <div className="flex min-h-screen flex-col bg-white">
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-3">To the page</a>
        {d.draft && <div className={`${strip} bg-amber-100 font-medium text-amber-900`} data-testid="draft-preview-banner"><Eye size={14} />This is the draft. Visitors still see the old version.<Link to="/erp/website" className="underline">Back to the editor</Link><button type="button" className="underline" onClick={d.leave}>Leave the draft</button></div>}
        {d.refused && <div className={`${strip} bg-amber-100 text-amber-900`}>Sign in as staff to see the draft.<button type="button" className="underline" onClick={d.leave}>All right</button></div>}
        {settings.demo_mode && <div className={`${strip} bg-slate-100 text-slate-600`} data-testid="demo-banner">These are sample listings, not real properties.</div>}
        {content.announcement && <div className={`${strip} bg-slate-900 font-medium text-white`} data-testid="announcement-bar">{content.announcement}</div>}
        <Header />
        <main id="main" className="flex-1"><Safe on={loc.pathname}><Suspense fallback={<div className="container-x py-24"><Waiting /></div>}><Outlet /></Suspense></Safe></main>
        <Footer />
        {wa && <a href={wa} target="_blank" rel="noopener noreferrer" className="fixed bottom-[max(1.25rem,env(safe-area-inset-bottom))] right-4 z-30 flex h-13 w-13 items-center justify-center rounded-full bg-[#1f9d55] p-3.5 text-white shadow-lg hover:bg-[#187a42] sm:right-6" aria-label="Write to us on WhatsApp" data-testid="whatsapp-float-btn"><MessageCircle size={24} /></a>}
      </div>
    </Site.Provider>
  );
}
