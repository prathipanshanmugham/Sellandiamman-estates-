// The few things everything else needs: is this the preview, and storage that never throws.
export const IS_DEMO = process.env.REACT_APP_DEMO === "true";
export const SITE_URL = (process.env.REACT_APP_SITE_URL || (typeof window !== "undefined" ? window.location.origin : "")).replace(/\/$/, "");

function safe(area) {
  return {
    get(k, fallback) { try { const v = area().getItem(k); return v == null ? fallback : JSON.parse(v); } catch { return fallback; } },
    set(k, v) { try { area().setItem(k, JSON.stringify(v)); } catch { /* blocked, or a private window */ } },
    drop(k) { try { area().removeItem(k); } catch { /* the same */ } },
  };
}
export const store = safe(() => localStorage);
export const visitStore = safe(() => sessionStorage); // until the tab is closed
