// Talking to the server. Every call returns the reply itself, or throws an ApiError with a message people can read.
import { useSyncExternalStore } from "react";
import { IS_DEMO, store } from "./base";
import { label } from "./format";

export const BACKEND = (process.env.REACT_APP_BACKEND_URL || "").replace(/\/$/, "");
export const API = `${BACKEND}/api`;
const SLOW = 30e3; // reading
const SLOWER = 90e3; // saving; uploads have no limit

export class ApiError extends Error {
  constructor(status, data) {
    super(readable(status, data?.detail));
    this.status = status; // 0 = the server could not be reached
    this.detail = data?.detail;
    this.existing = data?.existing; // a record that is already there: {kind, id}
  }
}

function readable(status, d) {
  if (!status) return "Could not reach the server. Check your connection and try again.";
  if (typeof d === "string") return { mfa_setup_required: "Set up 2-step sign-in to continue.", vault_locked: "The passwords are locked. Unlock them first." }[d] || d;
  if (Array.isArray(d)) return d.map((x) => `${label((x?.loc || []).slice(-1)[0])}: ${String(x?.msg || "not valid").replace(/^Value error, /, "")}`).join(". ");
  if (d?.msg) return d.msg;
  if (status === 413) return "That file is too large.";
  if (status === 429) return "Too many requests. Please wait a minute and try again.";
  if (status === 502 || status === 503 || status === 504) return "The server is restarting. Please try again in a minute.";
  return "Something went wrong. Please try again.";
}

export const query = (params) => {
  const p = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => { if (v != null && v !== "" && v !== false) p.set(k, Array.isArray(v) ? v.join(",") : String(v)); });
  p.sort();
  return p.toString();
};

// ---------- Branch picked in the staff app ----------
// Lists, totals and reports narrow to it; a single record always opens. Empty = all the person's branches.
let pick = store.get("se_branch", "");
const watchers = new Set();
export const branchPick = {
  get: () => pick,
  set(v) { pick = v || ""; store.set("se_branch", pick); watchers.forEach((w) => w()); },
};
export const useBranchPick = () => useSyncExternalStore((cb) => { watchers.add(cb); return () => watchers.delete(cb); }, () => pick, () => pick);

// ---------- Requests ----------
// The hosted preview answers from sample data inside the page: it swaps this function.
let transport = async (method, path, { params, body, headers, signal }) => {
  const q = query(params);
  const form = body instanceof FormData;
  const r = await fetch(`${API}${path}${q ? `?${q}` : ""}`, {
    method, signal, credentials: BACKEND ? "include" : "same-origin",
    headers: { ...(body !== undefined && !form ? { "Content-Type": "application/json" } : {}), ...headers },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  const json = (r.headers.get("content-type") || "").includes("json");
  return { status: r.status, data: json ? await r.json().catch(() => null) : await r.text() };
};
export const setTransport = (fn) => { transport = fn; };

const events = { expired: () => {}, mfa: () => {} };
export const onSession = (handlers) => Object.assign(events, handlers);

function check({ status, data }, path) {
  if (status >= 200 && status < 300) return data;
  const err = new ApiError(status, typeof data === "object" ? data : null);
  if (status === 401 && !/^\/(auth|public)\//.test(path)) events.expired();
  if (status === 403 && err.detail === "mfa_setup_required") events.mfa();
  throw err;
}

const headers = (once) => ({ ...(pick ? { "X-Branch": pick } : {}), ...(once ? { "X-Once": once } : {}) });

async function request(method, path, { params, body, once, signal, limit } = {}) {
  const stop = new AbortController();
  const cancel = () => stop.abort();
  if (signal?.aborted) cancel();
  signal?.addEventListener("abort", cancel);
  const timer = setTimeout(cancel, limit || (method === "GET" ? SLOW : SLOWER));
  let reply;
  try {
    reply = await transport(method, path, { params, body, headers: headers(once), signal: stop.signal });
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (signal?.aborted) throw e; // the page asked for something else meanwhile
    throw new ApiError(0);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", cancel);
  }
  return check(reply, path);
}

export const get = (path, params, options) => request("GET", path, { params, ...options });
export const post = (path, body = {}, options) => request("POST", path, { body, ...options });
export const put = (path, body = {}, options) => request("PUT", path, { body, ...options });
export const patch = (path, body = {}, options) => request("PATCH", path, { body, ...options });
export const del = (path, options) => request("DELETE", path, { ...options });

const BIG = 1.2e6; // bytes
const SIDE = 2560; // pixels
/** Phone photos are often 5 to 12 MB. They are made smaller before they are sent: the same to the eye, and many times faster. */
async function shrink(file) {
  const kind = file instanceof File ? file.type || "" : "";
  const heic = /hei[cf]$/.test(kind);
  if (!heic && !(/^image\/(jpeg|png|webp)$/.test(kind) && file.size > BIG)) return file;
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const k = Math.min(1, SIDE / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * k); c.height = Math.round(img.naturalHeight * k);
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(img, 0, 0, c.width, c.height);
    const blob = await new Promise((done) => { c.toBlob(done, "image/jpeg", 0.86); });
    return blob && (heic || blob.size < file.size) ? new File([blob], `${file.name.replace(/\.\w+$/, "")}.jpg`, { type: "image/jpeg" }) : file;
  } catch { return file; } finally { URL.revokeObjectURL(url); }
}

/** Sends files, however long it takes. fields: {file, files: [..], ...text}; onProgress gets 0..1. */
export async function upload(path, fields, { onProgress, once } = {}) {
  const form = new FormData();
  for (const [k, v] of Object.entries(fields)) {
    if (v == null || v === "") continue;
    for (const x of Array.isArray(v) ? v : [v]) form.append(k, await shrink(x)); // eslint-disable-line no-await-in-loop -- one photo at a time, phones have little memory
  }
  if (IS_DEMO) return check(await transport("POST", path, { body: form, headers: headers(once) }), path);
  const reply = await new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", `${API}${path}`);
    x.withCredentials = true;
    Object.entries(headers(once)).forEach(([k, v]) => x.setRequestHeader(k, v));
    if (onProgress) x.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    x.onload = () => { let data = null; try { data = JSON.parse(x.responseText); } catch { /* not JSON */ } resolve({ status: x.status, data }); };
    x.onerror = () => reject(new ApiError(0));
    x.send(form);
  });
  return check(reply, path);
}

export const uid = () => (typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`);
export const errMsg = (e) => (e instanceof ApiError ? e.message : e?.message && !/^\w+Error/.test(e.name || "") ? e.message : "Something went wrong. Please try again.");

// ---------- Files (PDF, CSV, documents) ----------
// The live site opens them in a new tab; the preview shows them inside the page.
let viewer = null;
export const setFileViewer = (fn) => { viewer = fn; };

export function openFile(path, params, name) {
  if (viewer) return viewer(path, params, name);
  const q = query({ ...params, _branch: pick }); // a new tab sends no headers, so the picked branch goes with the address
  return window.open(`${API}${path}${q ? `?${q}` : ""}`, "_blank", "noopener");
}

/** For files whose link comes from the server first. The tab opens at once, because phones block one that opens later. */
export async function openDocument(linkPath, name) {
  if (viewer) return viewer(linkPath, null, name);
  const tab = window.open("", "_blank");
  try {
    const { url } = await post(linkPath);
    const href = `${BACKEND}${url}`;
    if (tab) { tab.opener = null; tab.location.replace(href); } else window.location.assign(href);
    return tab;
  } catch (e) { tab?.close(); throw e; }
}
