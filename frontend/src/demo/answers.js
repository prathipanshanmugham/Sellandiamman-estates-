// The preview's server. It answers from recordings of the real one (see demo/export.py), so what it shows is what the app
// shows. Searching and turning pages work on the recorded lists; nothing is saved or sent.
import { query } from "../shared/api";
import { addDays, daysBetween } from "../shared/format";

const books = new Map(); // one file of recordings for each person, and for each branch they may pick
export function book(name) {
  if (!books.has(name)) books.set(name, fetch(`data/${name}.json`).then((r) => (r.ok ? r.json() : {})).catch(() => { books.delete(name); return {}; }));
  return books.get(name);
}
let who = null;
export const person = () => who;

const PASSWORD = "Demo@12345";
const ok = (data) => ({ status: 200, data });
const no = (status, detail) => ({ status, data: { detail } });
const NOT_SAVED = "This is a preview with sample data, so nothing is saved or sent. On your live site it works.";

/** A search, a filter or a later page, worked out from the whole recorded list. */
function sift(all, { page = 1, limit = 50, q, sort, ...wanted }) { // eslint-disable-line no-unused-vars -- recorded in the usual order
  const words = String(q || "").toLowerCase().split(/\s+/).filter(Boolean);
  const text = (r) => JSON.stringify(Object.values(r)).toLowerCase();
  let rows = all.items.filter((r) => { const t = words.length ? text(r) : ""; return words.every((w) => t.includes(w)); });
  Object.entries(wanted).forEach(([k, v]) => { if (v != null && v !== "" && rows.some((r) => k in r)) rows = rows.filter((r) => String(r[k] ?? "") === String(v)); });
  return { ...all, items: rows.slice((page - 1) * limit, page * limit), total: rows.length, page: Number(page), limit: Number(limit) };
}

// ---------- The website's search and the price of a stay ----------
const SQFT = { "sq.ft": 1, cents: 435.6, acres: 43560, grounds: 2400, "sq.m": 10.764 };
function homes(all, f) {
  const size = (p) => (p.built_area || p.plot_area || 0) * (SQFT[p.area_unit] || 1);
  const price = (p) => (p.price_on_request ? 0 : (p.price || 0) * ({ per_sqft: size(p), per_acre: p.plot_area, per_cent: p.plot_area }[p.price_unit] || 1));
  const one = (list, v) => !list || String(list).split(",").includes(v);
  const words = (f.q || "").toLowerCase().split(/\s+/).filter(Boolean);
  const rows = all.items.filter((p) => one(f.transaction, p.transaction) && one(f.category, p.category) && one(f.ids, p.listing_id) && (!f.city || p.city.toLowerCase() === f.city.toLowerCase())
    && (!f.locality || p.locality.toLowerCase().includes(f.locality.toLowerCase())) && (!f.pincode || p.pincode === f.pincode) && (!price(p) || (price(p) >= (f.min_price || 0) && price(p) <= (f.max_price || Infinity)))
    && (p.bedrooms || 0) >= (f.bedrooms || 0) && (p.bathrooms || 0) >= (f.bathrooms || 0) && size(p) >= (f.min_area || 0) && (!f.max_area || (size(p) && size(p) <= f.max_area)) && (!f.furnishing || p.furnishing === f.furnishing)
    && (!f.feature || p.amenities.includes(f.feature)) && (!f.featured || p.featured) && words.every((w) => `${p.title} ${p.locality} ${p.city} ${p.listing_id} ${p.category}`.toLowerCase().includes(w)));
  const by = { price_asc: (a, b) => (price(a) || Infinity) - (price(b) || Infinity), price_desc: (a, b) => price(b) - price(a), area_desc: (a, b) => size(b) - size(a) }[f.sort];
  if (by) rows.sort(by);
  const [page, limit] = [Number(f.page || 1), Number(f.limit || 12)];
  return { items: rows.slice((page - 1) * limit, page * limit), total: rows.length, page, limit };
}
function stay(a, { check_in, check_out }) {
  const nights = daysBetween(check_in, check_out);
  let room = 0;
  for (let i = 0; i < nights; i += 1) { const day = new Date(`${addDays(check_in, i)}T00:00:00Z`).getUTCDay(); room += (day === 5 || day === 6) && a.weekend_rate ? a.weekend_rate : a.base_rate; }
  return { available: true, nights, room, discount: 0, discount_pct: 0, extra_guests: 0, cleaning_fee: a.cleaning_fee || 0, total: room + (a.cleaning_fee || 0) };
}

