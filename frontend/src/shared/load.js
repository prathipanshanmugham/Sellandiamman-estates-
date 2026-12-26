// Loading data for a page. A newer question cancels the older one, so a slow reply can never overwrite a fresh one;
// what is already on the screen stays there while it is refreshed, and a failure can be tried again.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { get, query, useBranchPick } from "./api";

// The server puts the data of a website page into its first HTML, so that page shows at once.
let sent = null;
function fromPage(path, params) {
  if (sent === null) {
    try { sent = JSON.parse(document.getElementById("page-data")?.textContent || "{}"); } catch { sent = {}; }
  }
  const q = query(params);
  return sent[`${path}${q ? `?${q}` : ""}`];
}
/** After the first page the data in the HTML is old: everything is asked for again. */
export const forgetPageData = () => { sent = {}; };

// Website pages keep what they showed for a few minutes, so going back is instant and lands on the same spot.
const seen = new Map();
const KEEP = 3 * 60e3;
const isPublic = (path) => path.startsWith("/public/");
const shown = (path, key) => { const x = isPublic(path) && seen.get(key); return x && Date.now() - x.at < KEEP ? x.data : undefined; };
function remember(path, key, data) {
  if (!isPublic(path)) return;
  seen.delete(key);
  seen.set(key, { at: Date.now(), data });
  if (seen.size > 40) seen.delete(seen.keys().next().value);
}

