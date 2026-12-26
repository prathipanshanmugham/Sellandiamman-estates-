import { Mail, MessageCircle, Phone } from "lucide-react";
import { initials } from "../../shared/format";
import { telLink, waLink } from "../../shared/links";

export function Avatar({ p, size = 40 }) {
  const box = { width: size, height: size };
  return p.photo ? <img src={p.photo} alt="" className="shrink-0 rounded-full object-cover" style={box} /> : <span className="flex shrink-0 items-center justify-center rounded-full bg-slate-900 font-heading text-sm font-semibold text-white" style={box} aria-hidden="true">{initials(p.name)}</span>;
}

/** Call, WhatsApp and email as three small round buttons. */
export function Reach({ p, className = "" }) {
  const wa = waLink(p.whatsapp || p.phone, `Hello ${p.name.split(" ")[0]},`);
  const cls = "flex h-9 w-9 items-center justify-center rounded-full text-slate-600 hover:bg-slate-100 hover:text-slate-900";
  return (
    <span className={`flex ${className}`}>
      {p.phone && <a href={telLink(p.phone)} className={cls} aria-label={`Call ${p.name}`} title={p.phone}><Phone size={15} /></a>}
      {wa && <a href={wa} target="_blank" rel="noopener noreferrer" className={cls} aria-label={`WhatsApp ${p.name}`}><MessageCircle size={15} /></a>}
      {p.email && <a href={`mailto:${p.email}`} className={cls} aria-label={`Email ${p.name}`} title={p.email}><Mail size={15} /></a>}
    </span>
  );
}
