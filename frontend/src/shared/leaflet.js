// The map library, loaded only when a map is on the page.
import "leaflet/dist/leaflet.css";
import L from "leaflet";

const TILES = process.env.REACT_APP_MAP_TILES || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const CREDIT = process.env.REACT_APP_MAP_ATTRIBUTION || "&copy; OpenStreetMap contributors";

export default L;
export function newMap(el, { lat, lng, zoom }, options) {
  const m = L.map(el, { scrollWheelZoom: false, ...options }).setView([lat, lng], zoom);
  L.tileLayer(TILES, { maxZoom: 19, attribution: CREDIT }).addTo(m);
  return m;
}
