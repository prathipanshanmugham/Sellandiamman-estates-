// Where something is: town, locality and PIN code, and a pin on the map (from the phone's own location, or by tapping).
import { useEffect, useMemo, useRef, useState } from "react";
import { Crosshair, X } from "lucide-react";
import { num } from "./format";

const KONGU = { lat: 11.36, lng: 77.68, zoom: 9 };
const round = (n) => +n.toFixed(6);
export const NO_PIN = { lat: null, lng: null, accuracy_m: null, source: null };

/** value: {lat, lng, accuracy_m, source}. onChange gets only what changed. centre: where to open while there is no pin. */
export function PinMap({ value = {}, onChange, centre, testid = "pin-map", hint = "Tap the map where the property is, or use your phone's location while you are there." }) {
  const { lat, lng, accuracy_m: accuracy } = value;
  const [ready, setReady] = useState(false);
  const [gps, setGps] = useState({ busy: false, said: "" });
  const box = useRef(null);
  const lib = useRef(null);
  const map = useRef(null);
  const drawn = useRef({});
  const change = useRef(onChange);
  change.current = onChange;

  useEffect(() => {
    let gone = false;
    import("./leaflet").then((m) => {
      if (gone || !box.current) return;
      const start = lat ? { lat, lng, zoom: 16 } : centre?.lat ? { zoom: 13, ...centre } : KONGU;
      lib.current = m.default;
      map.current = m.newMap(box.current, start);
      map.current.on("click", (e) => change.current({ lat: round(e.latlng.lat), lng: round(e.latlng.lng), accuracy_m: null, source: "map_pin" }));
      setReady(true);
    }, () => setGps({ busy: false, said: "The map could not be loaded. Check your connection." }));
    return () => { gone = true; map.current?.remove(); map.current = null; drawn.current = {}; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const m = map.current;
    const L = lib.current;
    if (!ready || !m) return;
    drawn.current.circle?.remove();
    drawn.current.circle = null;
    if (!lat || !lng) { drawn.current.pin?.remove(); drawn.current.pin = null; return; }
    const at = [lat, lng];
    if (drawn.current.pin) drawn.current.pin.setLatLng(at);
    else {
      const pin = L.marker(at, { draggable: true, title: "Drag to the exact spot", icon: L.divIcon({ className: "", html: '<div class="geo-pin"></div>', iconSize: [22, 22], iconAnchor: [11, 22] }) }).addTo(m);
      pin.on("dragend", () => { const p = pin.getLatLng(); change.current({ lat: round(p.lat), lng: round(p.lng), accuracy_m: null, source: "map_pin" }); });
      drawn.current.pin = pin;
    }
    if (accuracy) drawn.current.circle = L.circle(at, { radius: accuracy, color: "#0f172a", weight: 1, fillOpacity: 0.08 }).addTo(m);
    if (!m.getBounds().contains(at)) m.setView(at, Math.max(m.getZoom(), 16));
  }, [lat, lng, accuracy, ready]);

  useEffect(() => { if (ready && centre?.lat && !lat) map.current?.setView([centre.lat, centre.lng], centre.zoom || 13); }, [centre?.lat, centre?.lng, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  const here = () => {
    if (!navigator.geolocation) { setGps({ busy: false, said: "This browser cannot share its location. Tap the map instead." }); return; }
    setGps({ busy: true, said: "Looking for you. Stand near the property and allow the location." });
    navigator.geolocation.getCurrentPosition(({ coords: c }) => {
      change.current({ lat: round(c.latitude), lng: round(c.longitude), accuracy_m: Math.round(c.accuracy), source: "gps" });
      map.current?.setView([c.latitude, c.longitude], 17);
      setGps({ busy: false, said: `Found, within about ${num(Math.round(c.accuracy))} m. Drag the pin if it is not exactly right.` });
    }, (e) => setGps({ busy: false, said: e.code === 1 ? "The browser did not allow it. Allow the location for this site, or tap the map." : "Your location was not found. Tap the map instead." }), { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
  };
  return (
    <div data-testid={testid}>
      <div className="mb-2 flex flex-wrap gap-2">
        <button type="button" className="btn-line btn-sm" onClick={here} disabled={gps.busy} data-testid={`${testid}-gps`}><Crosshair size={14} />{gps.busy ? "Looking…" : "Use my location"}</button>
        {lat && <button type="button" className="btn-line btn-sm" onClick={() => { setGps({ busy: false, said: "" }); change.current(NO_PIN); }} data-testid={`${testid}-clear`}>Remove the pin</button>}
      </div>
      <div ref={box} className="h-60 w-full rounded-sm border border-slate-300 bg-slate-100 sm:h-72" aria-label="Map" />
      <p className="hint" aria-live="polite" data-testid={`${testid}-status`}>{gps.said || (lat ? `Pin at ${Number(lat).toFixed(5)}, ${Number(lng).toFixed(5)}${value.source === "gps" ? `, from the phone${accuracy ? ` (within ${num(accuracy)} m)` : ""}` : ""}` : hint)}</p>
    </div>
  );
}

/** Town, locality, PIN code and the pin. onChange gets only what changed, so nothing else in a form is touched. */
export function PlacePicker({ value = {}, onChange, towns = [], newTown = true, testid = "location-picker" }) {
  const v = value;
  const town = towns.find((t) => t.name.toLowerCase() === (v.city || "").toLowerCase());
  const [typing, setTyping] = useState(false);
  const free = typing || (!!v.city && !town && towns.length > 0) || !towns.length;
  const areas = useMemo(() => (town?.localities || []).filter((l) => l.active !== false).map((l) => l.name), [town]);
  return (
    <div className="space-y-4" data-testid={testid}>
      <div className="grid gap-x-4 gap-y-3.5 sm:grid-cols-3">
        <div><label className="lbl" htmlFor={`${testid}-town`}>Town *</label>
          {free ? <div className="flex gap-1"><input id={`${testid}-town`} className="inp" required value={v.city || ""} onChange={(e) => onChange({ city: e.target.value })} placeholder="Name of the town" data-testid={`${testid}-town-text`} />{towns.length > 0 && <button type="button" className="btn-line btn-sm" onClick={() => { setTyping(false); onChange({ city: "", locality: "" }); }} aria-label="Choose from the list"><X size={14} /></button>}</div>
            : <select id={`${testid}-town`} className="inp" required value={town?.name || ""} onChange={(e) => { const other = e.target.value === "+"; setTyping(other); onChange({ city: other ? "" : e.target.value, locality: "" }); }} data-testid={`${testid}-town`}><option value="" disabled>Choose…</option>{towns.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}{newTown && <option value="+">Another town…</option>}</select>}
        </div>
        <div><label className="lbl" htmlFor={`${testid}-loc`}>Locality or village *</label><input id={`${testid}-loc`} className="inp" required list={`${testid}-areas`} value={v.locality || ""} onChange={(e) => onChange({ locality: e.target.value })} placeholder={areas[0] ? `${areas[0]}, or another` : "Area, street or village"} data-testid={`${testid}-locality`} /><datalist id={`${testid}-areas`}>{areas.map((l) => <option key={l} value={l} />)}</datalist></div>
        <div><label className="lbl" htmlFor={`${testid}-pin`}>PIN code</label><input id={`${testid}-pin`} className="inp" maxLength={6} inputMode="numeric" pattern="\d{6}" title="Six digits" value={v.pincode || ""} onChange={(e) => onChange({ pincode: e.target.value.replace(/\D/g, "") })} data-testid={`${testid}-pincode`} /></div>
      </div>
      <PinMap value={v} onChange={onChange} centre={town} testid={testid} />
    </div>
  );
}
