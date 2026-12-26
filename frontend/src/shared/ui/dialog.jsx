import * as D from "@radix-ui/react-dialog";
import { X } from "lucide-react";

/** A window over the page. `wide` for long forms and tables; `side` slides in from the right (from below on phones). */
export function Dialog({ open, onClose, title, note, children, wide = false, side = false, testid, className = "" }) {
  const place = side
    ? "inset-x-0 bottom-0 max-h-[92dvh] rounded-t-xl sm:inset-y-0 sm:left-auto sm:right-0 sm:h-full sm:max-h-none sm:w-full sm:max-w-lg sm:rounded-none"
    : `left-1/2 top-1/2 max-h-[90dvh] w-[calc(100%-1.5rem)] -translate-x-1/2 -translate-y-1/2 rounded-md sm:w-full ${wide ? "sm:max-w-4xl" : "sm:max-w-xl"}`;
  return (
    <D.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-50 bg-slate-950/60 data-[state=open]:animate-in data-[state=open]:fade-in-0" />
        <D.Content aria-describedby={undefined} data-testid={testid} className={`fixed z-50 overflow-y-auto overscroll-contain border border-slate-200 bg-white p-4 shadow-xl duration-150 focus:outline-none data-[state=open]:animate-in data-[state=open]:fade-in-0 sm:p-6 ${place} ${className}`}>
          <div className="mb-4 pr-8"><D.Title className="font-heading text-lg font-semibold leading-snug text-slate-900">{title}</D.Title>{note && <p className="mt-1 whitespace-pre-line text-sm text-slate-600">{note}</p>}</div>
          {children}
          <D.Close className="absolute right-2 top-2 rounded-sm p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 sm:right-3 sm:top-3" aria-label="Close"><X size={18} /></D.Close>
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}
