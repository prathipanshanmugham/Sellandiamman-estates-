import * as P from "@radix-ui/react-popover";

/** A small panel under a button. `children` may be a function that gets close(). */
export function Popover({ open, onOpenChange, trigger, children, align = "end", className = "w-64 p-2" }) {
  return (
    <P.Root open={open} onOpenChange={onOpenChange}>
      <P.Trigger asChild>{trigger}</P.Trigger>
      <P.Portal><P.Content align={align} sideOffset={6} collisionPadding={8} className={`z-50 rounded-md border border-slate-200 bg-white text-slate-900 shadow-lg outline-none ${className}`}>{children}</P.Content></P.Portal>
    </P.Root>
  );
}
export const PopoverClose = P.Close;
