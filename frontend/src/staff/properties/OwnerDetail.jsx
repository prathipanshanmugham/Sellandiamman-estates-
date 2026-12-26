import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { patch, post } from "../../shared/api";
import { FormDialog, useWindow } from "../../shared/form";
import { addMonths, fmtDate, fmtMonth, inr, label, phoneText, thisMonth } from "../../shared/format";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Facts, Line, Load, PageHeader, Section } from "../../shared/view";
import { More } from "../../shared/ui/more";
import { ContactButtons } from "../../shared/contact";
import { AgreementsPanel } from "../parts/Agreements";
import { DocsPanel } from "../parts/Documents";
import { LoginsPanel } from "../parts/Logins";
import { PayoutBadge } from "../../shared/statement";
import { OwnerStatement } from "../parts/Statement";
import { STATUS } from "./choices";
import { OWNER_KIND, ownerFields } from "./Owners";

export default function OwnerDetail() {
  const { id } = useParams();
  return <Owner key={id} id={id} />;
}

function Owner({ id }) {
  const { can } = useAuth();
  const g = useGet(`/owners/${id}`);
  const win = useWindow();
  const [month, setMonth] = useState(addMonths(thisMonth(), -1));
  const w = can("owners", "w");
  return (
    <Load of={g} what="This owner" back="/erp/owners">{(o) => (
      <div className="space-y-4 sm:space-y-6" data-testid="owner-detail">
        <PageHeader back={["/erp/owners", "Owners"]} title={o.name} sub={`${o.code} · ${phoneText(o.phone)}`}>
          <ContactButtons phone={o.phone} email={o.email} text={`Hello ${o.name}, this is Sellandiamman Estates.`} />
          {w && <button type="button" className="btn-line btn-sm" onClick={() => win.open("edit")} data-testid="edit-owner-btn">Edit</button>}
          <More items={[can("properties", "w") && ["Add a property of theirs", null, { to: `/erp/properties/new?owner=${id}` }], o.customer_id && can("customers") && ["Customer record", null, { to: `/erp/customers/${o.customer_id}` }], can("agreements", "w") && ["Make an agreement", null, { to: `/erp/agreements/new?owner=${id}` }]]} />
        </PageHeader>
        <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-2">
          <div className="min-w-0 space-y-4 sm:space-y-6">
            <Section title="Details"><Facts items={[["Mobile", phoneText(o.phone)], ["Email", o.email], ["Is a", OWNER_KIND.find((k) => k.value === o.kind)?.label], ["Lives abroad", o.is_nri ? "Yes" : "No"], ["Prefers", label(o.preferred_contact)], o.representative_name && ["Acts for them", `${o.representative_name}${o.representative_phone ? `, ${phoneText(o.representative_phone)}` : ""}`], o.address && ["Address", o.address]]} />{o.notes && <p className="mt-4 whitespace-pre-line border-t border-slate-100 pt-3 text-sm text-slate-700">{o.notes}</p>}</Section>
            <Section title={`Properties (${o.properties.length})`}>{o.properties.map((p) => <Line key={p.id} to={can("properties") ? `/erp/properties/${p.id}` : undefined} title={p.title} sub={`${p.code} · ${p.locality}, ${p.city}${["rent", "lease"].includes(p.transaction) ? ` · ${p.occupancy === "occupied" ? "let" : "empty"}` : ""}`} right={<Badge v={p.status} text={STATUS[p.status]} />} />)}{!o.properties.length && <p className="text-sm text-slate-500">None yet.</p>}</Section>
            {o.leases.length > 0 && <Section title="Let at the moment">{o.leases.map((l) => <Line key={l.id} to={`/erp/leases/${l.id}`} title={l.tenant_name} sub={`${l.property_title} · until ${fmtDate(l.end_date)}`} right={inr(l.rent)} />)}</Section>}
            <LoginsPanel logins={o.portal_users.map((u) => ({ ...u, role: "owner" }))} canManage={o.can_manage_login} customerId={o.customer_id} name={o.name} email={o.email} note="They see their properties, rent, statements, bills and repairs." create={(v, once) => post(`/owners/${id}/portal-invite`, v, { once })} onChange={g.reload} />
            <DocsPanel kind="owner" id={id} />
              <AgreementsPanel kind="owner" id={id} />
          </div>
          {(can("leases") || can("finance")) && <div className="min-w-0 space-y-4 sm:space-y-6">
            <Section title="Statement" testid="owner-statement-section" actions={<input type="month" className="inp !w-auto !py-1.5" value={month} max={thisMonth()} onChange={(e) => e.target.value && setMonth(e.target.value)} aria-label="Month" data-testid="statement-month-input" />}>
              <OwnerStatement key={month} ownerId={id} ownerName={o.name} month={month} onDone={g.reload} />
            </Section>
            {o.statements.length > 0 && <Section title="Earlier statements">{o.statements.map((s) => <Line key={s.id} onClick={() => { setMonth(s.month); window.scrollTo({ top: 0, behavior: "smooth" }); }} title={fmtMonth(s.month)} sub={s.code} right={<span className="flex flex-col items-end gap-1"><span className="tabular">{inr(s.net_payable)}</span><PayoutBadge s={s} /></span>} />)}{can("finance") && <Link to="/erp/statements?tab=to-pay" className="tap mt-2 inline-block text-sm underline">All payouts</Link>}</Section>}
          </div>}
        </div>
        <FormDialog {...win.is("edit")} title="Edit the owner" edit fields={ownerFields} initial={o} onSubmit={async (v) => { await patch(`/owners/${id}`, v); await g.reload(); }} />
      </div>)}</Load>
  );
}
