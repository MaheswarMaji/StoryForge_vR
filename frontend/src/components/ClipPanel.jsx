import { CheckCircle2, Film, ImageIcon } from "lucide-react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import ClipOptions, { COVERAGE, ENGINES } from "@/components/ClipOptions";

const FALLBACK = { parallax: "3D parallax", kenburns: "zoom & pan", stock: "stock clip" };

// Clip-mode settings (editable until rendering starts) + per-scene clip report from the last render.
export default function ClipPanel({ story, refresh, disabled }) {
  if (story.mode !== "clip") return null;
  const coverage = story.clip_coverage || "mix";
  const engine = story.clip_engine || "studio";
  const cloudModel = story.clip_cloud_model || "minimax_h3";
  const report = story.media?.clip_report || {};
  const plan = story.media?.clip_plan || [];
  const rows = Object.values(report).sort((a, b) => a.index - b.index);

  const save = async (patch) => {
    try {
      await api.put(`/stories/${story.id}/config`, patch);
      refresh();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Could not change clip settings");
    }
  };

  return (
    <div data-testid="clip-panel" className="card-glow space-y-4 rounded-2xl border border-fuchsia-500/15 bg-[#12141F] p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-display text-lg font-semibold text-fuchsia-200"><Film className="h-5 w-5" /> AI video clips</h2>
        <span className="text-xs text-slate-400">{COVERAGE[coverage]?.label} · {ENGINES[engine]?.label}{engine === "cloud" ? ` · ${cloudModel}` : ""}{plan.length ? ` · ${plan.length} scene(s) animated` : ""}</span>
      </div>
      {disabled ? (
        <p className="text-xs text-slate-500">Rendering — clip settings are locked until it finishes. {story.stage}</p>
      ) : (
        <ClipOptions compact coverage={coverage} setCoverage={(v) => save({ clip_coverage: v })}
          engine={engine} setEngine={(v) => v !== engine && save({ clip_engine: v })}
          cloudModel={cloudModel} setCloudModel={(v) => v !== cloudModel && save({ clip_cloud_model: v })} />
      )}
      {rows.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-white/5">
          <table className="w-full text-left text-xs">
            <thead className="bg-black/30 uppercase tracking-wider text-slate-500">
              <tr><th className="px-4 py-2 font-medium">Scene</th><th className="px-3 py-2 font-medium">Result</th><th className="px-3 py-2 font-medium">Engine · takes</th><th className="px-3 py-2 font-medium">QC notes (advisory)</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.index} data-testid="clip-report-row" className="border-t border-white/5 align-top">
                  <td className="px-4 py-2 font-mono2 text-slate-300">{r.index + 1}</td>
                  <td className="px-3 py-2">
                    {r.status === "animated"
                      ? <span className="flex items-center gap-1 text-emerald-300"><CheckCircle2 className="h-3.5 w-3.5" /> animated</span>
                      : <span className="flex items-center gap-1 text-amber-300" title={r.reason}><ImageIcon className="h-3.5 w-3.5" /> still instead{r.fallback ? ` (${FALLBACK[r.fallback] || r.fallback})` : ""} · refunded</span>}
                  </td>
                  <td className="px-3 py-2 text-slate-400">{r.engine === "reused" ? "Reused from original" : ENGINES[r.engine]?.label || r.engine}{r.model ? ` · ${r.model}` : ""} · {r.takes}
                    {r.at && <div data-testid="clip-report-when" className="text-[11px] text-slate-500">{r.source === "director" ? "director re-animation" : (r.source || "render")} · {r.at.replace("T", " ").slice(0, 16)} UTC</div>}
                  </td>
                  <td className="max-w-md px-3 py-2 text-slate-500">
                    {r.status !== "animated" && r.reason ? <div className="text-amber-200/80">{r.reason}</div> : null}
                    {[...(r.qc?.hard_fail || []), ...(r.qc?.advisory || [])].join(" · ") || (r.status === "animated" ? "no flags" : "")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
