import { Link } from "react-router-dom";
import { MoreHorizontal } from "lucide-react";
import { Popover, PopoverClose } from "./popover";

/** The less common actions of a record, behind one button. items: [text, onClick, {danger, to}] */
export function More({ items, name = "More", small = !name, testid = "more-btn" }) {
  const list = items.filter(Boolean);
  if (!list.length) return null;
  const cls = "block w-full rounded-sm px-3 py-2.5 text-left text-sm hover:bg-slate-100";
  return (
    <Popover className="w-60 p-1.5" trigger={<button type="button" className={`btn-line ${small ? "btn-sm" : ""}`} aria-label={name || "More"} data-testid={testid}><MoreHorizontal size={16} />{name}</button>}>
      {list.map(([text, fn, o = {}]) => <PopoverClose asChild key={text}>{o.to ? <Link to={o.to} className={cls}>{text}</Link> : <button type="button" className={`${cls} ${o.danger ? "text-red-700" : ""}`} onClick={fn} data-testid={o.testid}>{text}</button>}</PopoverClose>)}
    </Popover>
  );
}
