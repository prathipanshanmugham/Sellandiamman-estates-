// What the investor pages share: words, forms and the payment windows.
import { post } from "../../shared/api";
import { FormDialog } from "../../shared/form";
import { inr, options, payOptions, today } from "../../shared/format";
import { Badge } from "../../shared/view";
import { PhotoPick } from "../website/parts";

export const pct = (v) => (v == null ? "-" : `${Math.round(v * 10) / 10}%`);
export const KINDS = options([["individual", "One person"], ["huf", "HUF"], ["company", "Company or LLP"], ["nri", "NRI"], ["trust", "Trust"]]);
export const PROJECT_KINDS = options([["rental_income", "Rental income"], ["commercial_lease", "Commercial lease"], ["short_stay", "Short stays"], ["land_bank", "Land"], ["development", "Building project"]]);
export const PROJECT_STATUS = options([["open", "Taking money"], ["funded", "Fully funded"], ["operating", "Running"], ["exiting", "Being sold"], ["exited", "Closed"]]);
export const PAYOUTS = options([["rental_income", "Rental income"], ["profit_share", "Share of profit"], ["interest", "Interest"], ["capital_return", "Capital given back"]]);
export const word = (list, v) => list.find((x) => x.value === v)?.label || v;
export const KycBadge = ({ i }) => <Badge v={i.kyc_status} tone={i.kyc_status === "verified" ? "green" : i.kyc_status === "rejected" ? "red" : "amber"} text={{ verified: "KYC done", rejected: "KYC refused" }[i.kyc_status] || "KYC to do"} />;
export const ProjectBadge = ({ p }) => <Badge v={p.status} tone={{ open: "blue", funded: "green", operating: "green", exiting: "amber" }[p.status] || "grey"} text={word(PROJECT_STATUS, p.status)} />;

export const investorFields = (extra = []) => [
  { name: "name", label: "Name", required: true, max: 120 }, { name: "phone", label: "Mobile", type: "tel", required: true }, { name: "email", label: "Email", type: "email", hint: "Needed for their login" },
  { name: "kind", label: "Kind", type: "select", required: true, options: KINDS }, { name: "city", label: "Town or country", max: 60 }, { name: "pan_last4", label: "PAN, last 4 only", max: 4 },
  { name: "rm_id", label: "Who looks after them", type: "find", kind: "staff" }, ...extra, { name: "notes", label: "Notes", type: "textarea", max: 2000 },
];
export const projectFields = (branches) => [
  { name: "name", label: "Name", required: true, full: true, min: 3, max: 120 }, { name: "kind", label: "Kind", type: "select", required: true, options: PROJECT_KINDS }, { name: "status", label: "Status", type: "select", required: true, options: PROJECT_STATUS },
  { name: "city", label: "Town", required: true, max: 60 }, { name: "locality", label: "Area", max: 80 }, { name: "target_raise", label: "Money to raise", type: "money", required: true, min: 1 }, { name: "min_ticket", label: "Least from one investor", type: "money", min: 0 },
  { name: "expected_yield_pct", label: "Expected payout a year, %", type: "number", min: 0, max: 100 }, { name: "target_irr_pct", label: "Expected return a year in all, %", type: "number", min: 0, max: 100 }, { name: "start_date", label: "Starts on", type: "date", required: true }, { name: "horizon_months", label: "Runs for, months", type: "number", required: true, min: 1, max: 600, step: 1 },
  branches.length > 1 && { name: "branch_id", label: "Branch", type: "select", options: branches.map((b) => [b.id, b.name]) }, { name: "description", label: "About it, shown to its investors", type: "textarea", max: 5000 },
].filter(Boolean);

/** The photo of a project, chosen like the photos of the website. */
export const CoverPick = ({ v, change }) => <div><p className="lbl">Photo</p><PhotoPick value={v.cover_image} onChange={(cover_image) => change({ cover_image })} /></div>;

/** Money received from an investor. Give the investor or the project when one of them is known. */
export function MoneyIn({ open, onClose, investor, project, onDone }) {
  return (
    <FormDialog open={open} onClose={onClose} title="Record money received" note={investor?.name || project?.name} initial={{ investor_id: investor?.id || null, project_id: project?.id || null, date: today(), method: "bank_transfer" }}
      fields={[!investor && { name: "investor_id", label: "Investor", type: "find", kind: "investor", required: true, full: true }, !project && { name: "project_id", label: "Project", type: "find", kind: "project", required: true, full: true, only: (p) => !["exiting", "exited"].includes(p.status) }, { name: "amount", label: "Amount", type: "money", required: true, min: project?.min_ticket || 1, hint: project?.min_ticket ? `At least ${inr(project.min_ticket)}` : "" }, { name: "date", label: "Received on", type: "date", required: true, max: today() }, { name: "method", label: "How", type: "select", required: true, options: [...payOptions().filter((o) => o.value !== "cash"), { value: "other", label: "Other" }] }, { name: "reference", label: "Bank reference", required: true, max: 80 }, { name: "notes", label: "Note", type: "textarea", rows: 2, max: 500 }].filter(Boolean)}
      onSubmit={async (v, once) => { await post("/investments", { ...(investor && { investor_id: investor.id }), ...(project && { project_id: project.id }), ...v }, { once }); onDone(); }}>{() => <p className="text-sm text-slate-600">It is kept in the investors&apos; ledger, apart from our own money.</p>}</FormDialog>
  );
}
