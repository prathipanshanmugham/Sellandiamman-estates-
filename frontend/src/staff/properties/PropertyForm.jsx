// Adding or changing a property: one page in parts, with a question before anything typed is lost.
import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Plus, X } from "lucide-react";
import { patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { clean, Fields, FormError, staffFor, useForm } from "../../shared/form";
import { options } from "../../shared/format";
import { useUnsaved } from "../../shared/guard";
import { useGet, useShared } from "../../shared/load";
import { PlacePicker } from "../../shared/place";
import { useAuth } from "../../shared/session";
import { Load, PageHeader, Section } from "../../shared/view";
import { AREA_UNIT, CATEGORY, isHome, isLand, isWork, KIND, PRICE_UNIT, SERVICE, USUAL_UNIT } from "./choices";

const COMMON = ["Car parking", "Bore well", "Corporation water", "Lift", "Power backup", "CCTV", "Compound wall", "Garden", "Modular kitchen", "Air conditioning", "Wi-Fi", "Solar water heater", "Near bus stand", "Near school"];
const PLACE = ["city", "locality", "pincode"];
const PIN = ["lat", "lng", "accuracy_m", "source"];

function Amenities({ value, onChange }) {
  const [text, setText] = useState("");
  const has = (a) => value.some((x) => x.toLowerCase() === a.toLowerCase());
  const add = () => { const more = text.split(",").map((x) => x.trim()).filter((x) => x && !has(x)); if (more.length) onChange([...value, ...more]); setText(""); };
  return (
    <div><p className="lbl">What it has</p>
      <div className="flex flex-wrap gap-2">{value.map((a) => <button key={a} type="button" className="chip chip-on" onClick={() => onChange(value.filter((x) => x !== a))} aria-label={`Remove ${a}`}>{a}<X size={13} /></button>)}{COMMON.filter((a) => !has(a)).map((a) => <button key={a} type="button" className="chip" onClick={() => onChange([...value, a])}><Plus size={13} />{a}</button>)}</div>
      <div className="mt-2 flex max-w-sm gap-2"><input className="inp" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} placeholder="Something else" aria-label="Something else it has" /><button type="button" className="btn-line btn-sm" onClick={add} disabled={!text.trim()}>Add</button></div>
    </div>
  );
}