async function read(path, params, branch) {
  const q = query(params);
  const key = q ? `${path}?${q}` : path;
  const site = await book("site");
  if (path === "/public/properties") return ok(homes(site[`${path}?all`], params || {}));
  if (path.endsWith("/quote")) return ok(stay(site[path.replace("/quote", "/availability")], params));
  if (path === "/auth/session" && !who) return ok({ user: null });
  const mine = path.startsWith("/public/") ? [site] : who ? await Promise.all([branch && `${who}@${branch}`, who].filter(Boolean).map(book)) : [];
  const exact = mine.find((b) => key in b);
  if (exact) return ok(exact[key]);
  const list = mine.find((b) => `${path}?all` in b);
  if (list) return ok(sift(list[`${path}?all`], params || {}));
  return who || path.startsWith("/public/") ? no(404, "This page is not part of the preview.") : no(401, "Please sign in");
}

async function send(path, body) {
  if (path === "/auth/login") {
    const name = String(body.email || "").trim().toLowerCase().replace(/@demo\.sellandiamman\.test$/, "");
    const theirs = /^[a-z.]+$/.test(name) ? await book(name) : {};
    if (body.password !== PASSWORD || !theirs["/auth/session"]) return no(401, `In this preview the password of every sample person is ${PASSWORD}`);
    who = name;
    return ok(theirs["/auth/session"].user);
  }
  if (path === "/auth/logout") { who = null; return ok({ ok: true }); }
  if (path.startsWith("/notifications/")) return ok({ ok: true });
  if (path === "/vault/unlock") return body.password === PASSWORD ? ok({ until: Date.now() / 1000 + 900 }) : no(401, `In this preview the password is ${PASSWORD}`);
  if (path === "/vault/lock") return ok({ ok: true });
  const theirs = who ? await book(who) : {};
  const secret = /^\/vault\/items\/([^/]+)\/(reveal|code)$/.exec(path);
  if (secret?.[2] === "code") return ok({ code: String(Math.floor(1e5 + Math.random() * 9e5)), seconds_left: 30 - (Math.floor(Date.now() / 1000) % 30) });
  if (secret) return theirs[`secret|${secret[1]}|${body.field}`] ? ok(theirs[`secret|${secret[1]}|${body.field}`]) : no(403, "Your role may not see this one");
  if (path === "/agreements/preview") { const page = theirs[`preview|${body.template}|${body.entity_id || ""}`]; if (page) return ok(page); }
  return no(400, NOT_SAVED);
}

export async function answer(method, path, { params, body, headers }) {
  await new Promise((r) => { setTimeout(r, 40); });
  const r = method === "GET" ? await read(path, params, headers?.["X-Branch"]) : await send(path, body instanceof FormData ? {} : body || {});
  return { status: r.status, data: structuredClone(r.data) }; // a page may change what it gets
}

/** The recorded paper or list for a file address, or one of the same kind. */
export async function paper(path) {
  const files = await book("files");
  if (files[path]) return files[path];
  const kind = (p) => p.replace(/\/[^/]*\d[^/]*/g, "/*");
  const like = Object.keys(files).find((p) => kind(p) === kind(path));
  return like ? { ...files[like], note: "An example of the same kind: this one was not recorded for the preview." } : { note: "The live site makes this file. It was not recorded for the preview." };
}
