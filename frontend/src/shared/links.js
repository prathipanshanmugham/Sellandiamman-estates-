// Links to phones, WhatsApp, maps, shared pages and photos.
import { BACKEND } from "./api";
import { IS_DEMO, SITE_URL } from "./base";

/** Digits with the country code: a ten-digit number is Indian. */
const wa = (n) => { const d = String(n || "").replace(/\D/g, "").replace(/^0+/, ""); return d.length === 10 ? `91${d}` : d; };
export const waLink = (number, text = "") => { const d = wa(number); return d ? `https://wa.me/${d}${text ? `?text=${encodeURIComponent(text)}` : ""}` : null; };
export const waShare = (text) => `https://wa.me/?text=${encodeURIComponent(text)}`;
export const telLink = (phone) => `tel:${(phone || "").replace(/[^\d+]/g, "")}`;
export const mapsUrl = (lat, lng, q) => `https://www.google.com/maps/search/?api=1&query=${lat && lng ? `${lat},${lng}` : encodeURIComponent(q || "")}`;

// Links shared on WhatsApp go through /s/..., so the chat shows the photo, price and title.
export const shareUrl = (kind, id) => (IS_DEMO ? `${SITE_URL}/${kind === "p" ? "properties" : "insights"}/${id}` : `${SITE_URL}/s/${kind}/${id}`);

// Web-address form of a town or locality, the same as the server's
export const slugify = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
export const placeUrl = (city, locality) => `/properties-in/${slugify(city)}${locality ? `/${slugify(locality)}` : ""}`;

// Static files from /public. PUBLIC_URL is "" on the live site and "." in the hosted preview.
export const asset = (p) => (p && p.startsWith("/") ? `${process.env.PUBLIC_URL || ""}${p}` : p);
let resolver = null; // the preview keeps uploaded photos inside the page
export const setPhotoResolver = (fn) => { resolver = fn; };
const MEDIA = "/api/public/media/";
/** Address of a photo, no wider than needed (480, 960 or 1600 px). */
export function photo(url, width) {
  if (!url) return asset("/images/placeholder.svg");
  const ready = resolver?.(url);
  if (ready) return ready;
  if (url.startsWith(MEDIA) && width) return `${BACKEND}${url.split("?")[0]}?w=${width}`;
  return url.startsWith("/api/") ? `${BACKEND}${url}` : asset(url);
}
/** For <img>: the phone picks the size it needs. */
export const photoSet = (url, sizes = "100vw", width = 960) => ({
  src: photo(url, width),
  ...(url?.startsWith(MEDIA) && !resolver ? { srcSet: [480, 960, 1600].map((w) => `${photo(url, w)} ${w}w`).join(", "), sizes } : {}),
});

export async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch {
    try {
      const t = document.createElement("textarea");
      t.value = text; t.style.position = "fixed"; t.style.opacity = "0";
      document.body.appendChild(t); t.select();
      const ok = document.execCommand("copy");
      t.remove();
      return ok;
    } catch { return false; }
  }
}
/** Copies something that comes from the server first. Safari only allows copying during the tap, so it is given a promise. */
export async function copyLater(load) {
  const coming = load();
  try {
    await navigator.clipboard.write([new ClipboardItem({ "text/plain": coming.then((t) => new Blob([t], { type: "text/plain" })) })]);
    return true;
  } catch { return copyText(await coming); }
}