export function useGet(path, params, { skip = false } = {}) {
  const branch = useBranchPick();
  const key = path && !skip ? `${path}?${query(params)}|${path.startsWith("/public/") ? "" : branch}` : null;
  const [s, setS] = useState(() => { const d = key ? fromPage(path, params) ?? shown(path, key) : undefined; return { key: d === undefined ? null : key, path, data: d, error: null, loading: !!key && d === undefined }; });
  const running = useRef(null);
  const run = useCallback(async (fresh = true) => {
    if (!key) return undefined;
    const had = fresh ? undefined : shown(path, key);
    if (had !== undefined) { running.current?.abort(); setS({ key, path, data: had, error: null, loading: false }); return had; }
    running.current?.abort();
    const mine = new AbortController();
    running.current = mine;
    // another record: nothing of the old one stays; the same list with other filters: the old rows stay until the new ones are here
    setS((x) => (x.path === path ? { ...x, loading: true } : { key: null, path, data: undefined, error: null, loading: true }));
    try {
      const data = await get(path, params, { signal: mine.signal });
      remember(path, key, data);
      if (!mine.signal.aborted) setS({ key, path, data, error: null, loading: false });
      return data;
    } catch (error) {
      if (!mine.signal.aborted) setS((x) => ({ ...x, key, error, loading: false }));
      return undefined;
    }
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const done = useRef(s.key);
  useEffect(() => {
    if (!key || done.current === key) { done.current = null; return undefined; }
    run(false);
    return () => running.current?.abort();
  }, [key, run]);
  const set = useCallback((change) => setS((x) => ({ ...x, data: typeof change === "function" ? change(x.data) : change })), []);
  const other = s.path !== path;
  return { data: other ? undefined : s.data, error: other ? null : s.error, loading: s.loading || (!!key && s.key !== key), stale: !!key && s.key !== key && s.data !== undefined, reload: run, set };
}

/** A list the server sends page by page: {items, total, page, limit, ...}. `filters` may hold `page`. */
export function usePaged(path, filters, options) {
  const g = useGet(path, filters, options);
  const d = g.data || {};
  const pages = Math.max(1, Math.ceil((d.total || 0) / (d.limit || 50)));
  const patchRow = useCallback((id, change) => g.set((x) => x && { ...x, items: x.items.map((r) => (r.id === id ? { ...r, ...change } : r)) }), [g.set]); // eslint-disable-line react-hooks/exhaustive-deps
  return { ...g, rows: d.items || [], total: d.total || 0, page: d.page || 1, pages, extra: d, patchRow };
}

/** Filters kept in the address, so a link opens the list as it was and the back button works.
 *  set({key: null}) goes back to where the list starts; "" means every one of them, also when the list starts narrower. */
export function useFilters(defaults) {
  const [params, setParams] = useSearchParams();
  const text = params.toString();
  const values = useMemo(() => {
    const out = { ...defaults };
    new URLSearchParams(text).forEach((v, k) => { out[k] = v; });
    return out;
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = useCallback((change) => setParams((old) => {
    const next = new URLSearchParams(old);
    if (!("page" in change)) next.delete("page");
    Object.entries(change).forEach(([k, v]) => { if (v == null || v === false || v === (defaults[k] ?? "")) next.delete(k); else next.set(k, String(v)); });
    return next;
  }, { replace: true, preventScrollReset: true }), [setParams]); // eslint-disable-line react-hooks/exhaustive-deps
  return [values, set];
}

/** A list page: its filters live in the address. `ui` names address keys that are not sent to the server (an open window).
 *  `every`: the values that show all of them, where the list starts narrower. A search that finds nothing offers to look there. */
export function useListPage(path, defaults, { fixed, ui = [], skip, every = {} } = {}) {
  const [f, set] = useFilters(defaults);
  const sent = Object.keys(defaults).filter((k) => !ui.includes(k));
  const list = usePaged(path, { ...Object.fromEntries(["page", ...sent].map((k) => [k, f[k]])), ...fixed }, { skip });
  const wide = Object.fromEntries(sent.filter((k) => !["q", "sort"].includes(k) && (k in every || !defaults[k])).map((k) => [k, every[k] ?? ""]));
  const widen = f.q && Object.entries(wide).some(([k, v]) => f[k] !== v) ? () => set(wide) : null;
  return { f, set, list: { ...list, setPage: (page) => set({ page }), q: f.q, widen } };
}
/** The same inside a record or a window, where the page number is nobody else's business. */
export function useSubList(path, params, options) {
  const [page, setPage] = useState(1);
  const key = query(params);
  useEffect(() => setPage(1), [key]);
  return { ...usePaged(path, { ...params, page }, options), setPage };
}

export function useDebounced(value, ms = 300) {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

// ---------- Lists many screens need (branches, staff, towns): asked for once, kept for a few minutes ----------
const kept = new Map();
export function shared(path, minutes = 5) {
  const hit = kept.get(path);
  if (hit && Date.now() - hit.at < minutes * 60e3) return hit.p;
  const ready = fromPage(path);
  const p = ready === undefined ? get(path) : Promise.resolve(ready);
  const entry = { at: Date.now(), p, value: ready };
  p.then((v) => { entry.value = v; }, () => { if (kept.get(path) === entry) kept.delete(path); });
  kept.set(path, entry);
  return p;
}
export const forget = (prefix = "") => [kept, seen].forEach((all) => [...all.keys()].forEach((k) => { if (k.startsWith(prefix)) all.delete(k); }));
export function useShared(path, fallback) {
  const [v, setV] = useState(() => { if (!path) return fallback; shared(path).catch(() => {}); return kept.get(path)?.value ?? fallback; });
  useEffect(() => {
    let on = true;
    if (path) shared(path).then((d) => on && setV(d), () => {});
    return () => { on = false; };
  }, [path]);
  return v;
}

export function useMedia(q) {
  const read = () => (typeof window !== "undefined" && window.matchMedia ? window.matchMedia(q).matches : false);
  const [m, setM] = useState(read);
  useEffect(() => {
    if (!window.matchMedia) return undefined;
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    mq.addEventListener ? mq.addEventListener("change", on) : mq.addListener(on);
    return () => (mq.removeEventListener ? mq.removeEventListener("change", on) : mq.removeListener(on));
  }, [q]);
  return m;
}
