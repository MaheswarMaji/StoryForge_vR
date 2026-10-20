import { useState } from "react";
import { CheckCircle2, Loader2, Shuffle } from "lucide-react";
import { api } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";

// Alternative opening lines and thumbnail texts: cheap A/B ideas without re-rendering the whole video.
export default function VariantsPanel({ story, refresh, disabled }) {
  const [busy, setBusy] = useState(false);
  const v = story.variants || {};
  const running = v.status === "running";

  const generate = async () => {
    setBusy(true);
    try {
      await api.post(`/stories/${story.id}/variants`);
      toast.success("Writing hook & thumbnail ideas on the local model — about a minute");
      refresh();
    } catch (e) { toastApiError(e); } finally { setBusy(false); }
  };
  const apply = async (patch, msg) => {
    setBusy(true);
    try { await api.post(`/stories/${story.id}/variants/apply`, patch); toast.success(msg); refresh(); }
    catch (e) { toastApiError(e); } finally { setBusy(false); }
  };

  if (!(story.script?.chunks || []).length || story.mode === "stitch") return null;
  return (
    <div data-testid="variants-panel" className="card-glow space-y-4 rounded-2xl border border-pink-500/20 bg-pink-950/10 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="flex items-center gap-2 font-display text-lg font-semibold text-pink-200"><Shuffle className="h-5 w-5" /> Hook &amp; thumbnail variants</h3>
          <p className="mt-1 text-xs text-slate-400">Try a different opening line (only scene 1 re-renders) or thumbnail text (instant, no re-render). Free.</p>
        </div>
        <Button data-testid="make-variants-button" size="sm" disabled={busy || running || disabled} onClick={generate}
          className="bg-pink-500 font-semibold text-[#090A0F] hover:bg-pink-400">
          {running || busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Shuffle className="mr-1.5 h-3.5 w-3.5" />}
          {v.hooks || v.thumbnails ? "New ideas" : "Suggest variants"}
        </Button>
      </div>
      {v.status === "failed" && <p className="text-xs text-rose-300">Could not write variants: {v.error}</p>}
      {(v.hooks?.length > 0 || v.thumbnails?.length > 0) && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-2">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Opening line</div>
            {(v.hooks || []).map((h, i) => (
              <div key={i} className="flex items-start justify-between gap-3 rounded-xl border border-white/5 bg-black/20 p-3">
                <div>
                  <p className="text-sm text-slate-200">{h.text}</p>
                  {h.technique && <span className="text-[10px] uppercase tracking-wider text-slate-500">{h.technique}</span>}
                </div>
                {v.applied_hook === i ? <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" /> : (
                  <button data-testid={`apply-hook-${i}`} disabled={busy || disabled} onClick={() => apply({ hook: i }, "New hook set — produce again to render scene 1")}
                    className="shrink-0 rounded-lg border border-pink-400/30 px-2 py-1 text-[11px] text-pink-200 hover:bg-pink-500/10 disabled:opacity-50">Use</button>
                )}
              </div>
            ))}
          </div>
          <div className="space-y-2">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Thumbnail text</div>
            {(v.thumbnails || []).map((t, i) => (
              <div key={i} className="flex items-center justify-between gap-3 rounded-xl border border-white/5 bg-black/20 p-3">
                <p className="text-sm font-semibold text-slate-200">{t}</p>
                {v.applied_thumbnail === i ? <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" /> : (
                  <button data-testid={`apply-thumb-${i}`} disabled={busy || disabled} onClick={() => apply({ thumbnail: i }, "Thumbnail updated")}
                    className="shrink-0 rounded-lg border border-pink-400/30 px-2 py-1 text-[11px] text-pink-200 hover:bg-pink-500/10 disabled:opacity-50">Use</button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
