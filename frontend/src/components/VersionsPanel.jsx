import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Globe, Loader2, Play, Plus } from "lucide-react";
import { api } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { previewVoice, useMyVoices, useRenderOptions, VoiceSelect } from "@/components/RenderPanel";

// Language versions: the same video re-voiced in another language, reusing every image / stock clip / AI clip.
export default function VersionsPanel({ story, channel }) {
  const options = useRenderOptions();
  const [myVoices] = useMyVoices();
  const [versions, setVersions] = useState([]);
  const [lang, setLang] = useState("");
  const [voice, setVoice] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const own = (story.render || {}).language || channel?.language || "hi";

  const load = useCallback(() => api.get(`/stories/${story.id}/versions`).then((r) => setVersions(r.data || [])).catch(() => {}), [story.id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {  // default narrator for a newly picked language: its first neural voice
    const first = ((options?.edge_voices || {})[lang] || [])[0];
    setVoice(first ? `edge:${first}` : "");
  }, [lang, options]);

  if (!options || story.mode === "stitch") return null;
  const taken = new Set(versions.map((v) => v.language || own));
  const choices = Object.entries(options.languages || {}).filter(([k]) => !taken.has(k) && k !== own);
  const isOriginal = !story.source_story_id;

  const create = async () => {
    setBusy(true);
    try {
      const { data } = await api.post(`/stories/${story.id}/language-version`, { language: lang, voice });
      toast.success(`Translating… ${data.reused_clips ? `${data.reused_clips} animated clip(s) and ` : ""}all scene images are reused`);
      navigate(`/stories/${data.story_id}`);
    } catch (e) { toastApiError(e); } finally { setBusy(false); }
  };

  return (
    <div data-testid="versions-panel" className="card-glow space-y-4 rounded-2xl border border-sky-500/20 bg-sky-950/10 p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 font-display text-lg font-semibold text-sky-200"><Globe className="h-5 w-5" /> Language versions</h3>
        {options.prices && <span className="text-[11px] text-slate-500">{options.prices.language_version} tokens per version — images and clips are reused, only narration &amp; captions are new</span>}
      </div>
      {versions.length > 1 && (
        <div className="flex flex-wrap gap-2">
          {versions.map((v) => (
            <Link key={v.id} to={`/stories/${v.id}`}
              className={`rounded-full border px-3 py-1 text-xs ${v.id === story.id ? "border-sky-400/60 bg-sky-500/15 text-sky-200" : "border-white/10 text-slate-300 hover:border-sky-400/40"}`}>
              {v.original ? "Original" : (options.languages || {})[v.language] || v.language} · {v.status.replace("_", " ")}
            </Link>
          ))}
        </div>
      )}
      {isOriginal ? (
        <div className="flex flex-wrap items-center gap-2">
          <select data-testid="version-language-select" value={lang} onChange={(e) => setLang(e.target.value)}
            className="rounded-lg border border-white/15 bg-black/40 px-2 py-1.5 text-xs text-slate-200">
            <option value="">Add a language…</option>
            {choices.map(([k, name]) => <option key={k} value={k}>{name}</option>)}
          </select>
          {lang && (
            <>
              <VoiceSelect testid="version-voice-select" value={voice} onChange={setVoice} language={lang} options={options}
                myVoices={myVoices} allowDefault={!((options.edge_voices || {})[lang] || []).length} />
              <button className="text-sky-300 hover:text-sky-200" title="Hear this voice" onClick={() => previewVoice(voice, lang)}><Play className="h-4 w-4" /></button>
              <Button data-testid="create-version-button" size="sm" disabled={busy} onClick={create}
                className="bg-sky-500 font-semibold text-[#090A0F] hover:bg-sky-400">
                {busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Plus className="mr-1.5 h-3.5 w-3.5" />} Create version
              </Button>
            </>
          )}
        </div>
      ) : (
        <p className="text-xs text-slate-400">
          This is a translated version. The local model translates the narration, so read the script below before rendering:
          names and places sometimes need a fix.
        </p>
      )}
    </div>
  );
}
