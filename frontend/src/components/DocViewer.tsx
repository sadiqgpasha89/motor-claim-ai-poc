import { useEffect, useRef, useState } from "react";
import { docLabel, fetchBlob, words, type J } from "../api";
import { Chip } from "./ui";

const isImage = (n: string) => /\.(png|jpe?g|webp)$/i.test(n);
const isPdf = (n: string) => /\.pdf$/i.test(n);
const kb = (b: number) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);

/** Loads a protected file once and exposes it as an object URL. */
function useBlob(claimId: string, doc: J, enabled = true) {
  const [url, setUrl] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let live = true, made: string | null = null;
    setUrl(null); setErr(null);
    fetchBlob(`/claims/${claimId}/documents/${doc.id}/file`)
      .then((b) => { if (live) { made = URL.createObjectURL(b); setUrl(made); } })
      .catch((e: Error) => live && setErr(e.message));
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [claimId, doc.id, enabled]);
  return { url, err };
}

function Thumb({ claimId, doc, onOpen }: { claimId: string; doc: J; onOpen: () => void }) {
  const { url, err } = useBlob(claimId, doc);
  return (
    <button onClick={onOpen} className="group text-left rounded-md border border-line overflow-hidden bg-white hover:border-brand focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand" aria-label={`Open ${docLabel(doc.doc_type)}: ${doc.filename}`}>
      <div className="aspect-[16/10] bg-ground grid place-items-center overflow-hidden">
        {url ? <img src={url} alt={`${docLabel(doc.doc_type)} for this claim`} className="w-full h-full object-cover group-hover:scale-[1.03] transition-transform" /> : <span className="text-xs text-mute px-2 text-center">{err ?? "Loading…"}</span>}
      </div>
      <div className="px-3 py-2"><div className="font-medium text-sm">{docLabel(doc.doc_type)}</div><div className="text-xs text-mute truncate">{doc.filename} · {kb(doc.size_bytes)}</div></div>
    </button>
  );
}

function Lightbox({ claimId, docs, index, onIndex, onClose }: { claimId: string; docs: J[]; index: number; onIndex: (i: number) => void; onClose: () => void }) {
  const doc = docs[index];
  const { url, err } = useBlob(claimId, doc);
  const [text, setText] = useState("");
  const [zoom, setZoom] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);
  const many = docs.length > 1;

  useEffect(() => { setZoom(false); setText(""); }, [index]);
  useEffect(() => { if (url && /\.txt$/i.test(doc.filename)) void fetch(url).then((r) => r.text()).then(setText); }, [url, doc.filename]);
  useEffect(() => {
    closeRef.current?.focus();
    const prev = document.activeElement;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight" && many) onIndex((index + 1) % docs.length);
      else if (e.key === "ArrowLeft" && many) onIndex((index - 1 + docs.length) % docs.length);
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", onKey); document.body.style.overflow = ""; (prev as HTMLElement | null)?.focus?.(); };
  }, [index, many, docs.length, onIndex, onClose]);

  return (
    <div role="dialog" aria-modal="true" aria-label={`${docLabel(doc.doc_type)} viewer`} className="fixed inset-0 z-50 bg-ink/90 flex flex-col" onClick={onClose}>
      <div className="flex items-center justify-between gap-3 px-4 py-3 text-white" onClick={(e) => e.stopPropagation()}>
        <div className="min-w-0">
          <div className="font-semibold truncate">{docLabel(doc.doc_type)} <span className="font-normal text-white/70">· {doc.filename}</span></div>
          <div className="text-xs text-white/60">{index + 1} of {docs.length} · {kb(doc.size_bytes)} · {doc.extraction_status === "extracted" ? "Read automatically" : "Not machine-read: a person should verify"}</div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {url && isImage(doc.filename) && <button className="btn-ghost !bg-white/10 !text-white !border-white/30" onClick={() => setZoom((z) => !z)}>{zoom ? "Fit to screen" : "Actual size"}</button>}
          {url && <a className="btn-ghost !bg-white/10 !text-white !border-white/30" href={url} download={doc.filename}>Download</a>}
          <button ref={closeRef} className="btn-ghost !bg-white/10 !text-white !border-white/30" onClick={onClose}>Close</button>
        </div>
      </div>
      <div className="flex-1 min-h-0 relative flex items-center justify-center px-12 pb-4" onClick={(e) => e.stopPropagation()}>
        {many && <button aria-label="Previous file" className="absolute left-2 top-1/2 -translate-y-1/2 h-11 w-11 rounded-full bg-white/15 text-white text-xl hover:bg-white/25" onClick={() => onIndex((index - 1 + docs.length) % docs.length)}>‹</button>}
        {err ? <p className="text-white">{err}</p> : !url ? <p className="text-white/70">Loading…</p>
          : isImage(doc.filename) ? (
            <div className={`${zoom ? "overflow-auto" : "overflow-hidden"} max-h-full max-w-full`}>
              <img src={url} alt={`${docLabel(doc.doc_type)}: ${doc.filename}`} onClick={() => setZoom((z) => !z)} className={`${zoom ? "max-w-none cursor-zoom-out" : "w-[min(88vw,1000px)] max-h-[78vh] object-contain cursor-zoom-in"} rounded-md bg-white`} style={zoom ? { width: "1400px" } : undefined} />
            </div>)
          : isPdf(doc.filename) ? <iframe title={doc.filename} src={url} className="w-full h-full max-w-4xl rounded-md bg-white" />
          : <pre className="bg-white rounded-md p-5 max-w-2xl w-full max-h-[78vh] overflow-auto text-sm whitespace-pre-wrap">{text || "Loading…"}</pre>}
        {many && <button aria-label="Next file" className="absolute right-2 top-1/2 -translate-y-1/2 h-11 w-11 rounded-full bg-white/15 text-white text-xl hover:bg-white/25" onClick={() => onIndex((index + 1) % docs.length)}>›</button>}
      </div>
    </div>
  );
}

export function DocGallery({ claimId, docs }: { claimId: string; docs: J[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const photos = docs.map((d, i) => [d, i] as const).filter(([d]) => isImage(d.filename));
  const files = docs.map((d, i) => [d, i] as const).filter(([d]) => !isImage(d.filename));
  return (
    <>
      {photos.length > 0 && (
        <div className="p-4 grid grid-cols-2 sm:grid-cols-3 gap-3">{photos.map(([d, i]) => <Thumb key={d.id} claimId={claimId} doc={d} onOpen={() => setOpen(i)} />)}</div>
      )}
      {files.length > 0 && (
        <ul className={`divide-y divide-line ${photos.length ? "border-t border-line" : ""}`}>
          {files.map(([d, i]) => (
            <li key={d.id} className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <b>{docLabel(d.doc_type)}</b> <span className="text-mute">{d.filename}</span>
                {d.extracted && Object.keys(d.extracted).length > 0 && <div className="text-xs text-mute">{Object.entries(d.extracted).map(([k, v]) => `${words(k)}: ${v}`).join(" · ")}</div>}
              </div>
              <div className="flex items-center gap-2">
                <Chip tone={d.extraction_status === "extracted" ? "ok" : "warn"} title="Photos and scans are not machine-read in this POC">{d.extraction_status === "extracted" ? "Read automatically" : "Needs a person to verify"}</Chip>
                <button className="btn-ghost !py-1" onClick={() => setOpen(i)}>View</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {open !== null && <Lightbox claimId={claimId} docs={docs} index={open} onIndex={setOpen} onClose={() => setOpen(null)} />}
    </>
  );
}
