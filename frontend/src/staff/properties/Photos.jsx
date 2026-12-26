// The photos of a property: add several at once, choose the cover, put them in order, take them off.
import { useState } from "react";
import { ChevronLeft, ChevronRight, ImagePlus, Star, Trash2 } from "lucide-react";
import { del, post, put, upload } from "../../shared/api";
import { act, useDialog } from "../../shared/dialogs";
import { plural } from "../../shared/format";
import { photo } from "../../shared/links";
import { useAuth } from "../../shared/session";
import { Do, Modal, Section } from "../../shared/view";

export default function Photos({ p, onChange }) {
  const { can } = useAuth();
  const { confirm } = useDialog();
  const [sent, setSent] = useState(null);
  const [seen, setSeen] = useState(null);
  const [busy, setBusy] = useState(false);
  const w = can("properties", "w") || can("cms", "p");
  const live = p.photos.filter((x) => x.live);
  const waiting = p.photos.filter((x) => !x.live);
  const add = async (e) => {
    const files = [...e.target.files].slice(0, 20); e.target.value = "";
    if (!files.length) return;
    setSent(0);
    const r = await act(() => upload(`/properties/${p.id}/photos`, { files }, { onProgress: setSent }), (x) => (x.live ? `${plural(x.added, "photo")} added` : `${plural(x.added, "photo")} added. They show on the website once approved.`));
    setSent(null);
    if (r) onChange();
  };
  const arrange = async (urls, said) => { if (busy) return; setBusy(true); if (await act(() => put(`/properties/${p.id}/photos`, { images: urls }), said)) await onChange(); setBusy(false); };
  const urls = live.map((x) => x.url);
  const move = (i, to) => { const next = [...urls]; const [x] = next.splice(i, 1); next.splice(to, 0, x); arrange(next, to === 0 ? "This is the cover now" : undefined); };
  const remove = async (x, i) => {
    if (!await confirm({ title: x.live ? "Take this photo off the website?" : "Remove this photo?", body: "It is removed from the property.", okLabel: "Remove", tone: "danger" })) return;
    if (x.id) { if (await act(() => del(`/properties/${p.id}/photos/${x.id}`), "Removed")) onChange(); } else arrange(urls.filter((_, n) => n !== i), "Removed");
  };
  const approve = (x) => act(async () => { await post(`/documents/${x.id}/approve-public`); await onChange(); }, "On the website now");
  const icon = "rounded-sm bg-white/95 p-2 text-slate-800 shadow-sm hover:bg-white disabled:opacity-40";
  return (
    <Section title={`Photos${live.length ? ` (${live.length})` : ""}`} testid="photos-section" actions={w && <label className={`btn-line btn-sm cursor-pointer ${sent !== null ? "pointer-events-none opacity-60" : ""}`}><ImagePlus size={15} />{sent !== null ? `Sending ${Math.round(sent * 100)}%` : "Add photos"}<input type="file" accept="image/jpeg,image/png,image/webp" multiple className="sr-only" onChange={add} data-testid="photo-upload-input" /></label>}>
      {!p.photos.length && <p className="text-sm text-slate-500">No photos yet. Listings with six or more photos get far more enquiries.</p>}
      {live.length > 0 && <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3">{live.map((x, i) => (
        <li key={x.url} className="group relative overflow-hidden rounded-sm bg-slate-100">
          <button type="button" className="block w-full" onClick={() => setSeen(x)}><img src={photo(x.url, 480)} alt={`Photo ${i + 1}`} loading="lazy" className="aspect-[4/3] w-full object-cover" /></button>
          {i === 0 && <span className="absolute left-1.5 top-1.5 rounded-sm bg-slate-900 px-1.5 py-0.5 text-[11px] font-medium text-white">Cover</span>}
          {w && <div className="absolute inset-x-1.5 bottom-1.5 flex justify-between"><span className="flex gap-1"><button type="button" className={icon} disabled={!i || busy} onClick={() => move(i, i - 1)} aria-label="Earlier"><ChevronLeft size={14} /></button><button type="button" className={icon} disabled={i === live.length - 1 || busy} onClick={() => move(i, i + 1)} aria-label="Later"><ChevronRight size={14} /></button></span><span className="flex gap-1">{i > 0 && <button type="button" className={icon} disabled={busy} onClick={() => move(i, 0)} aria-label="Make it the cover" title="Make it the cover"><Star size={14} /></button>}<button type="button" className={icon} disabled={busy} onClick={() => remove(x, i)} aria-label="Remove"><Trash2 size={14} /></button></span></div>}
        </li>))}</ul>}
      {waiting.length > 0 && <div className="mt-4 border-t border-slate-100 pt-4"><p className="mb-2 text-sm font-medium text-slate-900">Not on the website yet</p>
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">{waiting.map((x) => (
          <li key={x.id}><button type="button" className="block w-full" onClick={() => setSeen(x)}><img src={photo(x.url)} alt="" loading="lazy" className="aspect-[4/3] w-full rounded-sm bg-slate-100 object-cover" /></button><p className="mt-1 truncate text-xs text-slate-500">{x.by || "Website"}</p>
            <div className="mt-1.5 flex gap-1.5">{can("cms", "p") && <Do className="btn-dark btn-sm" onClick={() => approve(x)} data-testid="approve-photo-btn">Show it</Do>}{w && <Do className="btn-line btn-sm" onClick={() => remove(x)}>Remove</Do>}</div></li>))}</ul>
        {!can("cms", "p") && <p className="hint">Marketing or a branch manager approves them.</p>}</div>}
      <Modal open={!!seen} onClose={() => setSeen(null)} title="Photo" wide>{seen && <img src={seen.live ? photo(seen.url, 1600) : photo(seen.url)} alt="" className="mx-auto max-h-[75dvh] w-auto rounded-sm" />}</Modal>
    </Section>
  );
}
