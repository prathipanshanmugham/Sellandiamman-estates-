import { Mail, MessageCircle, Phone } from "lucide-react";
import { telLink, waLink } from "../../shared/links";

/** Call, WhatsApp and email, as buttons in a record's heading. */
export function ContactButtons({ phone, email, text }) {
  const wa = waLink(phone, text);
  return <>
    {phone && <a className="btn-line btn-sm" href={telLink(phone)}><Phone size={14} />Call</a>}
    {wa && <a className="btn-line btn-sm" href={wa} target="_blank" rel="noopener noreferrer"><MessageCircle size={14} />WhatsApp</a>}
    {email && <a className="btn-line btn-sm" href={`mailto:${email}`}><Mail size={14} />Email</a>}
  </>;
}
