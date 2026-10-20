import { useCallback, useEffect, useRef, useState } from "react";
import { AudioWaveform, Loader2, Play, Trash2, Upload } from "lucide-react";
import { api, MEDIA } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";

// Admin: scene sound-effects library by tag. Tags without recordings fall back to synthesised sounds.
export default function SoundLibrary() {
  const [tags, setTags] = useState([]);
  const [open, setOpen] = useState("");
  const [tag, setTag] = useState("fire");
  const [license, setLicense] = useState("");
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);
  const load = useCallback(() => api.get("/sfx").then((r) => setTags(r.data.tags || [])).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  const play = (f) => new Audio(`${MEDIA}${f.url}`).play().catch(() => {});
  const remove = (t, f) => window.confirm(`Delete ${f.title}?`) && api.delete(`/admin/sfx?tag=${t}&name=${encodeURIComponent(f.name)}`).then(load).catch((e) => toastApiError(e));
  const upload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const fd = new FormData(); fd.append("tag", tag); fd.append("license", license); fd.append("file", file);
      await api.post("/admin/sfx", fd); toast.success("Sound added");
      fileRef.current.value = ""; load();
    } catch (e) { toastApiError(e, "Upload failed"); } finally { setBusy(false); }
  };
  const total = tags.reduce((n, t) => n + t.files.length, 0);
  return (
    <div data-testid="sound-library-card" className="card-glow space-y-4 rounded-2xl border border-teal-500/20 bg-[#12141F] p-6">
      <div>
        <h2 className="flex items-center gap-2 font-display text-lg font-semibold text-slate-100"><AudioWaveform className="h-5 w-5 text-teal-300" /> Sound-effects library</h2>
        <p className="mt-1 text-xs text-slate-400">
          {total} recorded sounds. Scenes get up to two sounds placed under the narration; a tag without recordings uses a
          synthesised sound. Collected sounds are CC0 / public domain / CC BY from Wikimedia Commons, verified by an audio
          classifier; CC BY credits are added to video descriptions automatically.
        </p>
      </div>
      <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {tags.map((t) => (
          <button key={t.tag} onClick={() => setOpen(open === t.tag ? "" : t.tag)}
            className={`rounded-lg border px-2 py-1.5 text-left text-xs ${open === t.tag ? "border-teal-400 bg-teal-500/10" : "border-white/10"} ${t.files.length ? "text-slate-200" : "text-slate-500"}`}>
            {t.tag} <span className="text-slate-500">· {t.files.length || "synth"}</span>
          </button>
        ))}
      </div>
      {open && (
        <div className="divide-y divide-white/5 rounded-xl border border-white/5">
          {(tags.find((t) => t.tag === open)?.files || []).map((f) => (
            <div key={f.name} className="flex items-center justify-between gap-3 px-4 py-2 text-xs">
              <span className="min-w-0 truncate text-slate-300">{f.title} <span className="text-slate-500">· {f.license}{f.clap ? ` · match ${Math.round(f.clap * 100)}%` : ""}</span></span>
              <span className="flex shrink-0 items-center gap-3">
                {f.source && <a href={f.source} target="_blank" rel="noreferrer" className="text-slate-500 hover:text-slate-300">source</a>}
                <button title="Play" className="text-teal-300" onClick={() => play(f)}><Play className="h-4 w-4" /></button>
                <button title="Delete" className="text-slate-500 hover:text-rose-300" onClick={() => remove(open, f)}><Trash2 className="h-4 w-4" /></button>
              </span>
            </div>
          ))}
          {!(tags.find((t) => t.tag === open)?.files || []).length && <div className="px-4 py-2 text-xs text-slate-500">No recordings — synthesised sound in use.</div>}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-4">
        <select value={tag} onChange={(e) => setTag(e.target.value)} className="rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-slate-200">
          {tags.map((t) => <option key={t.tag} value={t.tag}>{t.tag}</option>)}
        </select>
        <Input value={license} onChange={(e) => setLicense(e.target.value)} placeholder="Licence (required), e.g. CC0" className="border-white/10 bg-black/30 text-sm" />
        <input ref={fileRef} type="file" accept="audio/*" className="text-xs text-slate-400 file:mr-2 file:rounded-lg file:border-0 file:bg-white/10 file:px-2 file:py-1.5 file:text-xs file:text-slate-200" />
        <Button size="sm" disabled={busy || !license.trim()} onClick={upload} className="bg-teal-500 font-semibold text-[#090A0F] hover:bg-teal-400">
          {busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Upload className="mr-1.5 h-3.5 w-3.5" />} Add sound
        </Button>
      </div>
    </div>
  );
}
