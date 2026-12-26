// Work that is not saved yet is never thrown away without a question.
import { useEffect } from "react";
import { useBlocker } from "react-router-dom";
import { useDialog } from "./dialogs";

export function useUnsaved(changed, what = "your changes") {
  const { confirm } = useDialog();
  const blocker = useBlocker(({ currentLocation: a, nextLocation: b }) => changed && a.pathname !== b.pathname);
  useEffect(() => {
    if (!changed) return undefined;
    const stop = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", stop);
    return () => window.removeEventListener("beforeunload", stop);
  }, [changed]);
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    confirm({ title: "Leave without saving?", body: `You will lose ${what}.`, okLabel: "Leave", cancelLabel: "Stay here", tone: "danger" }).then((go) => (go ? blocker.proceed() : blocker.reset()));
  }, [blocker, confirm, what]);
}
