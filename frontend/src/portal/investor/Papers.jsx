import { useState } from "react";
import { FileDown } from "lucide-react";
import { openFile } from "../../shared/api";
import { today } from "../../shared/format";
import { DateRange, Section } from "../../shared/view";
import Documents from "../Documents";

const yearStart = () => { const t = today(); return `${Number(t.slice(0, 4)) - (t.slice(5, 7) < "04" ? 1 : 0)}-04-01`; };
export default function Papers() {
  const [r, setR] = useState({ frm: yearStart(), to: today() });
  return (
    <Documents note="Statements, agreements and tax papers" empty="We have not shared a paper with you yet.">
      <Section title="Your statement" note="Money in, payouts, TDS and what each project is worth. Good for your tax return.">
        <div className="flex flex-wrap items-end gap-3"><DateRange frm={r.frm} to={r.to} onChange={(x) => x.frm && x.to && setR(x)} /><button type="button" className="btn-dark" onClick={() => openFile("/investor/statement.pdf", r, "Statement")} data-testid="investor-statement-btn"><FileDown size={15} />Open the PDF</button></div>
      </Section>
    </Documents>
  );
}
