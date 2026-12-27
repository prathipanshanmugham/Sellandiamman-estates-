import { useParams } from "react-router-dom";
import { openFile, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDate, fmtDateTime, inr, label, options, phoneText } from "../../shared/format";
import { useGet, useShared } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Facts, History, Line, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { Link } from "react-router-dom";
import { ContactButtons } from "../../shared/contact";
import { DocsPanel } from "../parts/Documents";
import { LoginsPanel } from "../parts/Logins";
import { customerBody, customerFields } from "./Customers";

const ID_TYPES = options([["aadhaar", "Aadhaar"], ["pan", "PAN"], ["passport", "Passport"], ["voter_id", "Voter ID"], ["driving_licence", "Driving licence"], ["gst", "GST certificate"], ["other", "Other"]]);

export default function CustomerDetail() {
  const { id } = useParams();
  return <Customer key={id} id={id} />;
}

function Customer({ id }) {
  const { can, user } = useAuth();
  const { ask, notice } = useDialog();
  const branches = useShared("/branches", []);
  const g = useGet(`/customers/${id}`);
  const win = useWindow();
  const save = (path, body, said, how = patch) => act(async () => { const r = await how(`/customers/${id}${path}`, body); await g.reload(); return r; }, said);
  return (
    <Load of={g} what="This customer" back="/erp/customers">{(c) => {
      const w = can("customers", "w") && !c.anonymised;
      const note = async () => { const text = await ask({ title: "Add a note", label: "Note", type: "textarea", okLabel: "Add" }); if (text) save("/notes", { text }, "Note added", post); };
      const forget = async () => {
        const reason = await ask({ title: "Remove this person's data?", body: "Only when the customer asks for it. Name, number, email and address are removed on every enquiry. Accounts keep what the law asks for. This cannot be undone.", label: "How did they ask?", okLabel: "Remove the data", tone: "danger" });
        const r = reason && await save("/anonymise", { confirm: true, reason }, "Personal data removed", post);
        if (r?.kept?.length) notice({ title: "Kept for the accounts", body: Array.isArray(r.kept) ? r.kept.join("\n") : String(r.kept) });
      };
      const own = (rows, title, one) => rows?.length > 0 && <Section title={title}>{rows.map(one)}</Section>;
      return (
        <div className="space-y-4 sm:space-y-6" data-testid="customer-detail">
          <PageHeader back={["/erp/customers", "Customers"]} title={c.name} sub={<>{c.code}{c.phone && ` · ${phoneText(c.phone)}`}{c.types?.length > 0 && ` · ${c.types.map(label).join(", ")}`}{c.organization && ` · ${c.organization}`}</>}>
            {!c.anonymised && <ContactButtons phone={c.phone} email={c.email} text={`Hello ${c.name}, this is Sellandiamman Estates.`} />}
            {w && <button type="button" className="btn-line btn-sm" onClick={note} data-testid="customer-note-btn">Add a note</button>}
            {w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("edit")} data-testid="edit-customer-btn">Edit</button>}
            <More items={[w && ["Consent to messages", () => win.open("consent")], w && ["KYC", () => win.open("kyc")], can("customers", "e") && ["Everything we hold (file)", () => openFile(`/customers/${id}/data.json`, null, c.name)], can("customers", "a") && !c.anonymised && ["Remove personal data", forget, { danger: true }]]} />
          </PageHeader>
          {c.merged_into && <p className="panel bg-amber-50 p-3 text-sm">This record was merged. <Link className="font-semibold underline" to={`/erp/customers/${c.merged_into}`}>Open the one that is used now</Link></p>}
          <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-[1.2fr_1fr]">
            <div className="min-w-0 space-y-4 sm:space-y-6">
              <Section title="Details">
                <Facts items={[["Mobile", phoneText(c.phone)], c.alt_phone && ["Second number", phoneText(c.alt_phone)], ["Email", c.email], ["Town", [c.locality, c.city].filter(Boolean).join(", ")], c.address && ["Address", c.address], ["Speaks", label(c.language)], ["Prefers", label(c.preferred_contact)], ["Looked after by", c.rm_name], ["Branch", branches.find((b) => b.id === c.branch_id)?.name], c.gstin && ["GSTIN", c.gstin], c.tags?.length > 0 && ["Tags", c.tags.join(", ")], ["Customer since", fmtDate(c.created_at)]]} />
                {c.notes && <p className="mt-4 whitespace-pre-line border-t border-slate-100 pt-3 text-sm text-slate-700">{c.notes}</p>}
                <div className="mt-4 grid gap-3 border-t border-slate-100 pt-3 text-sm sm:grid-cols-2">
                  <p>Offers and updates: <b>{c.consent?.marketing ? "agreed" : "not agreed"}</b>{c.consent?.whatsapp && ", on WhatsApp too"}</p>
                  <p className="flex items-center gap-2">KYC: <Badge v={c.kyc?.status || "not_started"} />{c.kyc?.id_type && <span className="text-xs text-slate-500">{ID_TYPES.find((x) => x.value === c.kyc.id_type)?.label} ending {c.kyc.id_last4}</span>}</p>
                </div>
              </Section>
              {own(c.leads, "Enquiries", (x) => <Line key={x.id} to={can("leads") ? `/erp/leads/${x.id}` : undefined} title={x.requirements || label(x.interest)} sub={`${x.code} · ${fmtDate(x.created_at)}`} right={<Badge v={x.stage} />} />)}
              {own(c.deals, "Deals", (x) => <Line key={x.id} to={can("deals") ? `/erp/deals/${x.id}` : undefined} title={x.title} sub={x.code} right={<Badge v={x.stage} />} />)}
              {own(c.leases, "Homes and shops they rent", (x) => <Line key={x.id} to={can("leases") ? `/erp/leases/${x.id}` : undefined} title={x.property_title} sub={`${x.code} · ${inr(x.rent)} a month`} right={<Badge v={x.status} />} />)}
              {c.owner && <Section title="As an owner"><Line to={can("owners") ? `/erp/owners/${c.owner.id}` : undefined} title={`Owner record ${c.owner.code || ""}`} sub={c.owner.properties != null ? `${c.owner.properties} properties` : undefined} /></Section>}
              {c.investor && <Section title="As an investor"><Line to={can("investors") ? `/erp/investors/${c.investor.id}` : undefined} title={`Investor record ${c.investor.code || ""}`} /></Section>}
              {own(c.bookings, "Stays", (x) => <Line key={x.id} to={can("shortstay") ? `/erp/short-stay?booking=${x.id}` : undefined} title={x.property_title} sub={`${fmtDate(x.check_in)} to ${fmtDate(x.check_out)}`} right={<Badge v={x.status} />} />)}
              {own(c.tickets, "Service requests", (x) => <Line key={x.id} to={can("maintenance") ? `/erp/tickets/${x.id}` : undefined} title={x.title} sub={`${x.code} · ${fmtDate(x.created_at)}`} right={<Badge v={x.status} />} />)}
              <DocsPanel kind="customer" id={c.id} />
            </div>
            <div className="min-w-0 space-y-4 sm:space-y-6">
              {c.login_types && !c.anonymised && <LoginsPanel logins={(c.logins || []).map((u) => ({ ...u, can_manage: u.can_manage }))} kinds={c.login_types.filter((t) => !(c.logins || []).some((u) => u.role === t.type))} canManage={c.login_types.some((t) => t.ok) || (c.logins || []).some((u) => u.can_manage)} customerId={id} email={c.email} name={c.name} note="One login for each thing they are to us; they can switch between them." create={(v, once) => post(`/customers/${id}/logins`, v, { once })} onChange={g.reload} />}
              <Section title="Everything so far"><History items={c.timeline.map((t, i) => ({ id: i, text: t.link ? <Link className="hover:underline" to={t.link}>{t.title}</Link> : t.title, meta: `${label(t.kind)} · ${t.at?.length > 10 ? fmtDateTime(t.at) : fmtDate(t.at)}` }))} /></Section>
              {c.consent_history?.length > 0 && <Section title="Consent over time"><History items={[...c.consent_history].reverse().map((h) => ({ text: `Offers: ${h.marketing ? "yes" : "no"}. WhatsApp: ${h.whatsapp ? "yes" : "no"}.`, meta: `${h.by || "Website"} · ${h.method || ""} · ${fmtDateTime(h.at)}` }))} /></Section>}
            </div>
          </div>
          <FormDialog {...win.is("edit")} title="Edit the customer" wide edit fields={customerFields(branches, user.role === "sales_agent").map((x) => (x.name === "rm_id" ? { ...x, text: c.rm_name } : x))} initial={{ ...c, tags: (c.tags || []).join(", "), types: c.types || [] }} onSubmit={async (v) => { await patch(`/customers/${id}`, customerBody(v)); await g.reload(); }} />
          <FormDialog {...win.is("consent")} title="What they agreed to" initial={{ marketing: !!c.consent?.marketing, whatsapp: !!c.consent?.whatsapp, method: "phone call" }} fields={[{ name: "marketing", label: "Offers and updates", type: "checkbox" }, { name: "whatsapp", label: "Messages on WhatsApp", type: "checkbox" }, { name: "method", label: "How they told us", required: true, full: true }]} onSubmit={async (v) => { await patch(`/customers/${id}/consent`, { marketing: !!v.marketing, whatsapp: !!v.whatsapp, method: v.method }); await g.reload(); }} />
          <FormDialog {...win.is("kyc")} title="KYC" note="Keep the copy under Documents, as KYC. Only the last four characters are written here." initial={{ status: c.kyc?.status || "not_started", id_type: c.kyc?.id_type, id_last4: c.kyc?.id_last4, note: c.kyc?.note }}
            fields={[{ name: "status", label: "Status", type: "select", required: true, options: [["not_started", "Not started"], ["pending", "Waiting to be checked"], ...(c.can_verify_kyc || c.kyc?.status === "verified" ? [["verified", "Verified"]] : []), ["rejected", "Refused"]], hint: c.can_verify_kyc ? "" : "A manager marks it as verified." }, { name: "id_type", label: "Document", type: "select", options: ID_TYPES }, { name: "id_last4", label: "Last 4 characters", max: 4 }, { name: "note", label: "Note" }]} onSubmit={async (v) => { await patch(`/customers/${id}/kyc`, v); await g.reload(); }} />
        </div>
      );
    }}</Load>
  );
}
