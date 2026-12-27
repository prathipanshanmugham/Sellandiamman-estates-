import { label } from "../../shared/format";
import { Badge } from "../../shared/view";

export const COLOUR = { direct: "#0f172a", website: "#475569", airbnb: "#e11d48", booking_com: "#1d4ed8", agoda: "#7c3aed", makemytrip: "#ea580c", goibibo: "#f97316", vrbo: "#0891b2", expedia: "#ca8a04", other: "#64748b" };
export const Dot = ({ platform }) => <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: COLOUR[platform] || COLOUR.other }} aria-hidden="true" />;
export const Platform = ({ platform, name }) => <span className="inline-flex items-center gap-1.5"><Dot platform={platform} />{platform === "direct" ? "Direct" : name || label(platform)}</span>;

const STATE = { requested: ["amber", "Asked for"], conflict: ["red", "Sold twice"], confirmed: ["blue", "Confirmed"], checked_in: ["green", "Staying"], completed: ["grey", "Left"], no_show: ["grey", "Did not come"], cancelled: ["grey", "Cancelled"], declined: ["grey", "Declined"] };
export const StayBadge = ({ b, testid }) => <Badge v={b.status} tone={STATE[b.status]?.[0]} text={STATE[b.status]?.[1]} testid={testid} />;
