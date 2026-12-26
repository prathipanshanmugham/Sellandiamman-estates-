// Questions and notices: const ok = await confirm({...}); const text = await ask({...}); and short messages (toasts).
import { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { errMsg } from "./api";
import { copyText } from "./links";
import { Dialog } from "./ui/dialog";

const Ctx = createContext(null);
export const useDialog = () => useContext(Ctx);
export { toast };

/** Runs something and says how it went. Returns the reply, or undefined when it failed. */
export async function act(fn, done) {
  try {
    const r = await fn();
    if (done) toast.success(typeof done === "function" ? done(r) : done);
    return r === undefined ? true : r;
  } catch (e) { toast.error(errMsg(e)); return undefined; }
}

// Its own component, so that typing here never draws the page behind it again
function Question({ d, onDone }) {
  const [val, setVal] = useState(d.initial != null ? String(d.initial) : "");
  const [err, setErr] = useState("");
  const asks = d.kind === "ask";
  const submit = (e) => {
    e.preventDefault();
    if (!asks) return onDone(true);
    const v = val.trim();
    if (d.required !== false && !v) return setErr(`${d.label || "This field"} is needed.`);
    if (d.min && v.length < d.min) return setErr(`Write at least ${d.min} letters.`);
    if (d.type === "number") {
      const n = Number(v);
      if (v && !Number.isFinite(n)) return setErr("Enter a number.");
      return onDone(v === "" ? null : n);
    }
    return onDone(v);
  };
  const field = { id: "app-dialog-input", className: "inp", value: val, onChange: (e) => { setVal(e.target.value); setErr(""); }, autoFocus: true, placeholder: d.placeholder, "data-testid": "app-dialog-input" };
  return (
    <form onSubmit={submit} className="space-y-4">
      {asks && <div>
        {d.label && <label className="lbl" htmlFor="app-dialog-input">{d.label}</label>}
        {d.type === "textarea" ? <textarea rows={3} {...field} /> : <input type={d.type || "text"} step={d.type === "number" ? "any" : undefined} inputMode={d.type === "number" ? "decimal" : undefined} {...field} />}
        {d.hint && <p className="hint">{d.hint}</p>}
        {err && <p className="mt-1 text-sm text-red-700" role="alert">{err}</p>}
      </div>}
      {d.copy && <div className="flex gap-2"><input readOnly className="inp font-mono text-xs" value={d.copy} onFocus={(e) => e.target.select()} data-testid="app-dialog-copy" /><button type="button" className="btn-line btn-sm shrink-0" onClick={async () => { if (await copyText(d.copy)) toast.success("Copied"); }}>Copy</button></div>}
      <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
        {d.kind !== "notice" && <button type="button" className="btn-line" onClick={() => onDone(d.kind === "confirm" ? false : null)} data-testid="app-dialog-cancel">{d.cancelLabel || "Cancel"}</button>}
        <button className={d.tone === "danger" ? "btn-danger" : "btn-dark"} data-testid="app-dialog-ok">{d.okLabel || { notice: "Close", confirm: "Yes, continue", ask: "Save" }[d.kind]}</button>
      </div>
    </form>
  );
}

export function DialogProvider({ children }) {
  const [d, setD] = useState(null);
  const answer = useRef(null);
  const open = useCallback((cfg) => new Promise((res) => { answer.current?.(cfg.kind === "confirm" ? false : null); answer.current = res; setD({ ...cfg, at: Date.now() }); }), []);
  const done = useCallback((result) => { const r = answer.current; answer.current = null; setD(null); r?.(result); }, []);
  const api = useMemo(() => ({
    confirm: (cfg) => open({ kind: "confirm", ...cfg }),
    ask: (cfg) => open({ kind: "ask", ...cfg }),
    notice: (cfg) => open({ kind: "notice", ...cfg }),
  }), [open]);
  return (
    <Ctx.Provider value={api}>
      {children}
      <Dialog open={!!d} onClose={() => done(d?.kind === "confirm" ? false : null)} title={d?.title || ""} note={d?.body} testid="app-dialog" className="z-[60] sm:!max-w-md">{d && <Question key={d.at} d={d} onDone={done} />}</Dialog>
    </Ctx.Provider>
  );
}