function parts(can, branches, scoped, owner) {
  return [
    ["What it is", [{ name: "title", label: "Title on the website", required: true, full: true, max: 200, placeholder: "2 BHK house with garden in Thindal" }, { name: "category", label: "Type", type: "select", required: true, options: CATEGORY }, { name: "transaction", label: "It is", type: "select", required: true, options: KIND }]],
    ["Where it is", null],
    ["Price", [{ name: "price", label: "Price or rent", type: "money", min: 0 }, { name: "price_unit", label: "For", type: "select", required: true, options: PRICE_UNIT }, { name: "price_on_request", label: "Say “Price on request” on the website", type: "checkbox" }]],
    ["Size and rooms", [{ name: "plot_area", label: "Plot area", type: "number", min: 0 }, { name: "built_area", label: "Built-up area", type: "number", min: 0, when: (v) => !isLand(v) }, { name: "area_unit", label: "Measured in", type: "select", required: true, options: AREA_UNIT }, { name: "bedrooms", label: "Bedrooms", type: "number", min: 0, max: 50, step: 1, when: isHome }, { name: "bathrooms", label: "Bathrooms", type: "number", min: 0, max: 50, step: 1, when: (v) => !isLand(v) },
      { name: "furnishing", label: "Furniture", type: "select", options: options([["furnished", "Furnished"], ["semi_furnished", "Partly furnished"], ["unfurnished", "Unfurnished"]]), when: (v) => !isLand(v) }, { name: "max_guests", label: "Guests at most", type: "number", min: 1, max: 100, step: 1, when: (v) => v.transaction === "short_stay" || v.service_type === "short_stay" }, { name: "parking", label: "Parking", when: (v) => !isLand(v), placeholder: "Two cars, covered" }, { name: "power_supply", label: "Power supply", when: isWork, placeholder: "3-phase, 50 kW" }, { name: "loading_access", label: "Loading and access", when: isWork, placeholder: "40 ft container, two docks" },
      { name: "availability", label: "Free from", placeholder: "At once, or a month" }, { name: "occupancy", label: "Now", type: "select", options: options([["vacant", "Empty"], ["occupied", "Lived in or let"]]) }]],
    ["What visitors read", [{ name: "description_public", label: "Description on the website", type: "textarea", rows: 6, max: 6000, hint: "What makes it good, what is near, who it suits. It is needed before the property can go on the website." }, { name: "video_url", label: "Link to a video", type: "url", placeholder: "https://", full: true }, { name: "location_public", label: "The map on the website shows", type: "select", required: true, full: true, options: options([["approximate", "The area only (about 100 m off)"], ["exact", "The exact place"], ["hidden", "No pin"]]) }]],
    ["Who is behind it", [{ name: "ownership_type", label: "Belongs to", type: "select", required: true, options: options([["third_party", "An owner we work for"], ["company", "Our own company"]]) }, can("owners") && { name: "owner_id", label: "Owner", type: "find", kind: "owner", text: owner?.name, when: (v) => v.ownership_type !== "company" }, { name: "service_type", label: "What we do", type: "select", required: true, options: SERVICE }, { name: "mgmt_fee_pct", label: "Our fee, % of the rent", type: "number", min: 0, max: 100, when: (v) => v.service_type !== "brokerage" },
      branches.length > 1 && { name: "branch_id", label: "Branch", type: "select", empty: "The one for its town", options: branches.filter((b) => b.active !== false).map((b) => [b.id, b.name]) }, !scoped && { name: "assigned_agent", label: "Agent", type: "find", kind: "staff", only: staffFor("properties") }, { name: "assigned_manager", label: "Property manager", type: "find", kind: "staff", only: staffFor("leases"), when: (v) => v.service_type !== "brokerage" }].filter(Boolean)],
    ["Only for us", [{ name: "internal_address", label: "Full address", type: "textarea", rows: 2, max: 500 }, { name: "survey_no", label: "Survey number" }, { name: "negotiated_terms", label: "What was agreed with the owner", type: "textarea", rows: 2 }, { name: "service_agreement", label: "Our agreement for looking after it", type: "textarea", rows: 2, when: (v) => v.service_type !== "brokerage" }, can("shortstay") && { name: "checkin_instructions", label: "How guests get in", type: "textarea", rows: 3, when: (v) => v.service_type === "short_stay" || v.transaction === "short_stay" }, { name: "notes_internal", label: "Notes", type: "textarea" }].filter(Boolean)],
  ];
}

const NEW = { transaction: "sale", category: "residential", ownership_type: "third_party", service_type: "brokerage", price_unit: "total", price_on_request: false, area_unit: "sq.ft", location_public: "approximate", availability: "Immediate", occupancy: "vacant", amenities: [], city: "", locality: "", pincode: "", lat: null, lng: null, accuracy_m: null, source: null };
const startFrom = (p) => ({ ...p, amenities: p.amenities || [], location_public: p.location_public || "approximate", lat: p.geo?.lat ?? null, lng: p.geo?.lng ?? null, accuracy_m: p.geo?.accuracy_m ?? null, source: p.geo?.source ?? null });

