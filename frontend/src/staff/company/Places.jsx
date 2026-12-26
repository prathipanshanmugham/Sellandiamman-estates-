import { useState } from "react";
import { ExternalLink, Plus } from "lucide-react";
import { patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, staffFor, useWindow } from "../../shared/form";
import { num, plural } from "../../shared/format";
import { asset, mapsUrl, placeUrl } from "../../shared/links";
import { forget, useFilters, useGet, useShared } from "../../shared/load";
import { PinMap } from "../../shared/place";
import { useAuth } from "../../shared/session";
import { IS_DEMO } from "../../shared/base";
import { Badge, Load, Modal, PageHeader, Section, Tabs } from "../../shared/view";
import { More } from "../../shared/ui/more";

const branchFields = (managers) => [
  { name: "name", label: "Name", required: true, max: 60 }, { name: "code", label: "Short code", placeholder: "ERD", max: 8 }, { name: "city", label: "Town", required: true }, { name: "district", label: "District" },
  { name: "address", label: "Office address", type: "textarea" }, { name: "pincode", label: "PIN code", max: 6 }, { name: "office_hours", label: "Open", hint: "Blank: the hours of the company" },
  { name: "phone", label: "Phone", type: "tel" }, { name: "whatsapp", label: "WhatsApp", type: "tel" }, { name: "email", label: "Email", type: "email" }, { name: "manager_id", label: "Manager", type: "find", kind: "staff", only: staffFor("leads"), text: managers },
  { name: "gbp_url", label: "Google Business Profile link", type: "url", placeholder: "https://", hint: "For directions, and for search engines", full: true }];

