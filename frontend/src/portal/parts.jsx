import { ContactButtons } from "../shared/contact";
import { photo } from "../shared/links";
import { Section } from "../shared/view";

export const Title = ({ children, sub, action }) => <div className="mb-5 flex flex-wrap items-end justify-between gap-3"><div className="min-w-0"><h1 className="break-words font-heading text-2xl font-semibold" data-testid="page-title">{children}</h1>{sub && <p className="mt-1 max-w-2xl text-sm text-slate-600">{sub}</p>}</div>{action}</div>;
export const Empty = ({ children }) => <div className="panel p-6 text-sm text-slate-600">{children}</div>;
/** The picture beside a home; nothing at all when there is none. */
export const Pic = ({ src, className = "" }) => (src ? <img src={photo(src, 960)} alt="" className={`bg-slate-100 object-cover ${className}`} loading="lazy" /> : null);

/** The person at Sellandiamman to turn to. */
export function Person({ p, title, text }) {
  if (!p) return null;
  return <Section title={title}><p className="font-medium">{p.name}</p>{p.designation && <p className="text-xs text-slate-500">{p.designation}</p>}<div className="mt-3 flex flex-wrap gap-2"><ContactButtons phone={p.whatsapp && !p.phone ? p.whatsapp : p.phone} email={p.email} text={text} /></div></Section>;
}
