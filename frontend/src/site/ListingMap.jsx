// Listings (or branches) on a map, each with its price. The place is approximate: exact addresses are given on enquiry.
import { useEffect, useRef, useState } from "react";
import { priceLabel } from "../shared/format";

const KONGU = { lat: 11.36, lng: 77.68, zoom: 9 };
const text = (p) => (p.pin || (p.price && !p.price_on_request ? priceLabel(p).replace(" a month", "/mo").replace(" a night", "/night") : "Ask"));

/** items: listings, or {listing_id, title, public_lat, public_lng, pin}. onChoose(item) when a pin is tapped. */
export default function ListingMap({ items, chosen, onChoose, centre, className = "h-[26rem]", testid = "property-map" }) {
  const box = useRef(null);
  const map = useRef(null);
  const lib = useRef(null);
  const pins = useRef([]);
  const choose = useRef(onChoose);
  choose.current = onChoose;
  const [ready, setReady] = useState(false);
  const [fault, setFault] = useState("");
  useEffect(() => {
    let gone = false;
    import("../shared/leaflet").then((m) => {
      if (gone || !box.current) return;
      lib.current = m.default;
      map.current = m.newMap(box.current, centre?.lat ? { zoom: 12, ...centre } : KONGU);
      let bad = 0;
      map.current.on("layeradd", (e) => e.layer.on?.("tileerror", () => { bad += 1; if (bad === 4) setFault("The map picture could not be loaded. The pins are still in the right places."); }));
      map.current.eachLayer((l) => l.on?.("tileerror", () => { bad += 1; if (bad === 4) setFault("The map picture could not be loaded. The pins are still in the right places."); }));
      setReady(true);
    }, () => setFault("The map could not be loaded. Check your connection."));
    return () => { gone = true; map.current?.remove(); map.current = null; pins.current = []; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // new pins, and the map moves to them only when the listings change, never when one is tapped
  useEffect(() => {
    const L = lib.current;
    const m = map.current;
    if (!ready || !m) return;
    pins.current.forEach((x) => x.marker.remove());
    pins.current = items.filter((p) => p.public_lat && p.public_lng).map((p) => {
      const el = document.createElement("div");
      el.className = "map-pin"; el.textContent = text(p); el.dataset.testid = `map-pin-${p.listing_id}`;
      const marker = L.marker([p.public_lat, p.public_lng], { icon: L.divIcon({ className: "", html: el, iconSize: null }), title: p.title, alt: p.title }).on("click", () => choose.current?.(p)).addTo(m);
      return { id: p.listing_id, el, marker };
    });
    const at = pins.current.map((x) => x.marker.getLatLng());
    if (at.length > 1) m.fitBounds(L.latLngBounds(at).pad(0.2), { maxZoom: 14 });
    else if (at.length) m.setView(at[0], 13);
  }, [items, ready]);
  useEffect(() => { pins.current.forEach((x) => { const on = x.id === chosen; x.el.classList.toggle("on", on); x.marker.setZIndexOffset(on ? 1000 : 0); }); }, [chosen, items, ready]);
  return (
    <div>
      <div ref={box} className={`w-full border border-slate-200 bg-slate-100 ${className}`} role="region" aria-label="Map" data-testid={testid} />
      {fault && <p className="hint">{fault}</p>}
    </div>
  );
}
