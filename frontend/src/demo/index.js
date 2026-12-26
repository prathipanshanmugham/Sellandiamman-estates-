// The hosted preview (REACT_APP_DEMO=true): the real app with recorded sample data. The live app gets demo-stub.js instead.
import { setFileViewer, setTransport } from "../shared/api";
import { answer, book } from "./answers";

/** The recordings stay at the day they were made, so what is due today is still due today. */
function stopTheClock(day) {
  const Real = Date;
  const back = Real.parse(day) - Real.now();
  class Then extends Real {
    constructor(...a) { if (a.length) super(...a); else super(Real.now() + back); }
    static now() { return Real.now() + back; }
  }
  window.Date = Then;
}

export async function bootDemo() {
  const { exported_at: day } = await book("about");
  if (day) stopTheClock(day);
  setTransport(answer);
  setFileViewer((path, params, name) => { window.dispatchEvent(new CustomEvent("preview-file", { detail: { path, name } })); });
}

export { default as DemoLayer } from "./DemoUI";
