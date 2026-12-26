// The "I am human" check (Cloudflare Turnstile). It is there only when the server has a key for it. A used answer
// cannot be sent twice, so it is asked again after a form was refused.
import { useEffect, useRef, useState } from "react";
import { useSite } from "./site";

const SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
let coming = null;
function script() {
  if (window.turnstile) return Promise.resolve();
  coming = coming || new Promise((done, failed) => {
    const s = document.createElement("script");
    s.src = SCRIPT; s.async = true; s.onload = done;
    s.onerror = () => { coming = null; s.remove(); failed(new Error("not loaded")); };
    document.head.appendChild(s);
  });
  return coming;
}

function Check({ siteKey, onToken }) {
  const box = useRef(null);
  const [failed, setFailed] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    let id = null;
    let gone = false;
    setFailed(false);
    script().then(() => {
      if (gone || !box.current) return;
      id = window.turnstile.render(box.current, { sitekey: siteKey, callback: onToken, "expired-callback": () => onToken(""), "error-callback": () => onToken("") });
    }, () => !gone && setFailed(true));
    return () => { gone = true; if (id != null) window.turnstile?.remove(id); };
  }, [siteKey, tries]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div><div ref={box} className="min-h-[65px]" data-testid="turnstile" />{failed && <p className="text-sm text-slate-600">The check could not be loaded. <button type="button" className="underline" onClick={() => setTries(tries + 1)}>Try again</button>, or call us.</p>}</div>;
}

export function useHuman() {
  const { turnstile_site_key: key } = useSite();
  const [token, setToken] = useState("");
  const [round, setRound] = useState(0);
  return { token: token || undefined, missing: !!key && !token, again: () => { setToken(""); setRound((n) => n + 1); }, check: key ? <Check key={round} siteKey={key} onToken={setToken} /> : null };
}
