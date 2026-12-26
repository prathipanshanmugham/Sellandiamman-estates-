// The photos of a listing: swipe on a phone, arrows with a mouse, and a tap to see them over the whole screen.
import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { photoSet } from "../shared/links";

function Strip({ images, title, at, onAt, full, onOpen }) {
  const box = useRef(null);
  const now = useRef(at);
  now.current = at;
  const go = (i, smooth = true) => box.current?.scrollTo({ left: i * box.current.clientWidth, behavior: smooth ? "smooth" : "auto" });
  useEffect(() => { if (box.current && Math.round(box.current.scrollLeft / box.current.clientWidth) !== at) go(at, !full); }, [at]); // eslint-disable-line react-hooks/exhaustive-deps
  const moved = () => { const i = Math.round(box.current.scrollLeft / box.current.clientWidth); if (i !== now.current) onAt(i); };
  const arrow = "absolute top-1/2 hidden -translate-y-1/2 rounded-full bg-white/90 p-2.5 text-slate-800 hover:bg-white disabled:opacity-0 sm:block";
  return (
    <div className={`relative ${full ? "h-full" : ""}`}>
      <div ref={box} onScroll={moved} className={`no-scrollbar flex snap-x snap-mandatory overflow-x-auto ${full ? "h-full" : "aspect-[4/3] bg-slate-100 sm:aspect-[16/10]"}`} data-testid={full ? undefined : "property-photos"}>
        {images.map((u, i) => {
          const near = Math.abs(i - at) < 2;
          const img = <img {...(near || i < 2 ? photoSet(u, full ? "100vw" : "(min-width: 1024px) 60vw, 100vw", 1600) : {})} alt={`${title}, photo ${i + 1} of ${images.length}`} fetchPriority={i === 0 && !full ? "high" : undefined} className={`h-full w-full ${full ? "object-contain" : "object-cover"}`} />;
          return <div key={`${u}-${i}`} className="h-full w-full shrink-0 snap-center">{onOpen ? <button type="button" className="block h-full w-full" onClick={() => onOpen(i)} aria-label={`Photo ${i + 1} over the whole screen`}>{img}</button> : img}</div>;
        })}
      </div>
      {images.length > 1 && <>
        <button type="button" onClick={() => go(at - 1)} disabled={!at} className={`${arrow} left-3`} aria-label="Photo before"><ChevronLeft size={20} /></button>
        <button type="button" onClick={() => go(at + 1)} disabled={at === images.length - 1} className={`${arrow} right-3`} aria-label="Next photo"><ChevronRight size={20} /></button>
        <span className="pointer-events-none absolute bottom-3 right-3 rounded-sm bg-slate-900/80 px-2 py-1 text-xs text-white tabular">{at + 1} of {images.length}</span>
      </>}
    </div>
  );
}

export default function Gallery({ images, title }) {
  const [at, setAt] = useState(0);
  const [full, setFull] = useState(false);
  const list = images?.length ? images : [null];
  useEffect(() => {
    if (!full) return undefined;
    const key = (e) => { if (e.key === "Escape") setFull(false); if (e.key === "ArrowRight") setAt((i) => Math.min(list.length - 1, i + 1)); if (e.key === "ArrowLeft") setAt((i) => Math.max(0, i - 1)); };
    const back = () => setFull(false);
    // the phone's back button closes the photos, not the page
    window.history.pushState({ ...window.history.state, photos: true }, "");
    window.addEventListener("keydown", key); window.addEventListener("popstate", back);
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("popstate", back); document.body.style.overflow = ""; if (window.history.state?.photos) window.history.back(); };
  }, [full, list.length]);
  return (
    <div data-testid="gallery">
      <Strip images={list} title={title} at={at} onAt={setAt} onOpen={list[0] ? (i) => { setAt(i); setFull(true); } : undefined} />
      {list.length > 1 && <div className="no-scrollbar mt-2 hidden gap-2 overflow-x-auto sm:flex">{list.map((u, i) => <button type="button" key={`${u}-${i}`} onClick={() => setAt(i)} aria-label={`Photo ${i + 1}`} aria-current={i === at} className={`h-16 w-24 shrink-0 overflow-hidden border-2 ${i === at ? "border-slate-900" : "border-transparent opacity-80 hover:opacity-100"}`} data-testid={`thumb-${i}`}><img {...photoSet(u, "96px", 480)} alt="" loading="lazy" className="h-full w-full object-cover" /></button>)}</div>}
      {full && <div className="fixed inset-0 z-50 bg-black" role="dialog" aria-modal="true" aria-label={`Photos of ${title}`} data-testid="photos-full"><Strip images={list} title={title} at={at} onAt={setAt} full /><button type="button" autoFocus onClick={() => setFull(false)} className="absolute right-3 top-3 rounded-full bg-white/90 p-3 text-slate-900" aria-label="Close the photos"><X size={20} /></button></div>}
    </div>
  );
}
