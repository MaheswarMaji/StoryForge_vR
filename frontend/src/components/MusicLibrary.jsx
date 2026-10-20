import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Music, Play, Trash2, Upload } from "lucide-react";
import { api, MEDIA } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";

const MOODS = ["devotional", "suspense", "horror", "moral", "action", "sad", "happy"];

// Admin: royalty-free background music by mood. "Auto" music picks from here (else the generated soundtrack).
export default function MusicLibrary() {
  const [tracks, setTracks] = useState([]);
  const [form, setForm] = useState({ mood: "devotional", title: "", license: "", source: "", attribution: "" });
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);
  const load = useCallback(() => api.get("/music").then((r) => setTracks(r.data || [])).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);

  const upload = async () => {
    setBusy(true);
    try {
      const fd = new FormData();
      Object.entries(form).forEach(([k, v]) => fd.append(k, v));
      fd.append("file", file);
      await api.post("/admin/music", fd);
      toast.success("Track added");
      setForm((f) => ({ ...f, title: "", source: "", attribution: "" })); setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      load();
    } catch (e) { toastApiError(e, "Upload failed"); } finally { setBusy(false); }
  };
  const remove = (t) => api.delete(`/admin/music?track=${encodeURIComponent(t.id)}`).then(load).catch((e) => toastApiError(e));
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  return (
    <div data-testid="music-library-card" className="card-glow space-y-4 rounded-2xl border border-teal-500/20 bg-[#12141F] p-6">
      <div>
        <h2 className="flex items-center gap-2 font-display text-lg font-semibold text-slate-100"><Music className="h-5 w-5 text-teal-300" /> Music library</h2>
        <p className="mt-1 text-xs text-slate-400">
          Royalty-free tracks by mood. Videos with music on "Auto" use a track for their mood (stable per story); moods without
          tracks use the generated soundtrack. Only upload music you may use commercially, and record its licence.
        </p>
      </div>
      {tracks.length > 0 && (
        <div className="max-h-72 divide-y divide-white/5 overflow-auto rounded-xl border border-white/5">
          {tracks.map((t) => (
            <div key={t.id} className="flex items-center justify-between gap-3 px-4 py-2 text-sm">
              <span className="min-w-0 truncate text-slate-200">
                <span className="mr-2 rounded bg-white/5 px-1.5 py-0.5 text-[10px] uppercase text-teal-300">{t.mood}</span>
                {t.title} <span className="text-xs text-slate-500">· {t.duration ? `${Math.round(t.duration)}s · ` : ""}{t.license}</span>
              </span>
              <span className="flex shrink-0 items-center gap-3">
                <button title="Play" className="text-teal-300" onClick={() => new Audio(`${MEDIA}${t.url}`).play().catch(() => {})}><Play className="h-4 w-4" /></button>
                <button title="Delete" className="text-slate-500 hover:text-rose-300" onClick={() => remove(t)}><Trash2 className="h-4 w-4" /></button>
              </span>
            </div>
          ))}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <select data-testid="music-mood-select" value={form.mood} onChange={set("mood")} className="rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-slate-200">
          {MOODS.map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
        <Input value={form.title} onChange={set("title")} placeholder="Title" className="border-white/10 bg-black/30 text-sm" />
        <Input data-testid="music-license-input" value={form.license} onChange={set("license")} placeholder="Licence (required)" className="border-white/10 bg-black/30 text-sm" />
        <Input value={form.source} onChange={set("source")} placeholder="Source URL" className="border-white/10 bg-black/30 text-sm" />
        <input ref={fileRef} type="file" accept="audio/*" onChange={(e) => setFile(e.target.files?.[0] || null)}
          className="text-xs text-slate-400 file:mr-2 file:rounded-lg file:border-0 file:bg-white/10 file:px-2 file:py-1.5 file:text-xs file:text-slate-200" />
      </div>
      <Input value={form.attribution} onChange={set("attribution")}
        placeholder='Credit line if the licence requires one (CC BY), e.g. Music: "Title" by Artist, licensed under CC BY 4.0 — added to video descriptions'
        className="border-white/10 bg-black/30 text-sm" />
      <Button data-testid="music-upload-button" size="sm" disabled={busy || !file || !form.license.trim()} onClick={upload}
        className="bg-teal-500 font-semibold text-[#090A0F] hover:bg-teal-400">
        {busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Upload className="mr-1.5 h-3.5 w-3.5" />} Add track
      </Button>
    </div>
  );
}
