import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Clapperboard, Cloud, Cpu, Film, Layers, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { useRenderOptions } from "@/components/RenderPanel";

// Shared choice for clip mode: how much of the video is animated, and which engine animates it.
// Clips always start from the scene's approved (character-locked) still, so identity is carried by the image.
export const COVERAGE = {
  mix: { label: "Slides + clips mix", hint: "Hook, twist, climax & ending animated (up to 4 scenes); other scenes are stills." },
  full: { label: "Full clips video", hint: "Every scene animated. Runs in the background." },
};
export const ENGINES = {
  studio: { label: "Local Studio", hint: "Wan2.2 on your studio GPU queue · no API cost · slower" },
  gemini_veo: { label: "Google Veo", hint: "Uses your own Gemini API key · fast · billed by Google" },
  cloud: { label: "Cloud (premium)", hint: "Seedance · MiniMax · Wan · Kling · best motion · priced per second" },
};

const pill = (active, tone) => `flex flex-col gap-1 rounded-xl border p-3 text-left transition-colors ${active
  ? `${tone} text-slate-100` : "border-white/10 bg-black/30 text-slate-400 hover:border-white/20"}`;

export default function ClipOptions({ coverage, setCoverage, engine, setEngine, cloudModel, setCloudModel, compact = false }) {
  const [hasGemini, setHasGemini] = useState(null);
  const [hasFal, setHasFal] = useState(false);
  const options = useRenderOptions();
  useEffect(() => {
    api.get("/settings/api-keys").then((r) => { setHasGemini(!!r.data?.GEMINI_API_KEY?.set); setHasFal(!!r.data?.FAL_KEY?.set); })
      .catch(() => setHasGemini(false));
  }, []);
  const cloudOk = hasFal || options?.cloud_platform;
  const perSec = options?.prices?.cloud_tokens_per_sec || {};
  useEffect(() => {
    if (engine === "gemini_veo" && hasGemini === false) setEngine("studio");
  }, [engine, hasGemini, setEngine]);

  return (
    <div data-testid="clip-options" className={`space-y-4 rounded-2xl border border-fuchsia-500/20 bg-fuchsia-950/10 ${compact ? "p-4" : "p-5"}`}>
      <div>
        <label className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-fuchsia-200/80"><Layers className="h-3.5 w-3.5" /> Clip coverage</label>
        <div className="grid gap-2.5 sm:grid-cols-2">
          {Object.entries(COVERAGE).map(([k, v]) => (
            <button key={k} type="button" data-testid={`clip-coverage-${k}`} onClick={() => setCoverage(k)}
              className={pill(coverage === k, "border-fuchsia-500/60 bg-fuchsia-500/10")}>
              <span className="flex items-center gap-1.5 text-xs font-semibold">{k === "mix" ? <Clapperboard className="h-4 w-4" /> : <Film className="h-4 w-4" />} {v.label}</span>
              <span className="text-[10px] leading-snug text-slate-500">{v.hint}{engine === "studio" && options?.clip_gpu_minutes
                ? ` Local Studio: ~${options.clip_gpu_minutes} GPU-min per animated scene.` : ""}</span>
            </button>
          ))}
        </div>
      </div>
      <div>
        <label className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-fuchsia-200/80"><Sparkles className="h-3.5 w-3.5" /> Clip engine</label>
        <div className="grid gap-2.5 sm:grid-cols-3">
          {Object.entries(ENGINES).map(([k, v]) => {
            const locked = (k === "gemini_veo" && hasGemini === false) || (k === "cloud" && !cloudOk);
            return (
              <button key={k} type="button" data-testid={`clip-engine-${k}`} disabled={locked} onClick={() => setEngine(k)}
                className={`${pill(engine === k, "border-cyan-500/60 bg-cyan-500/10")} ${locked ? "cursor-not-allowed opacity-50" : ""}`}>
                <span className="flex items-center gap-1.5 text-xs font-semibold">{k === "studio" ? <Cpu className="h-4 w-4" /> : k === "cloud" ? <Cloud className="h-4 w-4" /> : <Sparkles className="h-4 w-4" />} {v.label}</span>
                <span className="text-[10px] leading-snug text-slate-500">{locked ? (k === "cloud" ? "Add your FAL_KEY in Integrations to use cloud models" : "Add your GEMINI_API_KEY in Integrations to use Veo") : v.hint}</span>
              </button>
            );
          })}
        </div>
        {engine === "cloud" && options?.cloud_models && (
          <div data-testid="cloud-model-picker" className="mt-3 grid gap-2 sm:grid-cols-2">
            {options.cloud_models.map((m) => (
              <button key={m.id} type="button" data-testid={`cloud-model-${m.id}`} onClick={() => setCloudModel && setCloudModel(m.id)}
                className={pill((cloudModel || "minimax_h3") === m.id, "border-sky-500/60 bg-sky-500/10")}>
                <span className="text-xs font-semibold">{m.label}</span>
                <span className="text-[10px] leading-snug text-slate-500">
                  {m.note} · {hasFal ? `your fal key (~$${(m.usd_per_s * 8).toFixed(2)} per 8 s scene) + ${options.prices?.cloud_own_key_per_scene ?? 5} tokens`
                    : `${perSec[m.id] ?? "?"} tokens per second (~${(perSec[m.id] || 0) * 8} per 8 s scene)`}
                </span>
              </button>
            ))}
          </div>
        )}
        {hasGemini === false && (
          <p className="mt-2 text-[11px] text-slate-500">Veo needs your own key — <Link to="/settings" className="text-cyan-300 hover:underline">add it in Integrations</Link>.</p>
        )}
      </div>
      <p className="text-[11px] leading-relaxed text-slate-500">
        Scene stills are always built locally first. Each clip animates its approved, character-locked still (it becomes the first frame) and is
        checked against it; a failed take is retried once, then that scene falls back to a slide — you review everything before publishing.
      </p>
    </div>
  );
}
