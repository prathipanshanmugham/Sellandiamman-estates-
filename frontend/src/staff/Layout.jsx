// The frame around every staff page: menu, branch, search, notifications, account.
import { createContext, Suspense, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ChevronDown, ExternalLink, LogOut, Menu, Search, UserRound, X } from "lucide-react";
import { Logo, Mark } from "../shared/brand/Logo";
import { branchPick, get, useBranchPick } from "../shared/api";
import { store } from "../shared/base";
import { Safe } from "../shared/errors";
import { initials } from "../shared/format";
import { useShared } from "../shared/load";
import { useHomeScreenIcon } from "../shared/meta";
import { Notifications } from "../shared/notifications";
import { useAuth } from "../shared/session";
import { Popover, PopoverClose } from "../shared/ui/popover";
import { Waiting } from "../shared/view";
import { barFor, countFor, menuFor } from "./menu";
import { QuickSearch } from "./QuickSearch";

// The to-do numbers beside the menu. Pages call refresh() after they finish something.
const Counts = createContext({ counts: {}, refresh: () => {} });
export const useCounts = () => useContext(Counts);

function useTodo() {
  const branch = useBranchPick();
  const [d, setD] = useState({ counts: {}, unread: 0 });
  const refresh = useCallback(() => get("/today/counts").then(setD, () => {}), [branch]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    refresh();
    const look = () => document.visibilityState === "visible" && refresh();
    const t = setInterval(look, 60e3);
    document.addEventListener("visibilitychange", look);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", look); };
  }, [refresh]);
  return { ...d, refresh };
}

