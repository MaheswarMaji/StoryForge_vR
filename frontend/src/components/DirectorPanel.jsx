import { useEffect, useRef, useState } from "react";
import { Clapperboard, Film, Loader2, MessageCircle, PersonStanding, Scissors, Trash2, Wand2 } from "lucide-react";
import { api, MEDIA } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";

let OPTIONS = null;
const useOptions = () => {
  const [o, setO] = useState(OPTIONS);
  useEffect(() => { if (!OPTIONS) api.get("/director/options").then((r) => { OPTIONS = r.data; setO(r.data); }).catch(() => {}); }, []);
  return o;
};
const label = (k) => k.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const sel = "rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-xs text-slate-200";
const OP_HELP = {
  edit: "Describe the change, e.g. “add falling flower petals”",
  background: "New background, e.g. “a vast moonlit desert with dunes”",
  relight: "New light, e.g. “warm golden sunset from the left”",
  inpaint: "What to paint in the box you drag on the image (or pick a library element)",
  background_ref: "Optional note, e.g. “keep it at dusk” — pick a library location below",
};
const OP_LABEL = { background_ref: "Library background" };

// Director: per-scene control of framing, camera, sounds, motion re-takes, image edits and Smart Shot splitting.
export default function DirectorPanel({ storyId, chunk, i, frame, disabled, isClip, edits }) {
  const o = useOptions();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [direction, setDirection] = useState("");
  const [op, setOp] = useState("edit");
  const [prompt, setPrompt] = useState("");
  const [assetId, setAssetId] = useState("");
  const [library, setLibrary] = useState([]);
  const [box, setBox] = useState(null);
  const drag = useRef(null);
  const motionFile = useRef(null);
  if (!o) return null;

  const run = async (fn, ok) => {
    setBusy(true);
    try { await fn(); if (ok) toast.success(ok); } catch (e) { toastApiError(e, "Director action failed"); } finally { setBusy(false); }
  };
  const patch = (body) => run(() => api.patch(`/stories/${storyId}/scenes/${i}`, body), `Scene ${i + 1} updated — re-render the scene or video to apply`);
  const retake = () => run(() => api.post(`/stories/${storyId}/segments/${i}/regenerate`, { kind: "motion", notes: direction.trim() }),
    `New ${isClip ? "motion take" : "camera move"} queued for scene ${i + 1}`);
  const pickOp = (k) => {
    setOp(k); setBox(null); setAssetId("");
    if (k === "background_ref" || k === "inpaint") {
      api.get(`/assets?kind=${k === "inpaint" ? "element" : "background"}&limit=300`).then((r) => setLibrary(r.data.assets || [])).catch(() => setLibrary([]));
    }
  };
  const edit = () => run(() => api.post(`/stories/${storyId}/segments/${i}/regenerate`, { kind: "edit", edit: { op, prompt: prompt.trim(), box, asset_id: assetId } }),
    `Image edit (${op}) queued for scene ${i + 1} — character QC re-checks it`);
  const undo = () => run(() => api.post(`/stories/${storyId}/segments/${i}/regenerate`, { kind: "edit", edit: { op: "undo" } }),
    `Undo queued — scene ${i + 1} goes back to the image before the last edit`);
  const uploadMotion = (e) => {
    const f = e.target.files?.[0]; e.target.value = "";
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    run(() => api.post(`/stories/${storyId}/scenes/${i}/motion-reference`, fd), `Motion reference set — scene ${i + 1} will perform it on the next render`);
  };
  const removeMotion = () => run(() => api.delete(`/stories/${storyId}/scenes/${i}/motion-reference`), "Motion reference removed");
  const split = () => run(() => api.post(`/stories/${storyId}/scenes/${i}/split`), `Scene ${i + 1} split into shots — re-render to apply`);
  const sfx = chunk.sfx || [];
  const toggleSfx = (t) => patch({ sfx: sfx.includes(t) ? sfx.filter((x) => x !== t) : [...sfx, t].slice(-2) });

  // drag a rectangle on the still (0-1000 coordinates) for inpaint
  const pos = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    return [Math.round(((e.clientX - r.left) / r.width) * 1000), Math.round(((e.clientY - r.top) / r.height) * 1000)];
  };
  const down = (e) => { if (op !== "inpaint") return; drag.current = pos(e); setBox(null); };
  const move = (e) => {
    if (!drag.current) return;
    const [x, y] = pos(e); const [x0, y0] = drag.current;
    setBox([Math.min(x0, x), Math.min(y0, y), Math.max(x0, x), Math.max(y0, y)].map((v) => Math.max(0, Math.min(1000, v))));
  };
  const up = () => { drag.current = null; };

  if (!open) {
    return (
      <Button data-testid={`director-open-${i}`} size="sm" variant="outline" disabled={disabled} onClick={() => setOpen(true)}
        className="border-violet-500/30 text-violet-300 hover:bg-violet-500/10">
        <Clapperboard className="mr-1.5 h-3.5 w-3.5" /> Director
      </Button>
    );
  }
  return (
    <div data-testid={`director-panel-${i}`} className="mt-4 w-full space-y-4 rounded-xl border border-violet-500/25 bg-violet-950/10 p-4">
      {Array.isArray(edits) && edits.length > 0 && (
        <div data-testid={`director-edit-history-${i}`} className="rounded-lg border border-white/10 bg-black/20 p-2 text-[11px] text-slate-400">
          <div className="mb-1 flex items-center justify-between font-semibold text-slate-300">
            <span>Image edits on this scene ({edits.length})</span>
            <Button data-testid={`director-undo-${i}`} size="sm" variant="outline" disabled={busy || disabled} onClick={undo}
              className="h-6 border-white/15 px-2 text-[11px] text-slate-300">Undo last edit</Button>
          </div>
          {[...edits].reverse().slice(0, 5).map((e, k) => (
            <div key={k}>
              {String(e.at || "").replace("T", " ").slice(0, 16)} UTC · {e.op} · “{e.prompt}”
              {k === 0 && e.prev_url && <> · <a className="text-violet-300 underline" href={`${MEDIA}${e.prev_url}?t=${encodeURIComponent(e.at || "")}`} target="_blank" rel="noreferrer">image before this edit</a></>}
            </div>
          ))}
        </div>
      )}
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-2 text-sm font-semibold text-violet-200"><Clapperboard className="h-4 w-4" /> Director · scene {i + 1}
          {chunk.group !== undefined && chunk.group !== null && <span className="text-xs font-normal text-slate-400">· shot {Number(chunk.shot_index) + 1}/{chunk.shots_in_group}</span>}
        </span>
        <button className="text-xs text-slate-400 hover:text-slate-200" onClick={() => setOpen(false)}>Close</button>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1 text-[11px] text-slate-400">Shot / camera angle (the still)
          <select data-testid={`director-shot-${i}`} value={chunk.shot || ""} disabled={busy || disabled} onChange={(e) => patch({ shot: e.target.value })} className={`${sel} w-full`}>
            <option value="">Writer's choice</option>
            {Object.entries(o.shots).map(([k, v]) => <option key={k} value={k} title={v}>{label(k)}</option>)}
          </select>
        </label>
        <label className="space-y-1 text-[11px] text-slate-400">Camera movement (the clip)
          <select data-testid={`director-camera-${i}`} value={chunk.camera || "zoom_in"} disabled={busy || disabled} onChange={(e) => patch({ camera: e.target.value })} className={`${sel} w-full`}>
            {Object.entries(o.cameras).map(([k, v]) => <option key={k} value={k} title={v}>{label(k)}</option>)}
          </select>
        </label>
      </div>

      <div className="space-y-1">
        <div className="text-[11px] text-slate-400">Sound effects (max 2; none picked = matched from the scene text)</div>
        <div className="flex flex-wrap gap-1.5">
          {o.sfx.map((t) => (
            <button key={t} disabled={busy || disabled} onClick={() => toggleSfx(t)}
              className={`rounded-full border px-2 py-0.5 text-[11px] ${sfx.includes(t) ? "border-violet-400 bg-violet-500/20 text-violet-100" : "border-white/10 text-slate-400 hover:border-white/30"}`}>{t}</button>
          ))}
        </div>
      </div>

      <div className="space-y-1">
        <div className="text-[11px] text-slate-400">{isClip ? "Re-take the motion (keeps the still)" : "Re-render the camera move"} — optional direction</div>
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input value={direction} onChange={(e) => setDirection(e.target.value)} placeholder="e.g. Kuvalashva draws his bow and looses a blazing arrow"
            className="border-white/10 bg-black/30 text-xs" />
          <Button data-testid={`director-retake-${i}`} size="sm" disabled={busy || disabled || !frame} onClick={retake} className="bg-violet-500 text-white hover:bg-violet-400">
            <Film className="mr-1.5 h-3.5 w-3.5" /> New take
          </Button>
        </div>
      </div>

      {isClip && (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex items-start gap-2 rounded-lg border border-white/10 bg-black/20 p-3 text-[11px] text-slate-300">
            <input type="checkbox" checked={!!chunk.lipsync} disabled={busy || disabled} onChange={(e) => patch({ lipsync: e.target.checked })} className="mt-0.5" />
            <span><span className="flex items-center gap-1 font-semibold text-slate-100"><MessageCircle className="h-3.5 w-3.5" /> Talking character (lip-sync)</span>
              The speaking character's mouth follows the narration. Works on a clear human face in close or medium shot.</span>
          </label>
          <div className="rounded-lg border border-white/10 bg-black/20 p-3 text-[11px] text-slate-300">
            <div className="flex items-center gap-1 font-semibold text-slate-100"><PersonStanding className="h-3.5 w-3.5" /> Motion transfer</div>
            <div className="mt-1">Upload a short video of the movement (≤10 s); the scene's character performs it.</div>
            <input ref={motionFile} type="file" accept="video/*" className="hidden" onChange={uploadMotion} />
            <div className="mt-2 flex items-center gap-2">
              <Button size="sm" variant="outline" disabled={busy || disabled} onClick={() => motionFile.current?.click()} className="h-7 border-white/10 text-xs">
                {chunk.motion_ref ? "Replace video" : "Upload video"}
              </Button>
              {chunk.motion_ref && (
                <>
                  <video src={`${MEDIA}/api/media/motion_refs/${storyId}/${chunk.motion_ref}`} muted loop autoPlay playsInline className="h-12 rounded" />
                  <button title="Remove" disabled={busy || disabled} onClick={removeMotion} className="text-slate-500 hover:text-rose-300"><Trash2 className="h-4 w-4" /></button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {frame && (
        <div className="grid gap-3 sm:grid-cols-5">
          <div className="relative select-none overflow-hidden rounded-lg ring-1 ring-white/10 sm:col-span-2"
            onMouseDown={down} onMouseMove={move} onMouseUp={up} onMouseLeave={up} style={{ cursor: op === "inpaint" ? "crosshair" : "default" }}>
            <img src={`${MEDIA}${frame}`} alt="" draggable={false} className="w-full" />
            {op === "inpaint" && box && (
              <div className="pointer-events-none absolute border-2 border-violet-300 bg-violet-400/20"
                style={{ left: `${box[0] / 10}%`, top: `${box[1] / 10}%`, width: `${(box[2] - box[0]) / 10}%`, height: `${(box[3] - box[1]) / 10}%` }} />
            )}
          </div>
          <div className="space-y-2 sm:col-span-3">
            <div className="text-[11px] text-slate-400">Edit the still (studio GPU, a few minutes) — character QC re-checks the result; the old still is kept</div>
            <div className="flex flex-wrap gap-1.5">
              {o.edit_ops.map((k) => (
                <button key={k} onClick={() => pickOp(k)}
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] ${op === k ? "border-violet-400 bg-violet-500/20 text-violet-100" : "border-white/10 text-slate-400"}`}>{OP_LABEL[k] || label(k)}</button>
              ))}
            </div>
            <Input value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder={OP_HELP[op]} className="border-white/10 bg-black/30 text-xs" />
            {op === "inpaint" && <div className="text-[11px] text-slate-500">{box ? `Box ${box.join(", ")}` : "Drag a box on the image"}</div>}
            {(op === "background_ref" || op === "inpaint") && (
              library.length === 0 ? <div className="text-[11px] text-slate-500">No library {op === "inpaint" ? "elements" : "backgrounds"} yet — the idle GPU is still building the Asset Library.</div> : (
                <div className="grid max-h-48 grid-cols-5 gap-1.5 overflow-auto rounded-lg border border-white/10 p-1.5">
                  {library.map((a) => (
                    <button key={a.id} type="button" title={a.subject} onClick={() => setAssetId(assetId === a.id ? "" : a.id)}
                      className={`overflow-hidden rounded ${assetId === a.id ? "ring-2 ring-violet-400" : "opacity-80 hover:opacity-100"}`}>
                      <img alt={a.subject} loading="lazy" src={a.cutout_url || a.url} className="aspect-[9/12] w-full bg-black/30 object-cover" />
                    </button>
                  ))}
                </div>
              )
            )}
            <Button data-testid={`director-edit-${i}`} size="sm" disabled={busy || disabled || (op === "background_ref" ? !assetId : !(prompt.trim() || assetId)) || (op === "inpaint" && !box)} onClick={edit}
              className="bg-violet-500 text-white hover:bg-violet-400">
              {busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Wand2 className="mr-1.5 h-3.5 w-3.5" />} Apply {(OP_LABEL[op] || label(op)).toLowerCase()}
            </Button>
          </div>
        </div>
      )}

      {(chunk.group === undefined || chunk.group === null) && (
        <Button data-testid={`director-split-${i}`} size="sm" variant="outline" disabled={busy || disabled} onClick={split} className="border-white/10 text-xs text-slate-300">
          <Scissors className="mr-1.5 h-3.5 w-3.5" /> Smart Shot — split into a wide + close shot
        </Button>
      )}
    </div>
  );
}
