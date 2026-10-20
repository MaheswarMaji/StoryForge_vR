import { useCallback, useEffect, useState } from "react";
import { AudioWaveform, Captions, Coins, Loader2, Mic2, Monitor, Music, Play, Save, Sparkles } from "lucide-react";
import { api, MEDIA } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { toast } from "sonner";
import { ART_STYLES } from "@/components/ArtStylePicker";

// Per-story render settings (story.render) + live price quote. Defaults come from the owner's saved preset.
export const ASPECTS = { "9:16": "9:16 · Shorts / Reels", "16:9": "16:9 · YouTube video", "1:1": "1:1 · Feed post" };
export const CAPTIONS = { karaoke: "Word-by-word (highlight)", bold: "Bold pop-up words", classic: "Full line (classic)", none: "No captions" };
export const POSITIONS = { bottom: "Bottom", middle: "Middle", top: "Top" };

let optionsCache = null;
export function useRenderOptions() {
  const [opts, setOpts] = useState(optionsCache);
  useEffect(() => {
    if (optionsCache) return;
    api.get("/render/options").then((r) => { optionsCache = r.data; setOpts(r.data); }).catch(() => {});
  }, []);
  return opts;
}

export function useMyVoices() {
  const [voices, setVoices] = useState([]);
  const load = useCallback(() => api.get("/voices").then((r) => setVoices(r.data || [])).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  return [voices, load];
}

const sel = "rounded-lg border border-white/15 bg-black/40 px-2 py-1.5 text-xs text-slate-200 disabled:opacity-50";

export function previewVoice(voice, language) {
  if (!voice) return toast.message("The channel's default voice is used — pick a voice to audition it");
  const t = toast.loading("Generating a voice sample…");
  api.post("/tts/preview", { voice, language: language || "hi" })
    .then((r) => { toast.dismiss(t); new Audio(`${MEDIA}${r.data.url}`).play().catch(() => {}); })
    .catch((e) => { toast.dismiss(t); toastApiError(e, "Voice preview failed"); });
}

// Voice choices for a language: Edge neural voices, the user's cloned voices (Hindi/English), local Kokoro voices.
export function VoiceSelect({ value, onChange, language, options, myVoices, disabled, allowDefault = true, testid }) {
  const edge = (options?.edge_voices || {})[language] || [];
  const canClone = (options?.clone_languages || ["hi", "en"]).includes(language);
  const kokoro = (options?.kokoro_voices || []).filter((v) => (language === "hi" ? /^h/.test(v) : language === "en" ? !/^h/.test(v) : false));
  return (
    <select data-testid={testid} value={value || ""} disabled={disabled} onChange={(e) => onChange(e.target.value)} className={sel}>
      {allowDefault && <option value="">Channel default voice</option>}
      {edge.length > 0 && (
        <optgroup label="Neural voices (free)">
          {edge.map((v) => <option key={v} value={`edge:${v}`}>{v.replace(/^[a-z]{2}-[A-Z]{2}-/, "").replace("Neural", "")} · {v.slice(0, 5)}</option>)}
        </optgroup>
      )}
      {canClone && myVoices?.length > 0 && (
        <optgroup label="My cloned voices">
          {myVoices.map((v) => <option key={v.id} value={v.voice}>{v.name}</option>)}
        </optgroup>
      )}
      {kokoro.length > 0 && (
        <optgroup label="Local voices">
          {kokoro.map((v) => <option key={v} value={`kokoro:${v}`}>{v}</option>)}
        </optgroup>
      )}
    </select>
  );
}

function Field({ icon: Icon, label, children }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500"><Icon className="h-3.5 w-3.5" />{label}</span>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

export default function RenderPanel({ story, channel, refresh, disabled }) {
  const options = useRenderOptions();
  const [myVoices] = useMyVoices();
  const [quote, setQuote] = useState(null);
  const [saving, setSaving] = useState(false);
  const render = { ...(options?.defaults || {}), ...(story.render || {}) };
  const language = render.language || channel?.language || "hi";
  const isStock = story.mode === "stock";
  const isStitch = story.mode === "stitch";

  const loadQuote = useCallback(() => {
    api.get(`/stories/${story.id}/quote`).then((r) => setQuote(r.data)).catch(() => setQuote(null));
  }, [story.id]);
  // re-quote whenever anything that affects price changes
  const renderKey = JSON.stringify(story.render || {});
  useEffect(() => { loadQuote(); }, [loadQuote, story.mode, story.clip_coverage, story.clip_engine, renderKey, story.status]);

  const save = async (patch) => {
    setSaving(true);
    try {
      await api.put(`/stories/${story.id}/render`, { render: patch });
      await refresh();
    } catch (e) { toastApiError(e, "Could not save the setting"); }
    finally { setSaving(false); }
  };
  const saveDefault = () => api.put("/me/render-preset", { render: story.render || {} })
    .then(() => toast.success("Saved as your default for new videos"))
    .catch((e) => toastApiError(e));

  if (!options) return null;
  const tracks = options.music_tracks || [];
  const off = disabled || saving;
  return (
    <div data-testid="render-panel" className="card-glow space-y-5 rounded-2xl border border-violet-500/20 bg-violet-950/10 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="flex items-center gap-2 font-display text-lg font-semibold text-violet-200"><Monitor className="h-5 w-5" /> Look &amp; sound</h3>
        <div className="flex items-center gap-3">
          {saving && <Loader2 className="h-4 w-4 animate-spin text-violet-300" />}
          <button data-testid="save-preset-button" disabled={off} onClick={saveDefault}
            className="flex items-center gap-1.5 rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:border-violet-400/40 disabled:opacity-50">
            <Save className="h-3.5 w-3.5" /> Use as my default
          </button>
        </div>
      </div>

      <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        <Field icon={Monitor} label="Format">
          <select data-testid="aspect-select" value={render.aspect} disabled={off} onChange={(e) => save({ aspect: e.target.value })} className={sel}>
            {Object.entries(ASPECTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
        <Field icon={Captions} label="Captions">
          <select data-testid="captions-select" value={render.captions} disabled={off} onChange={(e) => save({ captions: e.target.value })} className={sel}>
            {Object.entries(CAPTIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          {render.captions !== "none" && (
            <select data-testid="caption-pos-select" value={render.caption_pos} disabled={off} onChange={(e) => save({ caption_pos: e.target.value })} className={sel}>
              {Object.entries(POSITIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          )}
        </Field>
        {!isStock && !isStitch && (
          <Field icon={Sparkles} label="Still-image motion">
            <select data-testid="motion-select" value={render.motion} disabled={off} onChange={(e) => save({ motion: e.target.value })} className={sel}>
              <option value="kenburns">Zoom &amp; pan (fast)</option>
              <option value="parallax" disabled={!options.parallax}>3D parallax + light &amp; mist{options.prices ? ` (+${options.prices.parallax_extra})` : ""}</option>
            </select>
            {render.motion === "parallax" && (
              <label className="flex items-center gap-1.5 text-[11px] text-slate-400">
                <input type="checkbox" checked={render.fx !== "none"} disabled={off} onChange={(e) => save({ fx: e.target.checked ? "auto" : "none" })} />
                mood lighting
              </label>
            )}
          </Field>
        )}
        <Field icon={Music} label="Music">
          <select data-testid="music-select" value={render.music} disabled={off} onChange={(e) => save({ music: e.target.value })} className={sel}>
            <option value="auto">Auto — library track for the mood{tracks.length ? "" : " (generated until tracks are added)"}</option>
            <option value="synth">Generated soundtrack</option>
            <option value="none">No music</option>
            {options.music_moods.map((m) => {
              const t = tracks.filter((x) => x.mood === m);
              return t.length ? <optgroup key={m} label={`Library · ${m}`}>{t.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</optgroup> : null;
            })}
          </select>
          {render.music?.startsWith("lib:") && (
            <button className="text-violet-300 hover:text-violet-200" title="Play track" onClick={() => {
              const t = tracks.find((x) => x.id === render.music); if (t) new Audio(`${MEDIA}${t.url}`).play().catch(() => {});
            }}><Play className="h-4 w-4" /></button>
          )}
        </Field>
        <Field icon={Sparkles} label="Art style (new stills)">
          <select data-testid="art-style-select" value={render.art_style || ""} disabled={off} onChange={(e) => save({ art_style: e.target.value })} className={sel}>
            {ART_STYLES.map(([k, name]) => <option key={k || "default"} value={k}>{name}</option>)}
          </select>
        </Field>
        <Field icon={Monitor} label="Finish">
          <select data-testid="finish-select" value={render.finish || "cinematic"} disabled={off} onChange={(e) => save({ finish: e.target.value })} className={sel}>
            <option value="cinematic">Cinematic (one grade, vignette, fine film grain)</option>
            <option value="clean">Clean</option>
          </select>
        </Field>
        <Field icon={Monitor} label="Scene transitions">
          <select data-testid="transition-select" value={render.transition || "dissolve"} disabled={off} onChange={(e) => save({ transition: e.target.value })} className={sel}>
            <option value="dissolve">Soft dissolve (0.25 s)</option>
            <option value="cut">Hard cut</option>
          </select>
        </Field>
        <Field icon={AudioWaveform} label="Sound effects">
          <select data-testid="sfx-select" value={render.sfx || "auto"} disabled={off} onChange={(e) => save({ sfx: e.target.value })} className={sel}>
            <option value="auto">Auto — scene sounds (fire, wind, bells…) under the narration</option>
            <option value="off">Off</option>
          </select>
        </Field>
        <Field icon={Mic2} label={`Narrator · ${(options.languages || {})[language] || language}`}>
          <VoiceSelect testid="voice-select" value={render.voice} onChange={(v) => save({ voice: v })} language={language}
            options={options} myVoices={myVoices} disabled={off} />
          <button data-testid="voice-preview-button" className="text-violet-300 hover:text-violet-200" title="Hear this voice"
            onClick={() => previewVoice(render.voice, language)}><Play className="h-4 w-4" /></button>
        </Field>
      </div>

      {quote && (
        <div data-testid="price-quote" className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-amber-500/20 bg-amber-950/10 px-4 py-3 text-xs">
          <span className="flex items-center gap-1.5 font-semibold text-amber-300"><Coins className="h-4 w-4" /> Next render: {quote.total} tokens</span>
          <span className="text-slate-400">{quote.lines.map((l) => `${l.label} ${l.amount}`).join(" · ")}</span>
          {quote.per_clip > 0 && <span className="text-slate-500">Clip scenes that fall back to a still are refunded ({quote.per_clip} each).</span>}
          {quote.balance != null && <span className={`ml-auto ${quote.balance < quote.total ? "text-rose-300" : "text-slate-500"}`}>Balance {quote.balance}</span>}
        </div>
      )}
    </div>
  );
}
