// The one contact form of the website: a question about a listing, a visit, a call back, what someone looks for, or a
// property to look after.
import { useEffect, useId, useRef, useState } from "react";
import { CheckCircle2, MessageCircle } from "lucide-react";
import { errMsg, post } from "../shared/api";
import { fmtDay, inrShort, today } from "../shared/format";
import { waLink } from "../shared/links";
import { useHuman } from "./human";
import { campaign, real, useSite } from "./site";

const WANTS = [["buy", "Buy a property"], ["rent", "Rent a home or a shop"], ["lease", "Take a property on lease"], ["short_stay", "Stay for a few nights"], ["sell", "Sell my property"], ["management", "Have my property looked after"], ["other", "Something else"]];
const TYPES = ["House", "Apartment / flat", "Villa", "Plot / land", "Farm land", "Shop / showroom", "Office", "Factory shed", "Warehouse / godown"];
const SLOTS = [["morning", "Morning, 10 to 12:30"], ["afternoon", "Afternoon, 2 to 4:30"], ["evening", "Evening, 5 to 7"]];
const REPLY = [["phone", "Phone call"], ["whatsapp", "WhatsApp"], ["email", "Email"]];
const SEND = { visit: "Ask for this visit", callback: "Ask for a call", requirement: "Send", management: "Send", enquiry: "Send" };

export const Opt = ({ list }) => list.map((x) => { const [v, t] = Array.isArray(x) ? x : [x, x]; return <option key={v} value={v}>{t}</option>; });

