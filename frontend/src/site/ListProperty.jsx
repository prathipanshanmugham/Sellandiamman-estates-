// Owners send their property. The details are saved first, then the photos one at a time, so a weak connection never
// means filling in the form again.
import { useRef, useState } from "react";
import { X } from "lucide-react";
import { errMsg, uid, upload } from "../shared/api";
import { CATEGORIES, inrShort } from "../shared/format";
import { useShared } from "../shared/load";
import { useMeta } from "../shared/meta";
import { PlacePicker } from "../shared/place";
import { useUnsaved } from "../shared/guard";
import { Agree, Box, Opt, Refused, Sent, Trap } from "./Enquiry";
import { useHuman } from "./human";
import { Heading } from "./parts";

const WANT = [["sale", "Sell it"], ["rent", "Rent it out"], ["lease", "Give it on lease"], ["short_stay", "Let it by the night (Airbnb and the like)"]];
const PRICE = { sale: "Price you hope for (₹)", rent: "Rent you hope for, a month (₹)", lease: "Rent you hope for, a month (₹)", short_stay: "Price you hope for, a night (₹)" };
const HELP = ["Find a buyer or tenant", "Look after the property", "Run it as a short stay", "Photos and advertising", "Repairs and inspections"];
const KINDS = Object.entries(CATEGORIES).filter(([k]) => k !== "other");
const MOST = 12;
const STEPS = [["You send the details", "It takes about five minutes."], ["We call you", "To hear what you have in mind and arrange a visit."], ["We check the papers", "Who owns it, and what we agree, in writing."], ["It goes on the website", "Only after you have said yes."]];