function Form({ p, owner }) {
  const nav = useNavigate();
  const { can, user } = useAuth();
  const { confirm } = useDialog();
  const branches = useShared("/branches", []);
  const people = useShared("/users/lite", []);
  const towns = useShared("/locations", []);
  const f = useForm(p ? startFrom(p) : owner ? { ...NEW, owner_id: owner.id } : NEW);
  const v = f.values;
  const [saved, setSaved] = useState(null);
  useUnsaved(f.changed && !saved, "what you typed about this property");
  useEffect(() => { if (saved) nav(`/erp/properties/${saved}`, { replace: true }); }, [saved]); // eslint-disable-line react-hooks/exhaustive-deps
  const name = (id) => people.find((u) => u.id === id)?.name;
  const list = parts(can, branches, user.role === "sales_agent", p?.owner || owner).map(([title, fields]) => [title, fields?.map((x) => (x.kind === "staff" ? { ...x, text: name(v[x.name]) } : x))]);
  const all = [...list.flatMap(([, fields]) => fields || []), ...PLACE.map((x) => ({ name: x, type: "text" })), { name: "amenities", type: "ticks" }];
  const set = (k, x) => f.setValues((s) => ({ ...s, [k]: x, ...(k === "transaction" && s.price_unit === USUAL_UNIT[s.transaction] ? { price_unit: USUAL_UNIT[x] } : {}), ...(k === "transaction" && x === "short_stay" && s.service_type === "brokerage" ? { service_type: "short_stay" } : {}) }));
  const save = async (e) => {
    e.preventDefault();
    const body = clean(all, v, p ? f.initial : null);
    const moved = PIN.some((k) => v[k] !== f.initial[k]);
    if (moved && v.lat) body.geo = Object.fromEntries(PIN.map((k) => [k, v[k]]));
    else if (moved && p) body.clear_geo = true;
    if (p && !Object.keys(body).length) { setSaved(p.id); return; }
    const send = (more = {}) => f.send((once) => (p ? patch(`/properties/${p.id}`, body) : post("/properties", { ...body, ...more }, { once })).catch(async (err) => {
      if (p || err.status !== 409 || !err.existing) throw err;
      if (!await confirm({ title: "Is it the same property?", body: `${err.message}.\n\nOne property should have one record.`, okLabel: "Open that one", cancelLabel: "No, it is another" })) return post("/properties", { ...body, force: true });
      return err.existing;
    }));
    const r = await send();
    if (r) { act(async () => true, p ? "Saved" : "Added"); setSaved(r.id); }
  };
  return (
    <form onSubmit={save} className="space-y-4 sm:space-y-6" data-testid="property-form">
      {list.map(([title, fields]) => (
        <Section key={title} title={title}>
          {fields ? <Fields fields={fields} values={v} set={set} /> : <PlacePicker value={v} onChange={(x) => f.setValues((s) => ({ ...s, ...x }))} towns={towns} testid="prop-location" />}
          {title === "Size and rooms" && <div className="mt-4"><Amenities value={v.amenities} onChange={(x) => set("amenities", x)} /></div>}
        </Section>))}
      <div className="sticky bottom-[calc(50px+env(safe-area-inset-bottom))] z-20 -mx-4 border-t border-slate-200 bg-white px-4 pb-4 pt-3 sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:px-0">
        <FormError error={f.error} />
        <div className="mt-2 grid grid-cols-2 gap-2 first:mt-0 sm:flex"><button className="btn-dark sm:order-2" disabled={f.busy} data-testid="property-save">{f.busy ? "Saving…" : p ? "Save" : "Add the property"}</button><button type="button" className="btn-line sm:order-1" onClick={() => nav(-1)}>Cancel</button></div>
      </div>
    </form>
  );
}

export default function PropertyForm() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const g = useGet(id ? `/properties/${id}` : null);
  const owner = useGet(!id && params.get("owner") ? `/owners/${params.get("owner")}` : null);
  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader back={id ? [`/erp/properties/${id}`, g.data?.title || "Back"] : ["/erp/properties", "Properties"]} title={id ? "Change the property" : "Add a property"} />
      {id ? <Load of={g} what="This property" back="/erp/properties">{(p) => <Form key={p.id} p={p} />}</Load> : params.get("owner") ? <Load of={owner} what="This owner" back="/erp/owners">{(o) => <Form owner={o} />}</Load> : <Form />}
    </div>
  );
}
