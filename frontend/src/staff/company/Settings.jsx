import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ChevronDown } from "lucide-react";
import { del, put, upload } from "../../shared/api";
import { act } from "../../shared/dialogs";
import { clean, Fields, FormError, useForm } from "../../shared/form";
import { plural } from "../../shared/format";
import { photo } from "../../shared/links";
import { forget, useFilters, useGet, useMedia, useShared } from "../../shared/load";
import { PORTALS, useAuth } from "../../shared/session";
import { Do, Load, PageHeader, Section, Tabs } from "../../shared/view";

const SOCIAL = [["facebook", "Facebook"], ["instagram", "Instagram"], ["youtube", "YouTube"], ["linkedin", "LinkedIn"], ["google_business", "Google Business Profile"], ["x", "X (Twitter)"]];
const PILLARS = [["growth", "Growth", 15], ["profit", "Revenue and profit", 20], ["cash", "Cash and collections", 20], ["sales", "Sales", 15], ["portfolio", "Properties", 15], ["service", "Service and compliance", 15]];
const APPROVALS = [["commission_change", "Changing a commission that was already set"], ["refunds", "Refunds when a stay is cancelled"], ["credit_note", "Credit notes on invoices"], ["ledger_reversal", "Reversing an entry in the ledger"]];

/** One part of the settings, saved on its own. Only what changed is sent. */
function Part({ title, note, fields, initial, w, body = (v) => v, testid, children, said = "Saved" }) {
  const f = useForm(initial);
  const save = async (e) => {
    e.preventDefault();
    const change = clean(fields, f.values, f.initial);
    if (!Object.keys(change).length) return;
    if (await f.send(() => put("/settings", body(change, f.values)))) { f.reset(f.values); act(async () => true, said); }
  };
  return (
    <Section title={title} note={note} testid={testid}>
      <form onSubmit={save} className="space-y-4">
        <Fields fields={fields.map((x) => ({ ...x, readOnly: !w }))} values={f.values} set={f.set} />
        {children?.(f.values)}
        <FormError error={f.error} />
        {w && <button className="btn-dark btn-sm" disabled={!f.changed || f.busy} data-testid={testid && `${testid}-save`}>{f.busy ? "Saving…" : "Save"}</button>}
      </form>
    </Section>
  );
}

