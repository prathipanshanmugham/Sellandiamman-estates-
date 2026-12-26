import { fmtDate } from "../../shared/format";
import { useGet } from "../../shared/load";
import { Markdown } from "../../shared/markdown";
import { Load } from "../../shared/view";
import { Empty, Title } from "../parts";

export default function Updates() {
  const g = useGet("/investor/updates");
  return <div><Title sub="From the projects you are part of">News</Title><Load of={g} what="The news">{(rows) => (rows.length ? <div className="space-y-4">{rows.map((u) => <article key={u.id} className="panel p-4 sm:p-6" data-testid="investor-update"><p className="text-xs text-slate-500">{[u.project_name, fmtDate(u.at)].filter(Boolean).join(" · ")}</p><h2 className="mt-1 font-heading text-lg font-semibold">{u.title}</h2><Markdown text={u.body} className="prose-article mt-1 !text-sm [&_h2]:!mb-1 [&_h2]:!mt-5 [&_h2]:!text-base [&_h3]:!mt-4 [&_h3]:!text-sm [&_p]:!my-2" /></article>)}</div> : <Empty>No news yet.</Empty>)}</Load></div>;
}
