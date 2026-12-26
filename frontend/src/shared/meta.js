// Title, description, canonical address, social cards and structured data of the page that is open.
import { useEffect } from "react";
import { SITE_URL } from "./base";

const NAME = "Sellandiamman Estates";
function tag(kind, key, value) {
  let m = document.head.querySelector(`meta[${kind}="${key}"]`);
  if (!m) { m = document.createElement("meta"); m.setAttribute(kind, key); document.head.appendChild(m); }
  m.setAttribute("content", value || "");
}

export function useMeta({ title, description, image, path, jsonLd, noindex } = {}) {
  const ld = jsonLd ? JSON.stringify(jsonLd) : "";
  useEffect(() => {
    const full = title ? `${title} | ${NAME}` : `${NAME} · Property services in Perundurai, Erode, Sathyamangalam, Kadambur & Namakkal`;
    document.title = full;
    if (description) { tag("name", "description", description); tag("property", "og:description", description); }
    const url = `${SITE_URL}${path ?? window.location.pathname}`;
    tag("property", "og:title", full);
    tag("property", "og:url", url);
    if (image) tag("property", "og:image", image.startsWith("http") ? image : `${SITE_URL}${image}`);
    tag("name", "robots", noindex ? "noindex" : "index,follow");
    let c = document.head.querySelector('link[rel="canonical"]');
    if (!c) { c = document.createElement("link"); c.rel = "canonical"; document.head.appendChild(c); }
    c.href = url;
    // the server puts this page's structured data into the first HTML; the app replaces it only with its own
    let s = document.getElementById("page-jsonld");
    if (ld) {
      document.getElementById("ssr-jsonld")?.remove();
      if (!s) { s = document.createElement("script"); s.type = "application/ld+json"; s.id = "page-jsonld"; document.head.appendChild(s); }
      s.textContent = ld;
    } else s?.remove();
  }, [title, description, image, path, ld, noindex]);
}