export default function Places() {
  const { can } = useAuth();
  const { confirm, ask } = useDialog();
  const [f, set] = useFilters({ tab: "branches" });
  const branches = useGet("/branches");
  const towns = useGet("/locations");
  const people = useShared("/users/lite", []);
  const win = useWindow();
  const [pin, setPin] = useState({});
  const admin = can("settings", "w");
  const again = () => { forget("/branches"); forget("/locations"); forget("/public"); return Promise.all([branches.reload(), towns.reload()]); };
  const edit = (l, change, said) => act(async () => { await patch(`/locations/${l.id}`, change); await again(); }, said);
  const rename = async (l) => { const name = await ask({ title: `Rename ${l.name}`, body: "Listings, customers and branches follow.", label: "New name", initial: l.name }); if (name && name !== l.name) edit(l, { name }, "Renamed"); };
  const intro = async (l, town) => { const text = await ask({ title: `About ${l.name}`, body: `Two or three sentences for the page of ${town ? `${l.name}, ${town}` : l.name} on the website: what the area is known for, roads, schools, industry.`, label: "Text", type: "textarea", initial: l.intro || "", required: false }); if (text !== null) edit(l, { intro: text }, "Saved"); };
  const show = (l) => edit(l, { active: l.active === false }, l.active === false ? "Shown on the website" : "Hidden from the website");
  const head = async (b) => { if (await confirm({ title: `Make ${b.name} the head office?`, body: "New records without a branch go there.", okLabel: "Yes" })) act(async () => { await patch(`/branches/${b.id}`, { is_head_office: true }); await again(); }, "Head office changed"); };
  const openBranch = (b) => { setPin(b ? { lat: b.lat, lng: b.lng } : {}); win.open("branch", b); };
  const waiting = (towns.data || []).flatMap((t) => t.localities.filter((l) => l.active === false && l.source === "owner_submission").map((l) => ({ ...l, town: t.name })));
  const page = (to) => (IS_DEMO ? `#${to}` : asset(to));
  return (
    <div data-testid="places-page">
      <PageHeader title="Branches & places">
        {admin && (f.tab === "branches" ? <button type="button" className="btn-dark" onClick={() => openBranch(null)} data-testid="new-branch-btn">Add a branch</button> : <button type="button" className="btn-dark" onClick={() => win.open("town")} data-testid="new-town-btn">Add a town</button>)}
      </PageHeader>
      <Tabs value={f.tab} onChange={(tab) => set({ tab })} items={[["branches", "Branches"], ["places", "Towns and localities", waiting.length]]} />
      {f.tab === "branches" ? <Load of={branches}>{(rows) => <div className="grid items-start gap-4 lg:grid-cols-2" data-testid="branches-table">{rows.map((b) => (
        <Section key={b.id} title={<>{b.name} <span className="text-sm font-normal text-slate-500">{b.code}</span></>} note={[b.city, b.district].filter(Boolean).join(", ")} actions={<>{b.is_head_office && <Badge v="head_office" tone="blue" />}{b.active === false && <Badge v="closed" tone="grey" />}
          {admin && <More name="" testid={`branch-more-${b.id}`} items={[["Edit", () => openBranch(b), { testid: `edit-branch-${b.id}` }], !b.is_head_office && b.active !== false && ["Make it the head office", () => head(b)], !b.is_head_office && b.active !== false && ["Close this branch", () => win.open("close", b), { danger: true }], b.active === false && ["Open it again", () => act(async () => { await patch(`/branches/${b.id}`, { active: true }); await again(); }, "Open again")]]} />}</>}>
          <p className={`text-sm ${!b.address || b.address.startsWith("[") ? "text-amber-700" : "text-slate-700"}`}>{b.address && !b.address.startsWith("[") ? b.address : "The office address is still missing"}</p>
          <p className="mt-1 text-sm text-slate-600">{[b.phone, b.email, b.office_hours].filter(Boolean).join(" · ") || "Uses the company's phone and email"}</p>
          <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-100 pt-3 text-sm text-slate-600"><span>{plural(b.staff, "person", "people")}</span><span>{plural(b.properties, "property", "properties")}</span><span>Manager: {people.find((p) => p.id === b.manager_id)?.name || "nobody yet"}</span>{b.lat ? <a className="tap underline" href={mapsUrl(b.lat, b.lng)} target="_blank" rel="noopener noreferrer">On the map</a> : <span className="text-amber-700">No map pin</span>}</p>
        </Section>))}</div>}</Load>
        : <Load of={towns}>{(rows) => <div className="space-y-4" data-testid="towns-section">
          {waiting.length > 0 && <Section title={`Typed on the website: ${waiting.length}`} note="Owners wrote these places when they listed a property. Show the right ones on the website, correct the others."><ul className="divide-y divide-slate-100">{waiting.map((l) => <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm"><span>{l.name}, {l.town}</span>{admin && <span className="flex gap-2"><button type="button" className="btn-dark btn-sm" onClick={() => show(l)}>Show it</button><button type="button" className="btn-line btn-sm" onClick={() => rename(l)}>Correct it</button></span>}</li>)}</ul></Section>}
          {rows.map((t) => (
            <Section key={t.id} testid={`town-${t.slug}`} title={t.name} note={[t.district && `${t.district} district`, `${num(t.listings)} on the website`, `Branch: ${(branches.data || []).find((b) => b.id === t.branch_id)?.name || "head office"}`].filter(Boolean).join(" · ")} actions={<>{t.active === false && <Badge v="hidden" tone="grey" />}
              <a href={page(placeUrl(t.name))} target="_blank" rel="noreferrer" className="btn-line btn-sm"><ExternalLink size={13} />Its page</a>
              {admin && <More name="" items={[["Branch that looks after it", () => win.open("town-branch", t)], [t.intro ? "Text of its page" : "Write a text for its page", () => intro(t)], ["Rename", () => rename(t)], [t.active === false ? "Show on the website" : "Hide from the website", () => show(t)]]} />}</>}>
              {t.intro && <p className="mb-3 text-sm text-slate-600">{t.intro}</p>}
              <ul className="flex flex-wrap gap-2">{t.localities.map((l) => <li key={l.id}><button type="button" disabled={!admin} onClick={() => win.open("locality", { ...l, town: t.name })} className={`chip ${l.active === false ? "border-dashed !text-slate-500" : ""}`}>{l.name}{l.listings > 0 && <span className="text-slate-500">{l.listings}</span>}</button></li>)}
                {(admin || can("properties", "w")) && <li><button type="button" className="chip border-dashed" onClick={() => win.open("new-locality", t)} data-testid={`add-locality-${t.slug}`}><Plus size={13} />Add</button></li>}</ul>
            </Section>))}</div>}</Load>}
      <FormDialog {...win.is("branch")} wide title={win.data?.id ? `Edit ${win.data.name}` : "Add a branch"} edit={!!win.data?.id} initial={win.data || {}} fields={branchFields(people.find((p) => p.id === win.data?.manager_id)?.name)}
        onSubmit={async (v, once) => { const b = win.data; const moved = pin.lat !== b?.lat || pin.lng !== b?.lng ? { lat: pin.lat || null, lng: pin.lng || null } : {}; if (b?.id) await patch(`/branches/${b.id}`, { ...v, ...moved }); else await post("/branches", { ...v, ...moved }, { once }); await again(); }}>
        {() => <div><p className="lbl">Where the office is</p><PinMap value={pin} onChange={(x) => setPin((p) => ({ ...p, ...x }))} centre={(towns.data || []).find((t) => t.name === win.data?.city)} testid="branch-location" hint="Tap the map on the office door: it is used for directions and in search results." /></div>}
      </FormDialog>
      <FormDialog {...win.is("close")} tone="danger" title={`Close ${win.data?.name}?`} submitLabel="Close the branch" note={win.data && `It has ${plural(win.data.properties, "property", "properties")} and ${plural(win.data.staff, "person", "people")}. They, and every open record, move to another branch.`} fields={[{ name: "move_to", label: "The branch that takes over", type: "select", required: true, full: true, options: (branches.data || []).filter((b) => b.id !== win.data?.id && b.active !== false).map((b) => [b.id, b.name]) }]} onSubmit={async (v) => { await patch(`/branches/${win.data.id}`, { active: false, ...v }); await again(); }} />
      <FormDialog {...win.is("town")} title="Add a town" fields={[{ name: "name", label: "Town", required: true }, { name: "district", label: "District" }, { name: "pincode", label: "Main PIN code", max: 6 }, { name: "branch_id", label: "Looked after by", type: "select", empty: "Head office", options: (branches.data || []).map((b) => [b.id, b.name]) }, { name: "intro", label: "Text for its page on the website", type: "textarea" }]} onSubmit={async (v, once) => { await post("/locations", { ...v, kind: "city" }, { once }); await again(); }} />
      <FormDialog {...win.is("new-locality")} title={`Add a locality in ${win.data?.name}`} fields={[{ name: "name", label: "Locality, area or village", required: true }, { name: "pincode", label: "PIN code", max: 6 }]} onSubmit={async (v, once) => { await post("/locations", { ...v, kind: "locality", city: win.data.name }, { once }); await again(); }} />
      <FormDialog {...win.is("town-branch")} title={`Who looks after ${win.data?.name}?`} note="Enquiries and listings from there go to this branch." edit initial={{ branch_id: win.data?.branch_id }} fields={[{ name: "branch_id", label: "Branch", type: "select", empty: "Head office", options: (branches.data || []).filter((b) => b.active !== false).map((b) => [b.id, b.name]), full: true }]} onSubmit={async (v) => { await patch(`/locations/${win.data.id}`, v); await again(); }} />
      <Modal {...win.is("locality")} title={`${win.data?.name}, ${win.data?.town}`} note={win.data?.active === false ? "Hidden from the website" : `${num(win.data?.listings)} on the website`}>
        {win.data?.intro && <p className="mb-4 text-sm text-slate-600">{win.data.intro}</p>}
        <div className="flex flex-wrap gap-2">{win.data && <><a className="btn-line btn-sm" href={page(placeUrl(win.data.town || "", win.data.name))} target="_blank" rel="noreferrer">Its page</a><button type="button" className="btn-line btn-sm" onClick={() => { win.close(); intro(win.data, win.data.town); }}>{win.data.intro ? "Text of its page" : "Write a text"}</button><button type="button" className="btn-line btn-sm" onClick={() => { win.close(); rename(win.data); }}>Rename</button><button type="button" className="btn-line btn-sm" onClick={() => { win.close(); show(win.data); }}>{win.data.active === false ? "Show on the website" : "Hide from the website"}</button></>}</div>
      </Modal>
    </div>
  );
}
