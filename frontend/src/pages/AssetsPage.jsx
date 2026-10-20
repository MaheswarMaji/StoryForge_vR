import { useCallback, useEffect, useState } from "react";
import { Boxes, Loader2, Pause, Play } from "lucide-react";
import { api } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ART_STYLES } from "@/components/ArtStylePicker";

const label = (k) => k.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const styleName = (k) => (ART_STYLES.find(([s]) => s === k) || [k, label(k)])[1];

// 2D asset library: backgrounds (locations without people) and elements (people, animals, trees, vehicles, props with
// transparent cut-outs) in every art style, generated automatically while the GPU is idle.
export default function AssetsPage() {
  const [data, setData] = useState({ assets: [], categories: {}, styles: [] });
  const [stats, setStats] = useState(null);
  const [f, setF] = useState({ style: "painterly_cinematic", category: "", kind: "", q: "" });
  const [me, setMe] = useState({});
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
    api.get(`/assets?${qs}`).then((r) => setData(r.data)).catch(() => {});
    api.get("/assets/stats").then((r) => setStats(r.data)).catch(() => {});
  }, [f]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { api.get("/auth/me").then((r) => setMe(r.data || {})).catch(() => {}); }, []);
  useEffect(() => { const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);

  const togglePause = async () => {
    setBusy(true);
    try { const r = await api.post("/admin/assets/pause", { paused: !stats?.paused }); setStats(r.data); }
    catch (e) { toastApiError(e); } finally { setBusy(false); }
  };
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const sel = "rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-slate-200";
  const pct = stats ? Math.round((stats.done / Math.max(1, stats.planned)) * 100) : 0;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl font-extrabold tracking-tight text-slate-100 lg:text-4xl">Asset Library</h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-400">
            Reusable 2D backgrounds (villages, towns, palaces, temples, forests, deserts, heavens…) and elements (people,
            animals, trees, vehicles, props — with transparent cut-outs) in every art style, generated in the background
            whenever the GPU is idle. It works both ways: every video takes the locations and elements it needs from here,
            anything a video needs that is missing is queued for rendering, and each finished video adds its approved
            scenes and characters back to the library.
          </p>
        </div>
        {stats && (
          <div className="rounded-xl border border-white/10 bg-[#12141F] px-4 py-3 text-xs text-slate-300">
            <div className="flex items-center gap-2 font-semibold text-slate-100"><Boxes className="h-4 w-4 text-amber-300" /> {stats.done} / {stats.planned} assets ({pct}%)</div>
            <div className="mt-2 h-1.5 w-56 overflow-hidden rounded bg-white/10"><div className="h-full bg-amber-400" style={{ width: `${pct}%` }} /></div>
            <div className="mt-1 text-slate-500">{stats.demanded || 0} subjects requested by videos · {stats.harvested || 0} harvested from videos</div>
            <div className="mt-1 text-slate-500">{stats.paused ? "Generation paused" : stats.pending_batch ? "Rendering a batch on the idle GPU…" : "Waiting for an idle GPU"}</div>
            {me.is_admin && (
              <Button size="sm" variant="outline" disabled={busy} onClick={togglePause} className="mt-2 h-7 border-white/10 text-xs">
                {busy ? <Loader2 className="mr-1 h-3 w-3 animate-spin" /> : stats.paused ? <Play className="mr-1 h-3 w-3" /> : <Pause className="mr-1 h-3 w-3" />}
                {stats.paused ? "Resume generation" : "Pause generation"}
              </Button>
            )}
          </div>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <select value={f.style} onChange={set("style")} className={sel}>
          <option value="">All styles</option>
          {data.styles.map((s) => <option key={s} value={s}>{styleName(s)}</option>)}
        </select>
        <select value={f.kind} onChange={set("kind")} className={sel}>
          <option value="">Backgrounds + elements</option><option value="background">Backgrounds</option><option value="element">Elements</option><option value="scene">Scenes from videos</option>
        </select>
        <select value={f.category} onChange={set("category")} className={sel}>
          <option value="">All categories</option>
          {Object.keys(data.categories).map((c) => <option key={c} value={c}>{label(c)}</option>)}
        </select>
        <Input value={f.q} onChange={set("q")} placeholder="Search: elephant, palace, river…" className="border-white/10 bg-black/30 text-sm" />
      </div>

      {data.assets.length === 0 ? (
        <p className="text-sm text-slate-500">Nothing here yet — assets appear as the idle GPU renders them.</p>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          {data.assets.map((a) => (
            <a key={a.id} href={a.cutout_url || a.url} target="_blank" rel="noreferrer" title={a.subject}
              className="group overflow-hidden rounded-xl border border-white/10 bg-[#12141F] hover:border-amber-400/50">
              <div className={`flex aspect-[9/12] items-center justify-center ${a.kind === "element" ? "bg-[repeating-conic-gradient(#1f2433_0%_25%,#171b27_0%_50%)] [background-size:16px_16px]" : "bg-black/30"}`}>
                <img alt={a.subject} loading="lazy" src={a.cutout_url || a.url} className={a.kind === "element" ? "max-h-full max-w-full object-contain p-2" : "h-full w-full object-cover"} />
              </div>
              <div className="px-2 py-1.5 text-[10px] leading-snug text-slate-300">
                <span className="text-amber-300">{label(a.category)}</span> · {a.subject}
                {!f.style && <div className="text-slate-500">{styleName(a.style)}</div>}
              </div>
            </a>
          ))}
        </div>
      )}
    </div>
  );
}
