// Short messages at the bottom of the screen: toast.success("Saved"), toast.error("No connection").
import { useSyncExternalStore } from "react";
import { CheckCircle2, CircleAlert, X } from "lucide-react";

let list = [];
let last = 0;
const ears = new Set();
const put = (next) => { list = next; ears.forEach((f) => f()); };
const close = (id) => put(list.filter((x) => x.id !== id));
const show = (bad, seconds) => (text) => { const id = ++last; put([...list.filter((x) => x.text !== text).slice(-2), { id, bad, text }]); setTimeout(() => close(id), seconds * 1000); };
export const toast = { success: show(false, 4), error: show(true, 8) };

export function Toasts() {
  const rows = useSyncExternalStore((f) => { ears.add(f); return () => ears.delete(f); }, () => list, () => list);
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(4.75rem+env(safe-area-inset-bottom))] z-[70] flex flex-col items-center gap-2 px-3 sm:bottom-6" data-toasts="">
      {rows.map(({ id, bad, text }) => (
        <div key={id} role={bad ? "alert" : "status"} className={`pointer-events-auto flex w-full max-w-md items-start gap-2.5 rounded-md border bg-white py-3 pl-4 pr-2 text-sm shadow-lg duration-200 animate-in fade-in-0 slide-in-from-bottom-2 ${bad ? "border-red-300 text-red-900" : "border-slate-300 text-slate-900"}`} data-testid="toast">
          {bad ? <CircleAlert size={18} className="mt-px shrink-0 text-red-700" /> : <CheckCircle2 size={18} className="mt-px shrink-0 text-emerald-700" />}
          <p className="min-w-0 flex-1 break-words leading-snug">{text}</p>
          <button type="button" className="-my-1.5 rounded-sm p-2 text-slate-500 hover:text-slate-900" onClick={() => close(id)} aria-label="Close this message"><X size={16} /></button>
        </div>
      ))}
    </div>
  );
}
