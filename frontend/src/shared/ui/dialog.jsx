import * as D from "@radix-ui/react-dialog";
import { X } from "lucide-react";

const touch = () => window.matchMedia?.("(pointer: coarse)").matches;
/** Where the cursor goes when a window opens: the first field with a mouse and keyboard. On a phone nothing is chosen, so the keyboard does not cover the window at once. */
function first(e) {
  const box = e.currentTarget;
  const field = !touch() && box.querySelector("[data-body] input:not([type=hidden]):not([type=file]):not([disabled]), [data-body] select:not([disabled]), [data-body] textarea:not([disabled])");
  e.preventDefault();
  (field || box).focus({ preventScroll: true });
  if (field?.type === "number") field.select();
}

// closing a message on top of the window does not close the window
const keep = (e) => { if (e.target?.closest?.("[data-toasts]")) e.preventDefault(); };

/** A window over the page: the title stays at the top, the rest scrolls. `wide` for long forms and tables; `side` slides in from the right (from below on phones). */
export function Dialog({ open, onClose, title, note, children, wide = false, side = false, testid, className = "" }) {
  const place = side
    ? "inset-x-0 bottom-0 max-h-[92dvh] rounded-t-xl sm:inset-y-0 sm:left-auto sm:right-0 sm:h-full sm:max-h-none sm:w-full sm:max-w-lg sm:rounded-none"
    : `left-1/2 top-1/2 max-h-[92dvh] w-[calc(100%-1rem)] -translate-x-1/2 -translate-y-1/2 rounded-md sm:w-full ${wide ? "sm:max-w-4xl" : "sm:max-w-xl"}`;
  return (
    <D.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-50 bg-slate-950/60 data-[state=open]:animate-in data-[state=open]:fade-in-0" />
        <D.Content aria-describedby={undefined} data-testid={testid} onOpenAutoFocus={first} onInteractOutside={keep} className={`fixed z-50 flex flex-col overflow-hidden border border-slate-200 bg-white shadow-xl duration-150 focus:outline-none data-[state=open]:animate-in data-[state=open]:fade-in-0 ${place} ${className}`}>
          <div className="relative shrink-0 border-b border-slate-100 py-3.5 pl-4 pr-12 sm:pl-6"><D.Title className="break-words font-heading text-lg font-semibold leading-snug text-slate-900">{title}</D.Title>{note && <p className="mt-0.5 whitespace-pre-line text-sm text-slate-600">{note}</p>}
            <D.Close className="absolute right-2 top-2 rounded-sm p-2.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 sm:right-3" aria-label="Close"><X size={18} /></D.Close></div>
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 sm:p-6" data-body="">{children}</div>
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}