/** One labelled field: <Box label="Your name">{(id) => <input id={id} />}</Box> */
export function Box({ label, hint, children, className = "" }) {
  const id = useId();
  return <div className={`min-w-0 ${className}`}><label className="lbl" htmlFor={id}>{label}</label>{children(id)}{hint && <p className="hint">{hint}</p>}</div>;
}
/** Hidden from people; only programs fill it in, and what they send is thrown away. */
export const Trap = ({ value, onChange }) => <input type="text" name="website" value={value} onChange={onChange} className="hidden" tabIndex={-1} autoComplete="off" aria-hidden="true" />;
export function Agree({ checked, onChange, testid, children }) {
  return (
    <label className="flex items-start gap-2.5 text-[13px] leading-snug text-slate-600"><input type="checkbox" required checked={checked} onChange={onChange} className="mt-0.5 h-4 w-4 shrink-0" data-testid={testid} />
      <span>{children} and accept the <a href="/legal/privacy" target="_blank" rel="noopener" className="underline">privacy policy</a>.</span></label>
  );
}
/** The answer to a form is brought into view: a phone may be showing another part of the page by then. */
function useShown(on) {
  const el = useRef(null);
  useEffect(() => { if (on) el.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, [on]);
  return el;
}
export function Refused({ text, testid }) {
  const el = useShown(text);
  return text ? <p ref={el} className="rounded-sm border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900" role="alert" data-testid={testid}>{text}</p> : null;
}
export function Sent({ title, children, reference, testid }) {
  const el = useShown(true);
  return (
    <div ref={el} className="border border-emerald-200 bg-emerald-50 p-5" role="status" data-testid={testid}><CheckCircle2 className="text-emerald-700" /><p className="mt-3 font-heading text-lg font-semibold">{title}</p>
      <div className="mt-1 text-sm leading-relaxed text-slate-700">{children}</div>{reference && reference !== "received" && <p className="mt-3 text-sm text-slate-700">Your number: <span className="font-semibold tabular">{reference}</span></p>}</div>
  );
}

/** kind: enquiry | visit | callback | requirement | management. listing: its listing_id. wants: what to choose at first. */
export default function Enquiry({ kind = "enquiry", listing, wants = "buy", ask = true, title, testid = "enquiry", about }) {
  const site = useSite();
  const human = useHuman();
  const [v, setV] = useState({ name: "", phone: "", email: "", message: "", interest: wants, preferred_contact: "phone", preferred_time: "", preferred_date: "", preferred_slot: "morning", category: "", preferred_locations: "", budget_max: "", consent: false, marketing_consent: false, website: "" });
  const [st, setSt] = useState({});
  const set = (k) => (e) => { const x = e.target.type === "checkbox" ? e.target.checked : e.target.value; setV((o) => ({ ...o, [k]: x })); };
  const visit = kind === "visit";
  const looks = kind === "requirement";
  const send = async (e) => {
    e.preventDefault();
    if (st.busy) return;
    if (human.missing) { setSt({ error: "Please answer the check above the button first." }); return; }
    setSt({ busy: true });
    try {
      const r = await post("/public/enquiry", { name: v.name, phone: v.phone, email: v.email || null, message: v.message, listing_id: listing || null, interest: v.interest, kind, preferred_contact: v.preferred_contact,
        preferred_time: v.preferred_time || null, preferred_date: visit ? v.preferred_date : null, preferred_slot: visit ? v.preferred_slot : null, category: v.category || null, preferred_locations: v.preferred_locations || null,
        budget_max: v.budget_max ? Number(v.budget_max) : null, consent: v.consent, marketing_consent: v.marketing_consent, website: v.website, cf_token: human.token, ...campaign() });
      setSt({ done: r.reference });
    } catch (x) { human.again(); setSt({ error: errMsg(x) }); }
  };
  if (st.done) {
    const wa = waLink(real(site.whatsapp), `Hello, my enquiry number is ${st.done}.`);
    return (
      <Sent title={visit ? "We have your request" : "Thank you, we have it"} reference={st.done} testid={`${testid}-success`}>
        {visit ? `We will call you to agree a time on ${fmtDay(v.preferred_date)}.` : `We will ${{ phone: "call you", whatsapp: "write to you on WhatsApp", email: "write to you" }[v.preferred_contact]} during office hours${site.office_hours ? ` (${site.office_hours})` : ""}.`}
        {wa && <a href={wa} target="_blank" rel="noopener noreferrer" className="btn-line btn-sm mt-3 flex w-fit"><MessageCircle size={14} />Write on WhatsApp now</a>}
      </Sent>
    );
  }
  const rents = ["rent", "lease"].includes(v.interest);
  const p = (k, extra) => ({ className: "inp", value: v[k], onChange: set(k), "data-testid": `${testid}-${extra || k}` });
  return (
    <form onSubmit={send} className="space-y-4" data-testid={`${testid}-form`}>
      {title && <h2 className="font-heading text-xl font-semibold">{title}</h2>}{about && <p className="!mt-1 text-sm text-slate-600">{about}</p>}
      <Trap value={v.website} onChange={set("website")} />
      {visit && <div className="grid gap-4 min-[420px]:grid-cols-2">
        <Box label="Day">{(id) => <input id={id} type="date" required min={today()} {...p("preferred_date", "date-input")} />}</Box>
        <Box label="Time">{(id) => <select id={id} {...p("preferred_slot", "slot-select")}><Opt list={SLOTS} /></select>}</Box>
      </div>}
      {ask && !listing && <Box label="I want to">{(id) => <select id={id} {...p("interest", "interest-select")}><Opt list={looks ? WANTS.slice(0, 4) : WANTS} /></select>}</Box>}
      {looks && <>
        <div className="grid gap-4 sm:grid-cols-2">
          <Box label="Kind of property">{(id) => <select id={id} {...p("category", "category-select")}><option value="">Any</option><Opt list={TYPES} /></select>}</Box>
          <Box label={rents ? "Rent up to, a month (₹)" : v.interest === "short_stay" ? "Price up to, a night (₹)" : "Price up to (₹)"} hint={Number(v.budget_max) >= 1e5 ? inrShort(v.budget_max) : undefined}>{(id) => <input id={id} type="number" min="0" inputMode="numeric" {...p("budget_max", "budget-input")} />}</Box>
        </div>
        <Box label="Where">{(id) => <input id={id} maxLength={200} placeholder="For example Thindal, Perundurai Road, SIPCOT" {...p("preferred_locations", "locations-input")} />}</Box>
      </>}
      <Box label="Your name">{(id) => <input id={id} required minLength={2} maxLength={100} autoComplete="name" {...p("name", "name-input")} />}</Box>
      <div className="grid gap-4 sm:grid-cols-2 lg:[aside_&]:grid-cols-1">
        <Box label="Mobile number" hint="From abroad, start with + and the country code.">{(id) => <input id={id} type="tel" required minLength={10} maxLength={20} autoComplete="tel" {...p("phone", "phone-input")} />}</Box>
        <Box label={v.preferred_contact === "email" ? "Email" : "Email (if you like)"}>{(id) => <input id={id} type="email" maxLength={120} required={v.preferred_contact === "email"} autoComplete="email" {...p("email", "email-input")} />}</Box>
      </div>
      {kind === "callback" ? <Box label="Best time to call">{(id) => <input id={id} maxLength={60} placeholder="For example weekdays after 5" {...p("preferred_time", "time-input")} />}</Box>
        : !visit && <fieldset><legend className="lbl">How should we reach you?</legend><div className="flex flex-wrap gap-x-5 gap-y-1">{REPLY.map(([k, t]) => <label key={k} className="tap flex items-center gap-2 text-sm text-slate-700"><input type="radio" name={`${testid}-reply`} className="h-4 w-4" checked={v.preferred_contact === k} onChange={() => setV({ ...v, preferred_contact: k })} />{t}</label>)}</div></fieldset>}
      <Box label={looks ? "Anything else: size, facing, by when" : visit || kind === "callback" ? "Anything we should know (if you like)" : "Your message"}>{(id) => <textarea id={id} rows={3} maxLength={2000} {...p("message", "message-input")} />}</Box>
      <Agree checked={v.consent} onChange={set("consent")} testid={`${testid}-consent-checkbox`}>You may contact me about this. I have read</Agree>
      <label className="flex items-start gap-2.5 text-[13px] leading-snug text-slate-600"><input type="checkbox" checked={v.marketing_consent} onChange={set("marketing_consent")} className="mt-0.5 h-4 w-4 shrink-0" data-testid={`${testid}-marketing-checkbox`} />You may also tell me about other properties.</label>
      {human.check}
      <Refused text={st.error} testid={`${testid}-error`} />
      <button className="btn-dark min-h-[2.75rem] w-full" disabled={st.busy} data-testid={`${testid}-submit-btn`}>{st.busy ? "Sending…" : SEND[kind]}</button>
    </form>
  );
}