export default function ListProperty() {
  useMeta({ title: "List your property", description: "Sell, rent out or lease your property with Sellandiamman Estates. We check ownership and agree terms in writing before anything is published.", path: "/list-property" });
  const towns = useShared("/public/locations", []);
  const human = useHuman();
  const key = useRef(uid());
  const [v, setV] = useState({ transaction: "sale", category: "residential", price: "", description: "", address: "", name: "", phone: "", email: "", preferred_contact: "phone", declaration: false, website: "" });
  const [where, setWhere] = useState({ city: "", locality: "", pincode: "" });
  const [help, setHelp] = useState([]);
  const [photos, setPhotos] = useState([]); // {file, url, state: "" | "sent" | the reason it was refused}
  const [st, setSt] = useState({});
  const token = useRef("");
  const set = (k) => (e) => { const x = e.target.type === "checkbox" ? e.target.checked : e.target.value; setV((o) => ({ ...o, [k]: x })); };
  useUnsaved(!st.reference && !!(v.name || v.description || photos.length), "what you filled in");

  const add = (files) => { const fresh = [...files].map((file) => ({ id: uid(), file, url: URL.createObjectURL(file), state: "" })); setPhotos((old) => [...old, ...fresh].slice(0, MOST)); };
  const drop = (p) => { URL.revokeObjectURL(p.url); setPhotos((old) => old.filter((x) => x.id !== p.id)); };
  const sendPhotos = async (list, reference) => {
    let left = 0;
    for (let i = 0; i < list.length; i += 1) {
      setSt({ busy: `Sending photo ${i + 1} of ${list.length}…`, reference });
      let state = "sent";
      try { await upload("/public/owner-submission/photo", { token: token.current, file: list[i].file }); } catch (e) { state = errMsg(e); left += 1; } // eslint-disable-line no-await-in-loop -- one after the other, for phones
      setPhotos((old) => old.map((x) => (x.id === list[i].id ? { ...x, state } : x))); // eslint-disable-line no-loop-func
    }
    setSt({ reference, left });
    window.scrollTo({ top: 0 });
  };
  const send = async (e) => {
    e.preventDefault();
    if (st.busy) return;
    if (human.missing) { setSt({ error: "Please answer the check above the button first." }); return; }
    setSt({ busy: "Sending…" });
    try {
      const pin = where.lat ? { lat: where.lat, lng: where.lng, accuracy_m: where.accuracy_m, location_source: where.source || "map_pin" } : {};
      const r = await upload("/public/owner-submission", { ...v, declaration: String(v.declaration), city: where.city.trim(), locality: where.locality.trim(), pincode: where.pincode, ...pin, services: help.join(", "), submission_key: key.current, cf_token: human.token });
      token.current = r.photo_token;
      await sendPhotos(photos, r.reference);
    } catch (x) { human.again(); setSt({ error: errMsg(x) }); }
  };
  const failed = photos.filter((p) => p.state && p.state !== "sent");
  if (st.reference && !st.busy) return (
    <div className="container-x max-w-2xl py-14 sm:py-20"><Sent title="We have your property" reference={st.reference} testid="owner-submission-success">We will call you, usually the same working day. Nothing is published before we have agreed it with you in writing.{photos.length > 0 && !failed.length && " All your photos arrived."}</Sent>
      {failed.length > 0 && <div className="mt-4 border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900" role="alert"><p>{failed.length === 1 ? "One photo" : `${failed.length} photos`} did not arrive: {failed[0].state}</p><button type="button" className="btn-dark mt-3" onClick={() => sendPhotos(failed, st.reference)}>Send {failed.length === 1 ? "it" : "them"} again</button></div>}</div>
  );
  const p = (k, extra = {}) => ({ className: "inp", value: v[k], onChange: set(k), "data-testid": `owner-${k}-input`, ...extra });
  const head = "font-heading text-lg font-semibold";
  return (
    <div className="container-x grid gap-x-14 gap-y-8 py-10 sm:py-14 lg:grid-cols-[1fr_1.7fr]">
      <div><Heading title="List your property" sub="Tell us about it. We find a buyer or a tenant, or look after it for you." className="!mb-6" />
        <ol className="space-y-4">{STEPS.map(([t, d], i) => <li key={t} className="flex gap-3.5 text-[15px]"><span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-slate-300 text-[13px] font-semibold">{i + 1}</span><span><b className="font-semibold">{t}</b><span className="block text-slate-600">{d}</span></span></li>)}</ol></div>
      <form onSubmit={send} className="min-w-0 space-y-8" data-testid="owner-submission-form">
        <Trap value={v.website} onChange={set("website")} />
        <section className="space-y-4"><h2 className={head}>The property</h2>
          <div className="grid gap-4 sm:grid-cols-3">
            <Box label="I want to">{(id) => <select id={id} {...p("transaction", { "data-testid": "owner-transaction-select" })}><Opt list={WANT} /></select>}</Box>
            <Box label="Kind">{(id) => <select id={id} {...p("category", { "data-testid": "owner-category-select" })}><Opt list={KINDS} /></select>}</Box>
            <Box label={PRICE[v.transaction]} hint={Number(v.price) >= 1e5 ? inrShort(v.price) : "Leave it empty if you are not sure."}>{(id) => <input id={id} type="number" min="0" inputMode="numeric" {...p("price")} />}</Box>
          </div>
          <PlacePicker value={where} onChange={(change) => setWhere((o) => ({ ...o, ...change }))} towns={towns} testid="owner-location" />
          <p className="hint">The website only ever shows about where it is. The exact spot and the address stay with us.</p>
          <Box label="Full address (only for us)">{(id) => <textarea id={id} rows={2} maxLength={500} {...p("address", { "data-testid": "owner-address-input" })} />}</Box>
          <Box label="About the property" hint="Size, rooms, facing, road, water, how old it is, who lives there now.">{(id) => <textarea id={id} rows={4} maxLength={3000} {...p("description")} />}</Box>
          <div><span className="lbl">Photos (up to {MOST})</span>
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">{photos.map((x) => <div key={x.id} className="relative aspect-square bg-slate-100"><img src={x.url} alt="" className="h-full w-full object-cover" />{!st.busy && <button type="button" className="absolute right-1 top-1 rounded-full bg-white p-1.5 shadow-sm" onClick={() => drop(x)} aria-label="Remove this photo"><X size={14} /></button>}</div>)}
              {photos.length < MOST && <label className="flex aspect-square cursor-pointer flex-col items-center justify-center border border-dashed border-slate-400 px-1 text-center text-[13px] font-medium text-slate-700 focus-within:border-slate-900 hover:bg-slate-50">Add photos<input type="file" multiple accept="image/*" className="sr-only" onChange={(e) => { add(e.target.files); e.target.value = ""; }} data-testid="owner-photos-input" /></label>}</div></div>
          <fieldset><legend className="lbl">What should we do for you?</legend><div className="grid gap-x-5 sm:grid-cols-2">{HELP.map((s) => <label key={s} className="tap flex items-center gap-2.5 py-1 text-sm"><input type="checkbox" className="h-4 w-4" checked={help.includes(s)} onChange={(e) => setHelp(e.target.checked ? [...help, s] : help.filter((x) => x !== s))} />{s}</label>)}</div></fieldset>
        </section>
        <section className="space-y-4 border-t border-slate-200 pt-7"><h2 className={head}>You</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <Box label="Your name">{(id) => <input id={id} required minLength={2} maxLength={100} autoComplete="name" {...p("name")} />}</Box>
            <Box label="Mobile number" hint="From abroad, start with + and the country code.">{(id) => <input id={id} type="tel" required minLength={10} maxLength={20} autoComplete="tel" {...p("phone")} />}</Box>
            <Box label={v.preferred_contact === "email" ? "Email" : "Email (if you like)"}>{(id) => <input id={id} type="email" maxLength={120} required={v.preferred_contact === "email"} autoComplete="email" {...p("email")} />}</Box>
            <Box label="How should we reach you?">{(id) => <select id={id} {...p("preferred_contact", { "data-testid": "owner-contact-select" })}><Opt list={[["phone", "Phone call"], ["whatsapp", "WhatsApp"], ["email", "Email"]]} /></select>}</Box>
          </div>
          <Agree checked={v.declaration} onChange={set("declaration")} testid="owner-declaration-checkbox">I own this property, or the owner asked me to send it. I have read</Agree>
          {human.check}
          <Refused text={st.error} testid="owner-submission-error" />
          <button className="btn-dark min-h-[2.75rem] w-full" disabled={!!st.busy} data-testid="owner-submit-btn">{st.busy || "Send"}</button>
        </section>
      </form>
    </div>
  );
}
