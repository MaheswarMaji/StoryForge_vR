import { AlertTriangle, RefreshCw, ShieldCheck } from "lucide-react";

// Character-consistency QC of the scene images (backend: services/vision_qc + pipeline.frame_gate).
// A failing scene was already regenerated automatically; what is left here needs a human decision.
export default function CharacterQCPanel({ story, regen, busy }) {
  const qc = story.media?.frame_qc || {};
  const rows = Object.entries(qc).map(([k, v]) => ({ index: Number(k), ...v })).sort((a, b) => a.index - b.index);
  if (!rows.length) return null;
  const failed = rows.filter((r) => r.ok === false);
  const checked = rows.filter((r) => !r.skipped);
  const regenerated = rows.filter((r) => r.attempts > 0);
  const notes = rows.filter((r) => (r.advisory || []).length);

  return (
    <div data-testid="character-qc-panel" className={`card-glow space-y-3 rounded-2xl border p-6 ${failed.length ? "border-rose-500/30 bg-rose-950/10" : "border-emerald-500/20 bg-emerald-950/10"}`}>
      <h3 className={`flex items-center gap-2 font-display text-lg font-semibold ${failed.length ? "text-rose-200" : "text-emerald-200"}`}>
        {failed.length ? <AlertTriangle className="h-5 w-5" /> : <ShieldCheck className="h-5 w-5" />}
        Character QC — {failed.length ? `${failed.length} scene(s) need attention` : `all ${checked.length} checked scene(s) passed`}
      </h3>
      <p className="text-xs text-slate-400">
        Every scene image is checked against the character sheet (who is in it, whose head and face each figure has) before it is
        animated. Failing images are regenerated from scratch automatically{regenerated.length ? ` — ${regenerated.length} scene(s) were regenerated this way` : ""}.
      </p>
      {failed.map((r) => (
        <div key={r.index} className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-rose-500/20 bg-black/20 p-3">
          <div className="text-sm text-rose-100">
            <span className="font-semibold">Scene {r.index + 1}</span>: {(r.issues || []).join(" · ")}
            {r.attempts > 0 && <span className="text-xs text-slate-400"> (still failing after {r.attempts} regeneration{r.attempts > 1 ? "s" : ""})</span>}
          </div>
          <button data-testid={`qc-regen-${r.index}`} disabled={busy} onClick={() => regen(r.index, "visual")}
            className="flex items-center gap-1.5 rounded-lg border border-rose-400/40 px-2.5 py-1 text-xs text-rose-200 hover:bg-rose-500/10 disabled:opacity-50">
            <RefreshCw className="h-3.5 w-3.5" /> Regenerate image
          </button>
        </div>
      ))}
      {notes.length > 0 && (
        <details className="text-xs text-slate-400">
          <summary className="cursor-pointer">Reviewer notes from the vision model ({notes.length}) — advisory, check by eye</summary>
          <ul className="mt-2 space-y-1">
            {notes.map((r) => <li key={r.index}>Scene {r.index + 1}: {r.advisory.join(" · ")}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}
