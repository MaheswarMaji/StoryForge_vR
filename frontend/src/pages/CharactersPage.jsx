import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Pencil, Plus, Sparkles, Trash2, Upload, UserRound } from "lucide-react";
import { api } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "sonner";
import { ART_STYLES } from "@/components/ArtStylePicker";

const EMPTY = { name: "", aliases: "", description: "" };

// Character library: approve a character once (bible text + reference portrait) and every story that names it
// reuses the same look — the portrait becomes the studio's reference image and the QC repair portrait.
export default function CharactersPage() {
  const [chars, setChars] = useState([]);
  const [standard, setStandard] = useState([]);
  const [style, setStyle] = useState("painterly_cinematic");
  const [stdFilter, setStdFilter] = useState("");
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [stamp, setStamp] = useState(Date.now());
  const fileRef = useRef(null);
  const uploadFor = useRef(null);

  const load = useCallback(() => api.get(`/characters?style=${style}`).then((r) => {
    setChars(r.data.characters || []); setStandard(r.data.standard || []); setStamp(Date.now());
  }).catch(() => {}), [style]);
  useEffect(() => { load(); }, [load]);
  // poll while a portrait renders on the studio GPU
  useEffect(() => {
    if (!chars.some((c) => ["queued", "rendering"].includes(c.portrait_status))) return undefined;
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [chars, load]);

  const body = () => ({ name: form.name.trim(), description: form.description.trim(),
    aliases: form.aliases.split(",").map((a) => a.trim()).filter(Boolean) });
  const save = async () => {
    setBusy(true);
    try {
      if (editing) await api.put(`/characters/${editing}`, body());
      else await api.post("/characters", body());
      toast.success(editing ? "Character updated" : "Character added — now give it a portrait");
      setForm(EMPTY); setEditing(null); load();
    } catch (e) { toastApiError(e, "Could not save"); } finally { setBusy(false); }
  };
  const edit = (c) => { setEditing(c.id); setForm({ name: c.name, aliases: c.aliases.join(", "), description: c.description }); window.scrollTo(0, 0); };
  const remove = (c) => {
    if (!window.confirm(`Delete ${c.name} from your library? Stories already made keep their images.`)) return;
    api.delete(`/characters/${c.id}`).then(load).catch((e) => toastApiError(e));
  };
  const generate = (c) => api.post(`/characters/${c.id}/portrait/generate`, {})
    .then(() => { toast.success(`Rendering ${c.name}'s portrait on the studio GPU (a few minutes)`); load(); })
    .catch((e) => toastApiError(e));
  const pick = (c) => { uploadFor.current = c; fileRef.current?.click(); };
  const upload = async (e) => {
    const file = e.target.files?.[0]; const c = uploadFor.current;
    e.target.value = "";
    if (!file || !c) return;
    const fd = new FormData(); fd.append("file", file);
    try { await api.post(`/characters/${c.id}/portrait`, fd); toast.success("Portrait saved"); load(); }
    catch (err) { toastApiError(err, "Upload failed"); }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="font-display text-3xl font-extrabold tracking-tight text-slate-100 lg:text-4xl">Character Library</h1>
        <p className="mt-1 text-sm text-slate-400">
          Define a character once and every story that names it (or one of its aliases) uses the same description and
          reference portrait, so Shiva, Ganesha or your own hero look the same across stories and episodes. The portrait is
          also what character QC uses to repair a wrong face.
        </p>
      </div>

      <div className="card-glow space-y-3 rounded-2xl border border-amber-500/20 bg-[#12141F] p-6">
        <h2 className="font-display text-lg font-semibold text-slate-100">{editing ? "Edit character" : "New character"}</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <Input data-testid="char-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Name, e.g. Shiva" className="border-white/10 bg-black/30" />
          <Input value={form.aliases} onChange={(e) => setForm({ ...form, aliases: e.target.value })} placeholder="Aliases, comma-separated, e.g. Mahadev, Bholenath" className="border-white/10 bg-black/30" />
        </div>
        <Textarea data-testid="char-description" rows={4} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })}
          placeholder="Visual description: head and face, skin colour, hair, clothing and colours, ornaments, weapons, mount. Say what makes the character unmistakable (e.g. human face, blue skin, crescent moon in matted hair, tiger-skin dhoti, trident)."
          className="border-white/10 bg-black/30 text-sm" />
        <div className="flex gap-2">
          <Button data-testid="char-save" size="sm" disabled={busy || !form.name.trim() || form.description.trim().length < 10} onClick={save}
            className="bg-amber-500 font-semibold text-[#090A0F] hover:bg-amber-400">
            {busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Plus className="mr-1.5 h-3.5 w-3.5" />} {editing ? "Save changes" : "Add character"}
          </Button>
          {editing && <Button size="sm" variant="ghost" onClick={() => { setEditing(null); setForm(EMPTY); }}>Cancel</Button>}
        </div>
      </div>

      <div className="space-y-3 rounded-2xl border border-white/10 bg-[#12141F] p-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="font-display text-lg font-semibold text-slate-100">Standard characters</h2>
            <p className="text-xs text-slate-400">Shared by every channel: deities, epic figures and everyday people. A story character with the same
              name or alias (Mahadev, Parboti, Ganpati, "Old man", "Mother"…) automatically uses this look. Portraits for every art style are
              rendered on the idle GPU; characters your stories introduce are added to your own library below.</p>
          </div>
          <div className="flex gap-2">
            <select value={style} onChange={(e) => setStyle(e.target.value)} className="rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-xs text-slate-200">
              {ART_STYLES.filter(([k]) => k).map(([k, n]) => <option key={k} value={k}>{n}</option>)}
            </select>
            <select value={stdFilter} onChange={(e) => setStdFilter(e.target.value)} className="rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-xs text-slate-200">
              <option value="">All</option><option value="deity">Deities</option><option value="epic">Epic figures</option><option value="archetype">Everyday people</option>
            </select>
          </div>
        </div>
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-8">
          {standard.filter((c) => !stdFilter || c.kind === stdFilter).map((c) => (
            <div key={c.id} title={`${c.name} — ${c.aliases.join(", ")}\n${c.description}`} className="overflow-hidden rounded-xl border border-white/10 bg-black/20">
              <div className="flex aspect-[9/14] items-center justify-center bg-black/30">
                {c.has_portrait ? <img alt={c.name} loading="lazy" src={`${c.portrait_url}${c.portrait_url.includes("?") ? "&" : "?"}t=${stamp}`} className="h-full w-full object-contain" />
                  : <span className="px-1 text-center text-[10px] text-slate-500">portrait queued for the idle GPU</span>}
              </div>
              <div className="px-1.5 py-1 text-[10px] font-semibold text-slate-200">{c.name}</div>
            </div>
          ))}
        </div>
      </div>

      <h2 className="font-display text-lg font-semibold text-slate-100">My characters</h2>
      <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={upload} />
      {chars.length === 0 ? (
        <p className="text-sm text-slate-500">No characters yet. Add one above, or use "Save to library" on a story's character.</p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {chars.map((c) => (
            <div key={c.id} data-testid={`char-card-${c.id}`} className="flex flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#12141F]">
              <div className="flex aspect-[9/12] items-center justify-center bg-black/40">
                {c.has_portrait
                  ? <img alt={c.name} src={`${c.portrait_url}${c.portrait_url.includes("?") ? "&" : "?"}t=${stamp}`} className="h-full w-full object-contain" />
                  : ["queued", "rendering"].includes(c.portrait_status)
                    ? <span className="flex items-center gap-2 text-xs text-amber-300"><Loader2 className="h-4 w-4 animate-spin" /> Portrait {c.portrait_status}…</span>
                    : <UserRound className="h-16 w-16 text-slate-700" />}
              </div>
              <div className="flex flex-1 flex-col gap-2 p-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-100">{c.name}</div>
                    {c.aliases.length > 0 && <div className="text-xs text-slate-500">{c.aliases.join(" · ")}</div>}
                  </div>
                  <span className="rounded bg-white/5 px-1.5 py-0.5 text-[10px] uppercase text-amber-300">{c.head_type || "human"} head</span>
                </div>
                <p className="line-clamp-4 text-xs text-slate-400">{c.description}</p>
                {c.portrait_status === "failed" && <p className="text-xs text-rose-300">Portrait failed: {c.portrait_error}</p>}
                <div className="mt-auto flex flex-wrap gap-2 pt-2">
                  <Button size="sm" variant="outline" disabled={["queued", "rendering"].includes(c.portrait_status)} onClick={() => generate(c)} className="h-7 border-white/10 text-xs">
                    <Sparkles className="mr-1 h-3 w-3" /> {c.has_portrait ? "Re-render" : "Generate"} portrait
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => pick(c)} className="h-7 border-white/10 text-xs"><Upload className="mr-1 h-3 w-3" /> Upload</Button>
                  <button title="Edit" className="text-slate-400 hover:text-amber-300" onClick={() => edit(c)}><Pencil className="h-4 w-4" /></button>
                  <button title="Delete" className="text-slate-500 hover:text-rose-300" onClick={() => remove(c)}><Trash2 className="h-4 w-4" /></button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
