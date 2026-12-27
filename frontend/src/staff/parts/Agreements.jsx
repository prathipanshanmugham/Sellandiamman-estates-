import { Link } from "react-router-dom";
import { fmtDate } from "../../shared/format";
import { useSubList } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Badge, Line, Pager, Section } from "../../shared/view";

export const STATE = { draft: ["grey", "Draft"], final: ["blue", "Final"], signed: ["green", "Signed"] };
export const AgreementBadge = ({ a, testid }) => <Badge v={a.status} tone={STATE[a.status]?.[0]} text={STATE[a.status]?.[1]} testid={testid} />;

/** The agreements made for a lease, deal, owner or property. */
export function AgreementsPanel({ kind, id }) {
  const { can } = useAuth();
  const list = useSubList("/agreements", { entity_type: kind, entity_id: id, limit: 10 }, { skip: !can("agreements") });
  if (!can("agreements") || (!list.rows.length && !can("agreements", "w"))) return null;
  return (
    <Section title="Agreements" actions={can("agreements", "w") && <Link className="btn-line btn-sm" to={`/erp/agreements/new?${kind}=${id}`}>Make one</Link>}>
      {list.rows.map((a) => <Line key={a.id} to={`/erp/agreements/${a.id}`} title={a.title} sub={`${a.code} · ${fmtDate(a.updated_at || a.created_at)}`} right={<AgreementBadge a={a} />} />)}
      {!list.rows.length && <p className="text-sm text-slate-500">{list.loading ? "Loading…" : "None yet."}</p>}
      <Pager list={list} />
    </Section>
  );
}
