// When a page breaks, or a new version of the app was installed while it was open.
import React, { lazy } from "react";
import { useRouteError } from "react-router-dom";
import { visitStore } from "./base";

const missing = (e) => /ChunkLoadError|Loading (CSS )?chunk|dynamically imported module|Failed to fetch dynamically/i.test(`${e?.name} ${e?.message}`);

/** Loads a page when it is opened. After an update its old file is gone: the app then starts again, once. */
export function page(load, name = "default") {
  return lazy(async () => {
    try {
      const m = await load();
      visitStore.drop("se_restarted");
      return { default: m[name] };
    } catch (e) {
      if (missing(e) && !visitStore.get("se_restarted", false)) {
        visitStore.set("se_restarted", true);
        window.location.reload();
        return new Promise(() => {});
      }
      throw e;
    }
  });
}

export function Broken({ error }) {
  const gone = missing(error);
  return (
    <div className="mx-auto max-w-lg p-6 py-16 text-center" data-testid="page-broken">
      <h1 className="font-heading text-xl font-semibold">{gone ? "This page could not be loaded" : "Something went wrong on this page"}</h1>
      <p className="mt-2 text-sm text-slate-600">{gone ? "Check your connection, then try again." : "Nothing you saved is lost. Open the page again; if it happens once more, tell us what you were doing."}</p>
      <div className="mt-5 flex justify-center gap-2"><button type="button" className="btn-dark" onClick={() => { visitStore.drop("se_restarted"); window.location.reload(); }}>Open again</button><button type="button" className="btn-line" onClick={() => window.history.back()}>Go back</button></div>
    </div>
  );
}

/** Keeps a fault in one part from taking the whole app down. */
export class Safe extends React.Component {
  state = { error: null };
  static getDerivedStateFromError(error) { return { error }; }
  componentDidUpdate(before) { if (before.on !== this.props.on && this.state.error) this.setState({ error: null }); }
  componentDidCatch(error, info) { console.error("Page fault", error, info?.componentStack); }
  render() { return this.state.error ? <Broken error={this.state.error} /> : this.props.children; }
}

export function RouteFault() {
  const error = useRouteError();
  console.error("Page fault", error);
  return <Broken error={error} />;
}
