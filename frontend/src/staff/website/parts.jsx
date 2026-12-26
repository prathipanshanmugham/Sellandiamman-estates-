import { useState } from "react";
import { ArrowDown, ArrowUp, ImageIcon, Plus, Trash2, Upload } from "lucide-react";
import { upload } from "../../shared/api";
import { act } from "../../shared/dialogs";
import { photo } from "../../shared/links";
import { useGet } from "../../shared/load";
import { useAuth } from "../../shared/session";
import { Modal, Waiting } from "../../shared/view";

const OURS = ["villa", "estate", "interior", "apartment", "apartment2", "house", "contemporary", "commercial", "shed", "warehouse", "land", "land2"].map((n) => `/images/${n}.jpg`);
export const PICTURES = "image/jpeg,image/png,image/webp";

/** A photo for a page: one of ours, one used before, or a new one. */
export function PhotoPick({ value, onChange, disabled, wide }) {
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const g = useGet("/cms/media", undefined, { skip: !open || !can("cms") });
  const take = (url) => { onChange(url); setOpen(false); };
  const add = async (e) => { const file = e.target.files[0]; e.target.value = ""; if (!file) return; const r = await act(() => upload("/cms/media", { file }), "Photo added"); if (r) take(r.url); };
  return (
    <div className={wide ? "" : "flex items-center gap-3"}>
      <div className={`flex shrink-0 items-center justify-center overflow-hidden rounded-sm border border-slate-200 bg-slate-100 ${wide ? "mb-2 aspect-[16/9] w-full" : "h-16 w-24"}`}>{value ? <img src={photo(value, 960)} alt="" className="h-full w-full object-cover" /> : <ImageIcon className="text-slate-400" size={20} />}</div>
      {!disabled && <div className="flex flex-wrap gap-2"><button type="button" className="btn-line btn-sm" onClick={() => setOpen(true)}>{value ? "Another photo" : "Choose a photo"}</button>{value && <button type="button" className="btn-line btn-sm" onClick={() => onChange("")}>None</button>}</div>}
      <Modal open={open} onClose={() => setOpen(false)} title="Choose a photo" wide>
        {can("cms", "w") && <label className="btn-dark mb-4 cursor-pointer"><Upload size={15} />A new photo<input type="file" accept={PICTURES} className="hidden" onChange={add} /></label>}
        {g.loading ? <Waiting /> : <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">{[...(g.data || []).map((m) => m.url), ...OURS].map((u) => <button key={u} type="button" onClick={() => take(u)} className={`aspect-[4/3] overflow-hidden rounded-sm border-2 ${u === value ? "border-slate-900" : "border-transparent hover:border-slate-400"}`} aria-label={`Use ${u.split("/").pop()}`}><img src={photo(u, 480)} alt="" className="h-full w-full object-cover" loading="lazy" /></button>)}</div>}
        <p className="mt-3 text-sm text-slate-600">Only photos that are yours or that you may use. Wide ones look best at the top of a page.</p>
      </Modal>
    </div>
  );
}

export function Text({ label, value, onChange, disabled, rows, max, hint, testid, mono }) {
  const props = { className: `inp ${mono ? "font-mono text-xs" : ""}`, value: value || "", maxLength: max, disabled, onChange: (e) => onChange(e.target.value), "data-testid": testid, "aria-label": label };
  const near = max && (value || "").length > max * 0.8;
  return <div className="min-w-0"><p className="lbl flex justify-between gap-2"><span>{label}</span>{near && <span className="font-normal text-slate-500">{(value || "").length} of {max}</span>}</p>{rows ? <textarea rows={rows} {...props} /> : <input {...props} />}{hint && <p className="hint">{hint}</p>}</div>;
}

export const swap = (list, i, step) => { const next = [...list]; const [x] = next.splice(i, 1); next.splice(i + step, 0, x); return next; };
const icon = "rounded-sm p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 disabled:opacity-30";
export function UpDown({ i, n, onMove, onRemove }) {
  return <span className="flex shrink-0 gap-0.5"><button type="button" className={icon} disabled={!i} onClick={() => onMove(-1)} aria-label="Up"><ArrowUp size={15} /></button><button type="button" className={icon} disabled={i === n - 1} onClick={() => onMove(1)} aria-label="Down"><ArrowDown size={15} /></button>{onRemove && <button type="button" className={`${icon} hover:!text-red-700`} onClick={onRemove} aria-label="Remove"><Trash2 size={15} /></button>}</span>;
}

/** A list of the same things: add, change, put in order, take off. */
export function ListEdit({ items, onChange, disabled, children, blank, add, max }) {
  return (
    <div className="space-y-3">
      {items.map((it, i) => <div key={i} className="rounded-sm border border-slate-200 p-3">{!disabled && <div className="mb-1 flex items-center justify-between"><span className="text-xs text-slate-500">{i + 1}</span><UpDown i={i} n={items.length} onMove={(step) => onChange(swap(items, i, step))} onRemove={() => onChange(items.filter((_, j) => j !== i))} /></div>}<div className="space-y-3">{children(it, (change) => onChange(items.map((x, j) => (j === i ? { ...x, ...change } : x))))}</div></div>)}
      {!items.length && <p className="text-sm text-slate-500">None yet.</p>}
      {!disabled && items.length < max && <button type="button" className="btn-line btn-sm" onClick={() => onChange([...items, blank()])}><Plus size={14} />{add}</button>}
    </div>
  );
}
