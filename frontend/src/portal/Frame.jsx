// The frame of the customer portals: one for tenants, owners, buyers and investors.
import { Suspense, useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ArrowLeftRight, ExternalLink, LogOut, MoreHorizontal, UserRound } from "lucide-react";
import { Logo } from "../shared/brand/Logo";
import { act } from "../shared/dialogs";
import { Safe } from "../shared/errors";
import { initials } from "../shared/format";
import { useHomeScreenIcon, useMeta } from "../shared/meta";
import { Notifications } from "../shared/notifications";
import { homeFor, PORTAL_NAME, useAuth } from "../shared/session";
import { Popover, PopoverClose } from "../shared/ui/popover";
import { Waiting } from "../shared/view";
import { PORTAL_MENU } from "./menu";

const line = "flex w-full items-center gap-2.5 rounded-sm px-3 py-2.5 text-left text-sm hover:bg-slate-100";

function Account({ home, kind }) {
  const { user, logout, switchTo } = useAuth();
  const nav = useNavigate();
  const leave = async () => { await logout(); nav(`/login/${kind}`); };
  const change = (role) => act(async () => { const u = await switchTo(role); nav(homeFor(u)); });
  return (
    <Popover className="w-64 p-1.5" trigger={<button type="button" className="ml-0.5 flex h-9 items-center gap-2 rounded-full bg-slate-100 text-xs font-semibold text-slate-700 hover:bg-slate-200" aria-label="My account" data-testid="account-btn"><span className="flex h-9 w-9 items-center justify-center">{initials(user.name)}</span></button>}>
      <div className="border-b border-slate-100 px-3 pb-2.5 pt-2"><p className="break-words text-sm font-semibold" data-testid={`${kind}-name`}>{user.name}</p><p className="break-all text-xs text-slate-500">{user.email}</p></div>
      <PopoverClose asChild><Link to={`${home}/account`} className={line}><UserRound size={16} />My account</Link></PopoverClose>
      {(user.other_portals || []).map((role) => <PopoverClose asChild key={role}><button type="button" className={line} onClick={() => change(role)} data-testid={`switch-${role}`}><ArrowLeftRight size={16} />Open my {PORTAL_NAME[role].toLowerCase()} portal</button></PopoverClose>)}
      <PopoverClose asChild><Link to="/" className={line}><ExternalLink size={16} />The website</Link></PopoverClose>
      <button type="button" className={line} onClick={leave} data-testid={`${kind}-logout`}><LogOut size={16} />Sign out</button>
    </Popover>
  );
}

export default function PortalFrame({ kind }) {
  const m = PORTAL_MENU[kind];
  const home = `/${kind}`;
  const loc = useLocation();
  const [more, setMore] = useState(false);
  useMeta({ title: `${m.title} portal`, noindex: true });
  useHomeScreenIcon("customer");
  useEffect(() => { setMore(false); window.scrollTo(0, 0); }, [loc.pathname]);
  useEffect(() => { document.body.dataset.tabbar = "1"; return () => { delete document.body.dataset.tabbar; }; }, []);
  const tabs = m.tabs.map(([key, text, Icon]) => ({ to: key ? `${home}/${key}` : home, end: !key, text, Icon, key: key || "home" }));
  const bar = tabs.length > 5 ? tabs.slice(0, 4) : tabs;
  const rest = tabs.slice(bar.length);
  const hidden = rest.some((t) => loc.pathname.startsWith(t.to));
  const tab = (on) => `flex min-w-0 flex-1 flex-col items-center gap-0.5 px-0 min-[360px]:px-1 pb-1.5 pt-2 text-[11px] font-medium ${on ? "text-slate-900" : "text-slate-500"}`;
  return (
    <div className="min-h-screen bg-slate-50" data-testid={`${kind}-portal`}>
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-14 max-w-5xl items-center justify-between gap-2 px-4 sm:px-6"><Link to={home} aria-label="Home" className="flex min-h-10 items-center"><Logo size="sm" /></Link><div className="flex shrink-0 items-center gap-1"><Notifications /><Account home={home} kind={kind} /></div></div>
        <nav className="no-scrollbar mx-auto hidden max-w-5xl gap-1 overflow-x-auto px-4 sm:flex" aria-label="Portal">{tabs.map((t) => <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => `shrink-0 border-b-2 px-3 py-2.5 text-sm ${isActive ? "border-slate-900 font-semibold text-slate-900" : "border-transparent text-slate-600 hover:text-slate-900"}`} data-testid={`${kind}-tab-${t.key}`}>{t.text}</NavLink>)}</nav>
      </header>
      <main className="mx-auto min-h-[70vh] max-w-5xl px-4 pb-8 pt-5 sm:px-6 sm:pt-8"><Safe on={loc.pathname}><Suspense fallback={<Waiting />}><Outlet /></Suspense></Safe></main>
      <footer className="mx-auto max-w-5xl px-4 pb-24 text-xs leading-relaxed text-slate-500 sm:px-6 sm:pb-10">{m.foot}</footer>
      <nav className="pb-safe fixed inset-x-0 bottom-0 z-40 flex border-t border-slate-200 bg-white sm:hidden" aria-label="Portal" data-testid={`${kind}-tabbar`}>
        {bar.map((t) => <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => tab(isActive)}><t.Icon size={20} /><span className="max-w-full truncate max-[359px]:tracking-tight">{t.text}</span></NavLink>)}
        {rest.length > 0 && <Popover open={more} onOpenChange={setMore} className="w-56 p-1.5" trigger={<button type="button" className={tab(hidden)} data-testid={`${kind}-bar-more`}><MoreHorizontal size={20} />More</button>}>{rest.map((t) => <PopoverClose asChild key={t.to}><Link to={t.to} className={line}><t.Icon size={17} />{t.text}</Link></PopoverClose>)}</Popover>}
      </nav>
    </div>
  );
}
