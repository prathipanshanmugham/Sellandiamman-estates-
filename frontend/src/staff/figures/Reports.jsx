import { FileDown } from "lucide-react";
import { openFile } from "../../shared/api";
import { label } from "../../shared/format";
import { useFilters, useGet } from "../../shared/load";
import { Do, Filters, Load, PageHeader } from "../../shared/view";
import { Period } from "./period";

const ABOUT = {
  leads: ["Enquiries", "Everyone who asked, where from, and how it ended"], deals: ["Deals", "Prices, commission and our part of it"], invoices: ["Invoices", "What we billed, with GST, and what was paid"], ledger: ["Ledger", "Every entry in and out, for the accountant"], rent: ["Rent received", "Receipts, month by month"], leases: ["Leases", "Rent, deposit and what is unpaid"],
  bookings: ["Short stays", "Bookings with platform fees and the owner's part"], work_orders: ["Repairs", "Cost, vendor, and who pays"], properties: ["Properties", "Every listing and its status"], expenses: ["Expenses", "By kind, with GST"], owner_statements: ["Owner statements", "What was paid out to owners"], customers: ["Customers", "Contacts, and who agreed to get offers"], investments: ["Investments", "Money from investors"],
};

export default function Reports() {
  const [f, set] = useFilters({ frm: "", to: "" });
  const g = useGet("/reports");
  return (
    <div>
      <PageHeader title="Reports" sub="Lists for Excel or your accountant. The branch chosen at the top applies." />
      <Filters><Period frm={f.frm} to={f.to} onChange={set} /></Filters>
      <p className="mb-3 text-sm text-slate-600">{f.frm ? "Only what falls between these dates." : "Without dates, a report holds everything."}{(f.frm || f.to) && <button type="button" className="ml-2 underline" onClick={() => set({ frm: "", to: "" })}>All dates</button>}</p>
      <Load of={g}>{(list) => <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{list.map((r) => { const [name, what] = ABOUT[r.name] || [label(r.name), r.columns.map(label).join(", ")]; return (
        <li key={r.name} className="panel flex items-start gap-3 p-4"><div className="min-w-0 flex-1"><p className="font-heading font-semibold">{name}</p><p className="mt-0.5 text-sm text-slate-600">{what}</p></div><Do className="btn-line btn-sm" onClick={() => openFile(`/reports/${r.name}.csv`, { frm: f.frm, to: f.to }, name)} aria-label={`Download ${name}`} data-testid={`report-${r.name}`}><FileDown size={15} /><span>Get it</span></Do></li>); })}</ul>}</Load>
    </div>
  );
}
