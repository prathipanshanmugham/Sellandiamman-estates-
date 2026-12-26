import { del, patch, post } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { FormDialog, useWindow } from "../../shared/form";
import { fmtDate, inr, options, today } from "../../shared/format";
import { copyText } from "../../shared/links";
import { useGet } from "../../shared/load";
import { SITE_URL } from "../../shared/base";
import { useAuth } from "../../shared/session";
import { Badge, DataTable, PageHeader } from "../../shared/view";
import { More } from "../../shared/ui/more";

const CHANNELS = options([["social", "Facebook, Instagram"], ["search_ads", "Google ads"], ["whatsapp", "WhatsApp"], ["print", "Paper, banners"], ["portal", "Property portals"], ["referral", "Someone who sends people"], ["other", "Something else"]]);
const channel = (c) => CHANNELS.find((x) => x.value === c)?.label || c || "-";
const linkOf = (c) => `${SITE_URL}/?utm_source=${encodeURIComponent(c.channel || "campaign")}&utm_campaign=${encodeURIComponent(c.code)}`;

export default function Campaigns() {
  const { can } = useAuth();
  const { confirm } = useDialog();
  const win = useWindow();
  const g = useGet("/campaigns");
  const w = can("cms", "w");
  const fields = [{ name: "name", label: "Name", required: true, max: 120 }, { name: "channel", label: "Where", type: "select", options: CHANNELS }, { name: "budget", label: "Money for it", type: "money", min: 0 }, { name: "start_date", label: "From", type: "date" }, { name: "end_date", label: "To", type: "date" }];
  const copy = (c) => act(async () => { if (!await copyText(linkOf(c))) throw new Error("The link could not be copied."); }, "Link copied. Use it in the advertisement.");
  const remove = async (c) => { if (await confirm({ title: `Delete ${c.name}?`, okLabel: "Delete it", tone: "danger" })) act(async () => { await del(`/campaigns/${c.id}`); g.reload(); }, "Deleted"); };
  return (
    <div>
      <PageHeader title="Campaigns" sub="Put the campaign's own link in an advertisement. Enquiries that come through it are counted here.">{w && <button type="button" className="btn-dark" onClick={() => win.open("new")} data-testid="new-campaign-btn">New campaign</button>}</PageHeader>
      <DataTable testid="campaigns-table" list={{ rows: g.data || [], error: g.error, reload: g.reload, loading: g.loading, total: g.data?.length || 0, page: 1, pages: 1 }} empty="No campaigns yet." columns={[
        { key: "code", label: "Code", m: "top" }, { key: "name", label: "Campaign", m: "title" }, { key: "channel", label: "Where", render: (c) => channel(c.channel) }, { key: "start_date", label: "When", render: (c) => (c.start_date ? `${fmtDate(c.start_date)}${c.end_date ? ` to ${fmtDate(c.end_date)}` : ""}` : "-") }, { key: "budget", label: "Money", right: true, render: (c) => inr(c.budget) },
        { key: "leads", label: "Enquiries", right: true }, { key: "won", label: "Won", right: true }, { key: "each", label: "Cost of one enquiry", right: true, render: (c) => (c.leads && c.budget ? inr(Math.round(c.budget / c.leads)) : "-") },
        { key: "do", label: "", m: "badge", render: (c) => <span className="inline-flex items-center gap-1.5"><Badge v="x" tone={c.active !== false && !(c.end_date && c.end_date < today()) ? "green" : "grey"} text={c.active !== false && !(c.end_date && c.end_date < today()) ? "Running" : "Over"} /><More name="" items={[["Copy its link", () => copy(c)], w && ["Edit", () => win.open("edit", c)], w && [c.active === false ? "Start it again" : "Switch it off", () => act(async () => { await patch(`/campaigns/${c.id}`, { active: c.active === false }); g.reload(); }, "Done")], w && !c.leads && ["Delete", () => remove(c), { danger: true }]]} /></span> }]} />
      <FormDialog {...win.is("new")} title="New campaign" initial={{ channel: "social", start_date: today() }} fields={[...fields, { name: "code", label: "Code", required: true, max: 40, placeholder: "pongal-2027", hint: "Letters, numbers and - only. It goes into the link and cannot be changed later." }]} onSubmit={async (v, once) => { await post("/campaigns", v, { once }); g.reload(); }} />
      <FormDialog {...win.is("edit")} title="Edit the campaign" edit initial={win.data || {}} fields={fields} onSubmit={async (v) => { await patch(`/campaigns/${win.data.id}`, "budget" in v ? { ...v, budget: v.budget || 0 } : v); g.reload(); }} />
    </div>
  );
}
