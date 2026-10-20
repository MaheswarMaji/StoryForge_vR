import { useRef, useState } from "react";
import { Loader2, Mic2, Play, Trash2, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { toastApiError } from "@/lib/wallet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import { previewVoice, useMyVoices, useRenderOptions } from "@/components/RenderPanel";

// Cloned narrator voices (XTTS, local CPU). Consent is recorded with every upload.
export default function VoiceLibrary() {
  const [voices, reload] = useMyVoices();
  const options = useRenderOptions();
  const [name, setName] = useState("");
  const [consent, setConsent] = useState(false);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);

  const upload = async () => {
    if (!file) return toast.error("Choose a recording first");
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("name", name || "My voice");
      fd.append("consent", consent ? "true" : "false");
      fd.append("file", file);
      await api.post("/voices", fd);
      toast.success("Voice ready — pick it as the narrator in any Hindi or English story");
      setName(""); setFile(null); setConsent(false);
      if (fileRef.current) fileRef.current.value = "";
      reload();
    } catch (e) { toastApiError(e, "Upload failed"); } finally { setBusy(false); }
  };
  const remove = (v) => api.delete(`/voices/${v.id}`).then(() => { toast.success("Voice deleted"); reload(); }).catch((e) => toastApiError(e));

  return (
    <div data-testid="voice-library-card" className="card-glow space-y-4 rounded-2xl border border-violet-500/20 bg-[#12141F] p-6">
      <div>
        <h3 className="flex items-center gap-2 font-display text-lg font-semibold text-violet-200"><Mic2 className="h-5 w-5" /> My narrator voices</h3>
        <p className="mt-1 text-xs leading-relaxed text-slate-400">
          Upload 10–30 seconds of clear speech (no music) and narrate stories in that voice — Hindi and English.
          Runs on the studio server; {options?.prices ? `+${options.prices.clone_voice_extra} tokens per video` : "small surcharge per video"}.
        </p>
      </div>
      {voices.length > 0 && (
        <div className="divide-y divide-white/5 rounded-xl border border-white/5">
          {voices.map((v) => (
            <div key={v.id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
              <span className="text-slate-200">{v.name} <span className="text-xs text-slate-500">· {v.seconds}s sample</span></span>
              <span className="flex items-center gap-3">
                <button title="Hear it (Hindi)" className="text-violet-300 hover:text-violet-200" onClick={() => previewVoice(v.voice, "hi")}><Play className="h-4 w-4" /></button>
                <button title="Delete" className="text-slate-500 hover:text-rose-300" onClick={() => remove(v)}><Trash2 className="h-4 w-4" /></button>
              </span>
            </div>
          ))}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-center">
        <Input data-testid="voice-name-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Voice name, e.g. Dadi ki awaaz"
          className="border-white/10 bg-black/30 text-sm" />
        <input data-testid="voice-file-input" ref={fileRef} type="file" accept="audio/*" onChange={(e) => setFile(e.target.files?.[0] || null)}
          className="text-xs text-slate-400 file:mr-3 file:rounded-lg file:border-0 file:bg-white/10 file:px-3 file:py-1.5 file:text-xs file:text-slate-200" />
        <Button data-testid="voice-upload-button" size="sm" disabled={busy || !consent || !file} onClick={upload}
          className="bg-violet-500 font-semibold text-[#090A0F] hover:bg-violet-400">
          {busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Upload className="mr-1.5 h-3.5 w-3.5" />} Clone voice
        </Button>
      </div>
      <label className="flex items-start gap-2 text-xs text-slate-400">
        <input data-testid="voice-consent-checkbox" type="checkbox" className="mt-0.5" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        This is my own voice, or I have the speaker's permission to clone it. I won't use it to impersonate anyone.
      </label>
    </div>
  );
}
