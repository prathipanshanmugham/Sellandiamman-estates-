import { Link, useNavigate, useParams } from "react-router-dom";
import { CheckCircle2, CircleAlert } from "lucide-react";
import { openFile, patch, post } from "../../shared/api";
import { IS_DEMO } from "../../shared/base";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { addDays, areaLabel, fmtDate, fmtDateTime, inr, label, options, phoneText, priceLabel, today } from "../../shared/format";
import { mapsUrl, shareUrl, waShare } from "../../shared/links";
import { useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Do, Facts, History, Line, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { useCounts } from "../Layout";
import { AgreementsPanel } from "../parts/Agreements";
import { DocsPanel } from "../parts/Documents";
import { CATEGORY, isLand, KIND, SERVICE, STATUS, stepText } from "./choices";
import { ownerFields } from "./Owners";
import Photos from "./Photos";

const FORWARD = ["verification_pending", "ready_to_market", "published"];

export default function PropertyDetail() {
  const { id } = useParams();
  return <Property key={id} id={id} />;
}

/** Where the listing stands, what is missing, and the next step. */
function NextStep({ p, go, verify }) {
  const { can } = useAuth();
  const live = ["published", "under_offer"].includes(p.status);
  const forward = p.next.find((x) => FORWARD.includes(x) && !live && p.status !== "closed");
  const missing = live || ["closed", "archived", "inactive"].includes(p.status) ? [] : p.blockers;
  const check = can("properties", "a") && ["verification_pending", "verified", "ready_to_market"].includes(p.status) && p.verification?.status !== "verified";
  return (
    <Section testid="next-step">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2"><Badge v={p.status} text={STATUS[p.status]} testid="property-status-badge" />{p.closed_as && p.status === "closed" && <span className="text-sm text-slate-600">{label(p.closed_as)}</span>}{live && <span className="text-sm text-slate-600">Public number {p.listing_id}</span>}</div>
        <div className="flex flex-wrap gap-2">
          {check && <button type="button" className="btn-dark btn-sm" onClick={verify} data-testid="verify-property-btn">Check the papers</button>}
          {p.status === "published" && p.next.includes("under_offer") && <Do className="btn-line btn-sm" onClick={() => go("under_offer")} data-testid="transition-under_offer-btn">Mark as under offer</Do>}
          {p.status === "under_offer" && p.next.includes("closed") && <Do className="btn-dark btn-sm" onClick={() => go("closed")} data-testid="transition-closed-btn">Sold or let</Do>}
          {forward && <Do className={`${check ? "btn-line" : "btn-dark"} btn-sm`} disabled={forward === "published" && missing.length > 0} onClick={() => go(forward)} data-testid={`transition-${forward}-btn`}>{stepText(p.status, forward)[0]}</Do>}
        </div>
      </div>
      {missing.length > 0 && <div className="mt-3 border-t border-slate-100 pt-3"><p className="text-sm font-medium text-slate-900">Before it can go on the website</p><ul className="mt-1.5 space-y-1">{missing.map((m) => <li key={m} className="flex items-start gap-2 text-sm text-slate-700"><CircleAlert size={15} className="mt-0.5 shrink-0 text-amber-600" />{m}</li>)}</ul></div>}
      {!missing.length && ["verified", "ready_to_market"].includes(p.status) && <p className="mt-3 flex items-center gap-2 border-t border-slate-100 pt-3 text-sm text-slate-700"><CheckCircle2 size={15} className="text-emerald-700" />Everything is there. {p.next.includes("published") || p.next.includes("ready_to_market") ? "" : "A manager or marketing puts it on the website."}</p>}
    </Section>
  );
}

function Property({ id }) {
  const nav = useNavigate();
  const { can } = useAuth();
  const { confirm } = useDialog();
  const { refresh } = useCounts();
  const g = useGet(`/properties/${id}`);
  const people = useShared("/users/lite", []);
  const branches = useShared("/branches", []);
  const win = useWindow();
  const reload = () => { refresh(); return g.reload(); };
  const name = (x) => people.find((u) => u.id === x)?.name;
  return (
    <Load of={g} what="This property" back="/erp/properties">{(p) => {
      const w = can("properties", "w");
      const live = ["published", "under_offer"].includes(p.status);
      const until = p.authorization?.expiry;
      const land = isLand(p);
      const go = async (to) => {
        if (to === "closed") { win.open("closed"); return; }
        if (["inactive", "archived"].includes(to) && live && !await confirm({ title: "Take it off the website?", body: "It leaves the website at once.", okLabel: "Yes" })) return;
        if (await act(() => post(`/properties/${id}/transition`, { to }), stepText(p.status, to)[1])) reload();
      };
      const rest = p.next.filter((x) => !FORWARD.includes(x) || live || p.status === "closed").filter((x) => !(p.status === "published" && x === "under_offer") && !(p.status === "under_offer" && x === "closed"));
      const site = `/properties/${p.listing_id}`;
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="erp-property-detail">
          <PageHeader back={["/erp/properties", "Properties"]} title={p.title} sub={`${p.code} · ${CATEGORY.find((c) => c.value === p.category)?.label}, ${KIND.find((c) => c.value === p.transaction)?.label.toLowerCase()} · ${priceLabel(p)}`}>
            {live && <a href={IS_DEMO ? `#${site}` : site} target="_blank" rel="noreferrer" className="btn-line btn-sm" data-testid="view-public-btn">See it on the website</a>}
            {w && <Link to={`/erp/properties/${id}/edit`} className="btn-line btn-sm" data-testid="edit-property-btn">Edit</Link>}
            <More items={[live && ["Send on WhatsApp", () => window.open(waShare(`${p.title}, ${priceLabel(p)}\n${shareUrl("p", p.listing_id)}`), "_blank", "noopener")], live && ["Brochure (PDF)", () => openFile(`/public/properties/${p.listing_id}/brochure.pdf`, null, `Brochure ${p.listing_id}`), { testid: "brochure-btn" }],
              can("cms", "w") && p.status === "published" && [p.featured ? "Take off the home page" : "Show on the home page", () => act(async () => { await patch(`/properties/${id}/featured`, { featured: !p.featured }); await reload(); }, "Saved"), { testid: "toggle-featured-btn" }],
              can("properties", "a") && p.verification?.status === "verified" && ["Renew the owner's permission", () => win.open("renew")], can("properties", "a") && p.verification?.status === "verified" && ["Check the papers again", () => win.open("verify")],
              can("leases", "w") && ["rent", "lease"].includes(p.transaction) && !p.leases?.some((l) => l.status === "active") && ["Make a lease", () => nav(`/erp/leases?new=1&property=${id}`)], can("maintenance", "w") && ["Report a repair", () => nav(`/erp/maintenance?new=1&property=${id}`)], can("agreements", "w") && ["Make an agreement", () => nav(`/erp/agreements/new?property=${id}`)],
              ...rest.map((to) => [stepText(p.status, to)[0], () => go(to), { danger: ["inactive", "archived"].includes(to), testid: `transition-${to}-btn` }])]} />
          </PageHeader>
          <NextStep p={p} go={go} verify={() => win.open("verify")} />
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[1.4fr_1fr]">
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Photos p={p} onChange={reload} />
              <Section title="Details">
                <Facts items={[["Place", `${p.locality}, ${p.city}${p.pincode ? ` ${p.pincode}` : ""}`], p.internal_address !== undefined && ["Full address", p.internal_address], ["On the map", p.geo ? <a key="m" className="underline" href={mapsUrl(p.geo.lat, p.geo.lng)} target="_blank" rel="noopener noreferrer">Open the pin{p.geo.accuracy_m ? ` (within ${Math.round(p.geo.accuracy_m)} m)` : ""}</a> : p.geo === undefined ? undefined : "No pin yet"], ["Website shows", { approximate: "The area only", exact: "The exact place", hidden: "No pin" }[p.location_public || "approximate"]],
                  ["Plot", areaLabel(p.plot_area, p.area_unit)], !land && ["Built-up", areaLabel(p.built_area, p.area_unit)], !land && (p.bedrooms || p.bathrooms) && ["Rooms", [p.bedrooms && `${p.bedrooms} bed`, p.bathrooms && `${p.bathrooms} bath`].filter(Boolean).join(", ")], !land && ["Furniture", p.furnishing ? label(p.furnishing) : null], p.max_guests && ["Guests at most", p.max_guests], p.parking && ["Parking", p.parking], p.power_supply && ["Power", p.power_supply], p.loading_access && ["Loading", p.loading_access], ["Free from", p.availability], ["Now", p.occupancy === "occupied" ? "Lived in or let" : "Empty"],
                  p.survey_no && ["Survey number", p.survey_no], ["What we do", SERVICE.find((s) => s.value === p.service_type)?.label], p.mgmt_fee_pct != null && ["Our fee", `${p.mgmt_fee_pct}% of the rent`], ["Agent", name(p.assigned_agent)], p.assigned_manager && ["Property manager", name(p.assigned_manager)], branches.length > 1 && ["Branch", branches.find((b) => b.id === p.branch_id)?.name], ["Added", fmtDate(p.created_at)]]} />
                {p.amenities?.length > 0 && <p className="mt-4 border-t border-slate-100 pt-3 text-sm text-slate-700"><span className="text-xs text-slate-500">Has </span>{p.amenities.join(", ")}</p>}
              </Section>
              <Section title="On the website it says" actions={w && !p.description_public && <Link to={`/erp/properties/${id}/edit`} className="btn-line btn-sm">Write it</Link>}>{p.description_public ? <p className="whitespace-pre-line text-sm leading-relaxed text-slate-700">{p.description_public}</p> : <p className="text-sm text-slate-500">No description yet.</p>}
                {p.owner_description && <div className="mt-4 border-t border-slate-100 pt-3"><p className="text-xs text-slate-500">The owner wrote</p><p className="mt-1 whitespace-pre-line text-sm text-slate-700">{p.owner_description}</p></div>}</Section>
              {(p.notes_internal || p.negotiated_terms || p.service_agreement || p.checkin_instructions) && <Section title="Only for us">{[["Notes", p.notes_internal], ["Agreed with the owner", p.negotiated_terms], ["Agreement for looking after it", p.service_agreement], ["How guests get in", p.checkin_instructions]].filter(([, t]) => t).map(([k, t]) => <div key={k} className="mb-3 last:mb-0"><p className="text-xs text-slate-500">{k}</p><p className="mt-0.5 whitespace-pre-line text-sm text-slate-700">{t}</p></div>)}</Section>}
            </div>
            <div className="min-w-0 space-y-4 sm:space-y-6">
              {can("owners") && <Section title="Owner" testid="owner-section">
                {p.ownership_type === "company" ? <p className="text-sm text-slate-700">Our own company.</p> : p.owner ? <><Line to={`/erp/owners/${p.owner.id}`} title={p.owner.name} sub={`${p.owner.code} · ${phoneText(p.owner.phone)}${p.owner.is_nri ? " · lives abroad" : ""}`} /></>
                  : p.owner_match?.id ? <div className="space-y-3 text-sm" data-testid="owner-match-warning"><p><b>{p.submitted_by?.name}</b> sent this in with the number of an owner we know: <b>{p.owner_match.name}</b> ({p.owner_match.code}). Is it the same person?</p>{w && <div className="flex gap-2"><Do className="btn-dark btn-sm" onClick={() => act(async () => { await patch(`/properties/${id}`, { owner_id: p.owner_match.id }); await reload(); }, "Owner set")}>Yes, it is {p.owner_match.name.split(" ")[0]}</Do><Link className="btn-line btn-sm" to={`/erp/properties/${id}/edit`}>No, choose another</Link></div>}</div>
                    : <div className="space-y-3 text-sm"><p className="text-slate-600">{p.submitted_by ? <>Sent in from the website by <b className="text-slate-900">{p.submitted_by.name}</b>, {phoneText(p.submitted_by.phone)}.</> : "No owner is set."}</p>{w && can("owners", "w") && <div className="flex flex-wrap gap-2"><button type="button" className="btn-dark btn-sm" onClick={() => win.open("owner")}>Add as an owner</button><Link className="btn-line btn-sm" to={`/erp/properties/${id}/edit`}>Choose one we have</Link></div>}</div>}
              </Section>}
              <Section title="Papers and permission" testid="verification-section">
                <Facts cols="grid-cols-2" items={[["Ownership checked", p.verification?.status === "verified" ? `${fmtDate(p.verification.at)}, ${p.verification.by}` : <span key="n" data-testid="verification-badge">{label(p.verification?.status || "not_started")}</span>], ["May be advertised", p.authorization?.marketing_authorized ? "Yes" : "No"], ["Until", until ? <span key="u" className={until < today() ? "font-semibold text-red-700" : until < addDays(today(), 30) ? "font-medium text-amber-700" : ""}>{fmtDate(until)}</span> : null]]} />
                {p.verifications?.length > 0 && <div className="mt-4 border-t border-slate-100 pt-3"><History items={p.verifications.map((v) => ({ id: v.id, text: `${label(v.result)}${v.notes ? `: ${v.notes}` : ""}`, meta: `${v.by_name} · ${fmtDateTime(v.at)}` }))} /></div>}
              </Section>
              {p.leases?.length > 0 && <Section title="Leases">{p.leases.map((l) => <Line key={l.id} to={`/erp/leases/${l.id}`} title={l.tenant_name} sub={`${l.code} · ${inr(l.rent)} a month · until ${fmtDate(l.end_date)}`} right={<Badge v={l.status} />} />)}</Section>}
              {p.deals?.length > 0 && <Section title="Deals">{p.deals.map((d) => <Line key={d.id} to={`/erp/deals/${d.id}`} title={d.title} sub={d.code} right={<Badge v={d.stage} />} />)}</Section>}
              <DocsPanel kind="property" id={id} />
              <AgreementsPanel kind="property" id={id} />
              <Section title="On and off the website" testid="publication-history"><History empty="It has not been on the website yet." items={[...(p.publication_history || [])].reverse().map((h) => ({ text: `${label(h.action)}${h.notes ? `: ${h.notes}` : ""}`, meta: `${h.by} · ${fmtDateTime(h.at)}` }))} /></Section>
            </div>
          </div>
          <FormDialog {...win.is("verify")} title="Check the papers" submitLabel="Record the check" initial={{ ownership_verified: p.verification?.status === "verified", authorization_signed: !!p.authorization?.signed, marketing_authorized: !!p.authorization?.marketing_authorized, authorization_expiry: until || "" }}
            fields={[{ name: "ownership_verified", label: "I saw the ownership papers and they are in order", type: "checkbox", hint: "Title deed, patta or encumbrance certificate" }, { name: "authorization_signed", label: "The owner signed our authorisation", type: "checkbox" }, { name: "marketing_authorized", label: "The owner allows us to advertise it", type: "checkbox" }, { name: "authorization_expiry", label: "Allowed until", type: "date", required: true, min: today() }, { name: "notes", label: "Notes", type: "textarea" }]}
            onSubmit={async (v) => { const r = await post(`/properties/${id}/verify`, { ownership_verified: false, authorization_signed: false, marketing_authorized: false, ...v }); act(async () => r, r.verification_result === "verified" ? "Papers are in order" : "Recorded as not in order"); await reload(); }}>{(v) => live && !(v.ownership_verified && v.authorization_signed) && <p className="rounded-sm bg-amber-50 p-3 text-sm text-amber-900">Without these two ticks the listing leaves the website.</p>}</FormDialog>
          <FormDialog {...win.is("renew")} title="Renew the owner's permission" note={until && `It runs until ${fmtDate(until)}.`} submitLabel="Renew" fields={[{ name: "expiry", label: "Allowed until", type: "date", required: true, min: today() }, { name: "notes", label: "How they agreed" }]} onSubmit={async (v) => { await post(`/properties/${id}/renew-authorisation`, v); await reload(); }} />
          <FormDialog {...win.is("closed")} title="It is sold or let" submitLabel="Close the listing" note="It leaves the website." initial={{ closed_as: { sale: "sold", rent: "rented" }[p.transaction] || "leased" }} fields={[{ name: "closed_as", label: "It is", type: "select", required: true, options: options([["sold", "Sold"], ["rented", "Rented"], ["leased", "Leased"]]) }, { name: "notes", label: "Note" }]} onSubmit={async (v) => { await post(`/properties/${id}/transition`, { to: "closed", ...v }); await reload(); }} />
          <FormDialog {...win.is("owner")} title="Add the owner" fields={ownerFields} initial={{ kind: "individual", name: p.submitted_by?.name || "", phone: p.submitted_by?.phone || "", email: p.submitted_by?.email || "", preferred_contact: p.submitted_by?.preferred_contact || "phone" }} onSubmit={async (v, once) => { const o = await post("/owners", v, { once }); await patch(`/properties/${id}`, { owner_id: o.id }); await reload(); }} />
        </div>
      );
    }}</Load>
  );
}
