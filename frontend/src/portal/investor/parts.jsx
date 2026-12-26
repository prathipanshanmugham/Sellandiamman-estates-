import { fmtDate, inr } from "../../shared/format";
import { PAYOUTS, word } from "../../shared/projects";
import { DataTable } from "../../shared/view";

export const PayoutTable = ({ rows, project = true, testid }) => <DataTable testid={testid} rows={rows} empty="No payouts yet." columns={[project ? { key: "project_name", label: "Project", m: "title" } : { key: "kind", label: "What for", m: "title", render: (x) => word(PAYOUTS, x.kind) }, { key: "date", label: "Date", m: "top", render: (x) => fmtDate(x.date) }, project && { key: "kind", label: "What for", render: (x) => word(PAYOUTS, x.kind) }, { key: "period", label: "For", render: (x) => x.period || "-" }, { key: "gross", label: "Before TDS", right: true, render: (x) => inr(x.gross) }, { key: "tds", label: "TDS", right: true, render: (x) => inr(x.tds) }, { key: "net", label: "Paid to you", right: true, render: (x) => <b>{inr(x.net)}</b> }, { key: "reference", label: "Bank reference", render: (x) => x.reference || "-" }]} />;
