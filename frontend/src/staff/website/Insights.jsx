import { useNavigate } from "react-router-dom";
import { post } from "../../shared/api";
import { FormDialog } from "../../shared/form";
import { fmtDate, fmtDateTime } from "../../shared/format";
import { useListPage } from "../../shared/load";
import { postKind, POST_KINDS } from "../../shared/posts";
import { useAuth } from "../../shared/session";
import { Badge, Chips, DataTable, Filters, PageHeader, Pick, SearchBox } from "../../shared/view";

export const AUDIENCE = [{ value: "public", label: "Everyone, on the website" }, { value: "investors", label: "Only investors, in their portal" }];
export const PostBadge = ({ p, testid }) => <Badge v={p.status} testid={testid} tone={{ published: "green", scheduled: "blue" }[p.status] || "grey"} text={{ published: "Published", scheduled: "Planned", draft: "Draft" }[p.status]} />;

export default function Insights() {
  const nav = useNavigate();
  const { can } = useAuth();
  const { f, set, list } = useListPage("/posts", { q: "", status: "", category: "", new: "" }, { ui: ["new"] });
  return (
    <div>
      <PageHeader title="Insights" sub="Articles for the website and for investors.">{can("cms", "w") && <button type="button" className="btn-dark" onClick={() => set({ new: "1" })} data-testid="new-post-btn">New article</button>}</PageHeader>
      <Chips value={f.status} onChange={(status) => set({ status })} testid="post-status-filter" items={[["", "All"], ["published", "Published"], ["scheduled", "Planned"], ["draft", "Drafts"]]} />
      <Filters><SearchBox value={f.q} onChange={(q) => set({ q })} placeholder="Title, summary or word" /><Pick all="Every kind" value={f.category} onChange={(category) => set({ category })} options={POST_KINDS} /></Filters>
      <DataTable list={list} testid="posts-table" to={(p) => `/erp/insights/${p.id}`} empty="No articles here." columns={[
        { key: "title", label: "Title", m: "title" }, { key: "category", label: "Kind", m: "top", render: (p) => postKind(p.category) }, { key: "audience", label: "For", render: (p) => (p.audience === "investors" ? "Investors" : "Everyone") }, { key: "author_name", label: "By" }, { key: "updated_at", label: "Changed", render: (p) => fmtDate(p.updated_at) },
        { key: "status", label: "Status", m: "badge", render: (p) => <><PostBadge p={p} />{p.status === "scheduled" && <span className="mt-0.5 block text-xs text-slate-500">{fmtDateTime(p.publish_at)}</span>}</> }]} />
      <FormDialog open={!!f.new} onClose={() => set({ new: "", page: f.page })} title="New article" note="It stays a draft until you publish it." submitLabel="Start writing" initial={{ category: "market_update", audience: "public" }}
        fields={[{ name: "title", label: "Title", required: true, full: true, max: 160 }, { name: "category", label: "Kind", type: "select", required: true, options: POST_KINDS }, { name: "audience", label: "Who can read it", type: "select", required: true, options: AUDIENCE }]}
        onSubmit={async (v, once) => { const p = await post("/posts", { ...v, body: "Write the first lines here.\n\n## A heading\n\nWrite on here." }, { once }); nav(`/erp/insights/${p.id}`); }} />
    </div>
  );
}
