// Send a listing or an article to someone: WhatsApp, a copied link, the phone's own share window, and more.
import { useState } from "react";
import { Check, Facebook, FileDown, Link2, Linkedin, MessageCircle, Share2 } from "lucide-react";
import { openFile } from "./api";
import { act } from "./dialogs";
import { copyText, waShare } from "./links";
import { Do } from "./view";

export default function Share({ url, text, brochure, social, testid = "share", className = "" }) {
  const [copied, setCopied] = useState(false);
  const enc = encodeURIComponent;
  const own = typeof navigator !== "undefined" && typeof navigator.share === "function";
  const copy = async () => { if (await copyText(url)) { setCopied(true); setTimeout(() => setCopied(false), 2000); } };
  const link = (href, Icon, name) => <a href={href} target="_blank" rel="noopener noreferrer" className="btn-line btn-sm"><Icon size={14} />{name}</a>;
  return (
    <div className={`flex flex-wrap gap-2 ${className}`} data-testid={testid}>
      {link(waShare(`${text}\n${url}`), MessageCircle, "WhatsApp")}
      <button type="button" className="btn-line btn-sm" onClick={copy} data-testid={`${testid}-copy`}>{copied ? <Check size={14} /> : <Link2 size={14} />}{copied ? "Copied" : "Copy the link"}</button>
      {own && <button type="button" className="btn-line btn-sm" onClick={() => navigator.share({ title: text, text, url }).catch(() => {})}><Share2 size={14} />Share</button>}
      {social && link(`https://www.facebook.com/sharer/sharer.php?u=${enc(url)}`, Facebook, "Facebook")}{social && link(`https://www.linkedin.com/sharing/share-offsite/?url=${enc(url)}`, Linkedin, "LinkedIn")}
      {brochure && <Do className="btn-line btn-sm" busyText="Making it…" onClick={() => act(() => openFile(brochure.path, null, brochure.name))} data-testid={`${testid}-brochure`}><FileDown size={14} />Brochure</Do>}
    </div>
  );
}