// Staff who work across branches choose one to narrow every list, total and report.
function BranchPicker({ user, className = "" }) {
  const pick = useBranchPick();
  const branches = useShared("/branches", null);
  const mine = (branches || []).filter((b) => user.all_branches || (user.branch_ids || []).includes(b.id));
  useEffect(() => { if (pick && branches && !mine.some((b) => b.id === pick)) branchPick.set(""); }, [branches]); // eslint-disable-line react-hooks/exhaustive-deps
  if (mine.length < 2) return mine.length ? <span className={`truncate px-1 text-xs text-slate-500 ${className}`} data-testid="branch-name">{mine[0].name}</span> : null;
  return (
    <select className={`h-9 w-[6.75rem] truncate min-[360px]:w-auto min-[360px]:max-w-[9.5rem] rounded-sm border px-2 text-xs ${pick ? "border-slate-900 bg-slate-900 text-white" : "border-slate-200 bg-white text-slate-700"} ${className}`} value={pick} onChange={(e) => branchPick.set(e.target.value)} aria-label="Branch" data-testid="branch-picker">
      <option value="">{user.all_branches ? "All branches" : "All my branches"}</option>
      {mine.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
    </select>
  );
}

const Count = ({ n, on }) => (n > 0 ? <span className={`ml-auto min-w-5 rounded-full px-1.5 text-center text-[11px] font-semibold leading-5 tabular ${on ? "bg-white text-slate-900" : "bg-slate-700 text-slate-100"}`}>{n > 99 ? "99+" : n}</span> : null);

function SideMenu({ groups, counts, onClose }) {
  const loc = useLocation();
  const [shut, setShut] = useState(() => store.get("se_menu_shut", groups.length > 6 ? ["Website", "Company"] : []));
  const toggle = (name) => setShut((s) => { const next = s.includes(name) ? s.filter((x) => x !== name) : [...s, name]; store.set("se_menu_shut", next); return next; });
  return (
    <nav className="flex h-full flex-col bg-slate-900 text-slate-300" aria-label="Staff menu">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-slate-800 px-4"><Link to="/erp" aria-label="To do"><Logo tone="dark" size="sm" /></Link>{onClose && <button type="button" className="p-2 text-slate-400" onClick={onClose} aria-label="Close menu"><X size={20} /></button>}</div>
      <div className="flex-1 overflow-y-auto overscroll-contain py-2">
        {groups.map((g) => {
          const here = g.items.some((i) => (i.end ? loc.pathname === i.to : loc.pathname.startsWith(i.to)));
          const open = here || !shut.includes(g.name);
          return (
            <div key={g.name} className="pb-1">
              <button type="button" className="flex w-full items-center justify-between px-4 pb-1 pt-2.5 text-left text-xs font-semibold text-slate-400 hover:text-slate-200" onClick={() => toggle(g.name)} aria-expanded={open}>{g.name}<ChevronDown size={13} className={`transition-transform ${open ? "" : "-rotate-90"}`} /></button>
              {open && g.items.map(({ to, text, icon: Icon, end, ...i }) => (
                <NavLink key={to} to={to} end={end} data-testid={`erp-nav-${to.split("/").pop()}`} className={({ isActive }) => `flex items-center gap-3 px-4 py-2.5 text-sm lg:py-[7px] ${isActive ? "bg-slate-800 font-medium text-white" : "hover:bg-slate-800/60 hover:text-white"}`}>
                  {({ isActive }) => <><Icon size={16} className="shrink-0" />{text}<Count n={countFor(i, counts)} on={isActive} /></>}
                </NavLink>
              ))}
            </div>
          );
        })}
      </div>
    </nav>
  );
}

function Account({ user, onLeave }) {
  const cls = "flex w-full items-center gap-2.5 rounded-sm px-3 py-2.5 text-left text-sm hover:bg-slate-100";
  return (
    <Popover className="w-60 p-1.5" trigger={<button type="button" className="ml-0.5 flex h-9 w-9 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-700 hover:bg-slate-200" aria-label="My account" data-testid="account-btn">{initials(user.name)}</button>}>
      <div className="border-b border-slate-100 px-3 pb-2.5 pt-2"><p className="text-sm font-semibold" data-testid="erp-user-name">{user.name}</p><p className="text-xs text-slate-500" data-testid="erp-user-role">{user.role_label}</p></div>
      <PopoverClose asChild><Link to="/erp/account" className={cls}><UserRound size={16} /> My account</Link></PopoverClose>
      <a href="/" target="_blank" rel="noreferrer" className={cls}><ExternalLink size={16} /> Open the website</a>
      <button type="button" className={cls} onClick={onLeave} data-testid="logout-btn"><LogOut size={16} /> Sign out</button>
    </Popover>
  );
}

export default function StaffLayout() {
  useHomeScreenIcon("staff");
  const { user, logout, can } = useAuth();
  const branch = useBranchPick();
  const nav = useNavigate();
  const loc = useLocation();
  const [menu, setMenu] = useState(false);
  const [search, setSearch] = useState(false);
  const todo = useTodo();
  const groups = useMemo(() => menuFor(can), [user]); // eslint-disable-line react-hooks/exhaustive-deps
  const bar = barFor(user.role, groups);
  useEffect(() => { setMenu(false); setSearch(false); window.scrollTo(0, 0); }, [loc.pathname]);
  useEffect(() => { document.body.dataset.tabbar = "1"; return () => { delete document.body.dataset.tabbar; }; }, []);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "/" && !/^(input|textarea|select)$/i.test(e.target.tagName) && !e.target.isContentEditable) { e.preventDefault(); setSearch(true); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const leave = async () => { await logout(); nav("/erp/login"); };
  const important = user.mfa_enabled === false && ["super_admin", "director"].includes(user.role) && loc.pathname === "/erp";
  return (
    <Counts.Provider value={todo}>
      <div className="flex min-h-screen bg-slate-50">
        <aside className="sticky top-0 hidden h-screen w-56 shrink-0 lg:block"><SideMenu groups={groups} counts={todo.counts} /></aside>
        {menu && <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-label="Menu"><div className="h-full w-72 max-w-[85vw] shadow-2xl"><SideMenu groups={groups} counts={todo.counts} onClose={() => setMenu(false)} /></div><button type="button" className="flex-1 bg-slate-950/50" onClick={() => setMenu(false)} aria-label="Close menu" /></div>}
        <div className="min-w-0 flex-1">
          <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 sm:px-6">
            <div className="flex min-w-0 items-center gap-1"><button type="button" className="-ml-1 hidden p-2 sm:block lg:hidden" onClick={() => setMenu(true)} aria-label="Open menu"><Menu size={20} /></button><Link to="/erp" className="shrink-0 lg:hidden" aria-label="To do">{(user.all_branches || user.branch_ids?.length > 1) && <Mark className="h-6 w-auto sm:hidden" />}<Logo size="sm" className={`!h-5 sm:!h-6 ${user.all_branches || user.branch_ids?.length > 1 ? "hidden sm:block" : ""}`} /></Link>
              <button type="button" className="hidden w-72 items-center gap-2 rounded-sm border border-slate-200 bg-slate-50 px-3 py-2 text-left text-sm text-slate-500 hover:border-slate-400 lg:flex" onClick={() => setSearch(true)}><Search size={15} />Find anything<kbd className="ml-auto text-xs text-slate-400">/</kbd></button></div>
            <div className="flex shrink-0 items-center gap-0.5">
              <BranchPicker user={user} />
              <button type="button" className="p-2 text-slate-600 lg:hidden" onClick={() => setSearch(true)} aria-label="Find anything" data-testid="quick-search-btn"><Search size={19} /></button>
              <Notifications unread={todo.unread} onRead={todo.refresh} />
              <Account user={user} onLeave={leave} />
            </div>
          </header>
          {important && <p className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900 sm:px-6" data-testid="mfa-nudge">Your account can approve payments and change settings. <Link to="/erp/account" className="font-semibold underline">Turn on 2-step sign-in</Link> to protect it.</p>}
          <main className="px-4 pb-28 pt-4 sm:p-6 sm:pb-12 lg:p-8"><Safe on={loc.pathname}><Suspense fallback={<Waiting />}><Outlet key={branch} /></Suspense></Safe></main>
        </div>
        <nav className="pb-safe fixed inset-x-0 bottom-0 z-40 grid grid-flow-col border-t border-slate-200 bg-white sm:hidden" aria-label="Main places" data-testid="staff-tabbar">
          {bar.map(({ to, text, short, icon: Icon, end, ...i }) => <NavLink key={to} to={to} end={end} className={({ isActive }) => `relative flex min-w-0 flex-col items-center gap-0.5 px-1 pb-1.5 pt-2 text-[11px] font-medium ${isActive ? "text-slate-900" : "text-slate-500"}`}><Icon size={20} /><span className="max-w-full truncate">{short || text}</span>{countFor(i, todo.counts) > 0 && <span className="absolute right-[calc(50%-1.25rem)] top-1.5 h-2 w-2 rounded-full bg-brand-red" aria-label="needs attention" />}</NavLink>)}
          <button type="button" className="flex flex-col items-center gap-0.5 px-1 pb-1.5 pt-2 text-[11px] font-medium text-slate-500" onClick={() => setMenu(true)} data-testid="erp-menu-toggle"><Menu size={20} />Menu</button>
        </nav>
        {search && <QuickSearch onClose={() => setSearch(false)} />}
      </div>
    </Counts.Provider>
  );
}