function Ready() {
  const g = useGet("/system/status");
  const wide = useMedia("(min-width: 768px)");
  const s = g.data;
  if (!s) return null;
  const items = [[!s.contact_placeholder, "Real phone, email and office address", "Company"], [s.whatsapp, "WhatsApp number for the enquiry buttons", "Company"], [s.rera, "TNRERA agent registration number", "Company"], [s.rent_account, "Account that tenants pay their rent into", "Money"],
    [s.email, "Sending emails (password links and alerts)", "SMTP_… in the server's settings file"], [s.site_url, "Address of the website", "SITE_URL in the server's settings file"], [s.cookie_secure, "Safe sign-in cookies (HTTPS)", "COOKIE_SECURE=true in the server's settings file"], [s.vault, "Key for the password vault", "VAULT_KEY in the server's settings file"],
    [!s.demo_mode && !s.demo_data, "Sample data removed", "A new database with SEED_DEMO=false"], [s.admins_without_mfa === 0, "2-step sign-in for every director and administrator", `${plural(s.admins_without_mfa, "person", "people")} without it`], [s.turnstile, "“I am human” check on the website's forms", "TURNSTILE_… in the server's settings file (if you want it)"]];
  const left = items.filter(([ok]) => !ok);
  if (!left.length) return null;
  return (
    <details className="panel group mb-4 sm:mb-6" data-testid="golive-checklist" open={wide}>
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 p-4 sm:p-5 [&::-webkit-details-marker]:hidden"><span className="font-heading text-base font-semibold text-slate-900">Before going live: {items.length - left.length} of {items.length} done</span><ChevronDown size={18} className="shrink-0 text-slate-500 transition-transform group-open:rotate-180" /></summary>
      <div className="px-4 pb-4 sm:px-5 sm:pb-5"><ul className="grid gap-2.5 md:grid-cols-2">{left.map(([, text, where]) => <li key={text} className="flex items-start gap-2 text-sm"><AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-600" /><span><span className="font-medium text-slate-900">{text}</span><span className="block text-xs text-slate-500">{where}</span></span></li>)}</ul>
      <p className="mt-3 flex items-start gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500"><CheckCircle2 size={14} className="shrink-0 text-emerald-700" />Done: {items.filter(([ok]) => ok).map(([, t]) => t.toLowerCase()).join(", ") || "nothing yet"}</p></div>
    </details>
  );
}

function CompanyLogo({ logo, w, onChange }) {
  const send = (e) => { const file = e.target.files[0]; e.target.value = ""; if (file) act(async () => { await upload("/settings/logo", { file }); onChange(); }, "Logo changed"); };
  return (
    <Section title="Logo on invoices and papers" note="The SA logo is built in. Choose a file only to use another one there.">
      <div className="flex flex-wrap items-center gap-4">{logo && <img src={photo(logo)} alt="Logo in use" className="h-14 max-w-[12rem] rounded-sm border border-slate-200 object-contain p-1" />}
        {w && <label className="btn-line btn-sm cursor-pointer">{logo ? "Choose another file" : "Choose a file"}<input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" onChange={send} data-testid="logo-upload-input" /></label>}
        {w && logo && <Do className="btn-line btn-sm" onClick={() => act(async () => { await del("/settings/logo"); onChange(); }, "Back to the SA logo")}>Use the SA logo again</Do>}</div>
    </Section>
  );
}

export default function Settings() {
  const { can, user } = useAuth();
  const [f, set] = useFilters({ tab: "company" });
  const g = useGet("/settings");
  const branches = useShared("/branches", null);
  const roles = useShared("/roles", []).filter((r) => !(r.key in PORTALS));
  const [again, setAgain] = useState(0);
  const w = can("settings", "w");
  const changed = async () => { forget("/public"); await g.reload(); setAgain((n) => n + 1); };
  return (
    <div data-testid="settings-page">
      <PageHeader title="Settings" sub={!w ? "You can look at these. A super administrator changes them." : undefined} />
      <Ready key={again} />
      <Tabs value={f.tab} onChange={(tab) => set({ tab })} items={[["company", "Company"], ["money", "Money"], ["rules", "Approvals and safety"], ["website", "Website"]]} />
      <Load of={g}>{(s) => {
        const p = (fields) => ({ initial: Object.fromEntries(fields.map((x) => [x.name, s[x.name] ?? ""])), fields, w });
        return (
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-2">
            {f.tab === "company" && <>
              <Part title="Company" testid="company-settings" {...p([{ name: "name", label: "Name", required: true }, { name: "legal_name", label: "Legal name", hint: "On invoices and agreements" }, { name: "phone", label: "Phone", type: "tel" }, { name: "whatsapp", label: "WhatsApp", type: "tel", hint: "Blank: no WhatsApp buttons on the website" }, { name: "email", label: "Email", type: "email" }, { name: "office_hours", label: "Open" }, { name: "address", label: "Address", type: "textarea", rows: 2 }, { name: "gstin", label: "GSTIN", max: 15 }, { name: "rera_no", label: "TNRERA agent number", hint: "At the foot of the website and on papers" }])} />
              <div className="space-y-4 sm:space-y-6">
                <Part title="Who signs agreements" testid="agreement-settings" {...p([{ name: "agreement_signatory", label: "Name" }, { name: "agreement_signatory_designation", label: "Position", placeholder: "Managing Director" }])} />
                <CompanyLogo logo={s.logo} w={w} onChange={changed} />
              </div></>}
            {f.tab === "money" && <>
              <Part title="Where tenants pay their rent" testid="pay-settings" note="Tenants see this in their portal, with a UPI code that has the amount in it. Use the account that holds the owners' money." {...p([{ name: "pay_upi_id", label: "UPI ID", placeholder: "estates@okaxis" }, { name: "pay_account_name", label: "Name on the account" }, { name: "pay_bank_name", label: "Bank and branch" }, { name: "pay_account_no", label: "Account number" }, { name: "pay_ifsc", label: "IFSC", max: 11 }, { name: "pay_note", label: "Note for tenants", type: "textarea", rows: 2, placeholder: "Pay by the 5th and write your lease number in the remarks." }])} />
              <div className="space-y-4 sm:space-y-6">
                <Part title="Invoices" {...p([{ name: "gst_enabled", label: "Add GST to our invoices", type: "checkbox" }, { name: "gst_rate", label: "GST %", type: "number", min: 0, max: 28, required: true, hint: "As your accountant advises" }, { name: "invoice_due_days", label: "To be paid within (days)", type: "number", min: 0, max: 120, step: 1, required: true }])} />
                {branches && <Part title="Monthly target of our own income" note="Company health compares with it, for the days you look at." testid="ceo-targets" w={w} fields={[{ name: "all", label: "Whole company", type: "money", min: 0, hint: "Blank: the branches added up" }, ...branches.filter((b) => b.active !== false).map((b) => ({ name: b.id, label: b.name, type: "money", min: 0 }))]} initial={s.targets?.monthly_revenue || {}} body={(_, v) => ({ targets: { monthly_revenue: Object.fromEntries(Object.entries(v).filter(([, x]) => x !== "" && x != null).map(([k, x]) => [k, Number(x)])) } })} />}
                <Part title="What counts in the health score" w={w} fields={PILLARS.map(([k, t]) => ({ name: k, label: t, type: "number", min: 0, max: 100, required: true }))} initial={Object.fromEntries(PILLARS.map(([k, , n]) => [k, s.health_weights?.[k] ?? n]))} body={(_, v) => ({ health_weights: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, Number(x) || 0])) })}>{(v) => <p className="text-xs text-slate-500">Together {Object.values(v).reduce((a, x) => a + (Number(x) || 0), 0)}. Only the proportions matter.</p>}</Part>
              </div></>}
            {f.tab === "rules" && <>
              <Part title="What a second person must approve" note="Staff send these to a director or accountant. Switched off, they happen at once." w={w} testid="approval-rules" fields={APPROVALS.map(([k, t]) => ({ name: k, label: t, type: "checkbox" }))} initial={Object.fromEntries(APPROVALS.map(([k]) => [k, s.approvals?.[k] !== false]))} body={(_, v) => ({ approvals: Object.fromEntries(APPROVALS.map(([k]) => [k, !!v[k]])) })} />
              <div className="space-y-4 sm:space-y-6">
                <Part title="2-step sign-in is a must for" note="They set it up at their next sign-in." w={w} testid="security-policy" fields={[{ name: "mfa_required_roles", label: "Roles", type: "ticks", options: roles.map((r) => [r.key, r.label]) }]} initial={{ mfa_required_roles: s.mfa_required_roles || [] }} said="Saved. They set it up at their next sign-in.">{(v) => v.mfa_required_roles.includes(user.role) && !user.mfa_enabled && <p className="text-sm text-amber-800">Switch it on for <Link className="underline" to="/erp/account">your own account</Link> first.</p>}</Part>
                <Part title="Alerts by email" {...p([{ name: "email_notifications", label: "Also send staff their alerts by email", type: "checkbox", hint: "Needs email to be set up on the server." }])} />
              </div></>}
            {f.tab === "website" && <>
              <Section title="Words and photos of the website"><p className="text-sm text-slate-700">The home page, services, questions and answers, reviews and legal pages are changed in the {can("cms") ? <Link className="font-medium underline" to="/erp/website">website editor</Link> : "website editor"}. Branch addresses and town pages are under <Link className="font-medium underline" to="/erp/places">Branches & places</Link>.</p></Section>
              <Part title="Social media" note="Small icons at the foot of the website. Blank ones are left out." w={w} testid="social-settings" fields={SOCIAL.map(([k, t]) => ({ name: k, label: t, type: "url", placeholder: "https://" }))} initial={s.social || {}} body={(_, v) => ({ social: v })} />
              <Part title="Where the map of properties opens" w={w} fields={[{ name: "lat", label: "Latitude", type: "number", required: true, min: -90, max: 90 }, { name: "lng", label: "Longitude", type: "number", required: true, min: -180, max: 180 }, { name: "zoom", label: "Zoom (1 to 19)", type: "number", required: true, min: 1, max: 19, step: 1 }]} initial={s.map_center || { lat: 11.36, lng: 77.68, zoom: 9 }} body={(_, v) => ({ map_center: { lat: Number(v.lat), lng: Number(v.lng), zoom: Number(v.zoom) } })} />
              <Part title="Sample listings" {...p([{ name: "demo_mode", label: "Tell visitors that the listings are samples", type: "checkbox", hint: "Switch it off once your own properties are on the website." }])} />
            </>}
          </div>);
      }}</Load>
    </div>
  );
}
