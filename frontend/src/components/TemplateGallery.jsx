import { useEffect, useState } from "react";
import { LayoutTemplate } from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

// Story templates: one click pre-fills the Create form (prompt structure, channel, mode, length); the owner adds the topic.
export default function TemplateGallery({ onApply }) {
  const [templates, setTemplates] = useState([]);
  const [picked, setPicked] = useState(null);
  const [topic, setTopic] = useState("");
  useEffect(() => { api.get("/templates").then((r) => setTemplates(r.data.templates || [])).catch(() => {}); }, []);
  if (!templates.length) return null;
  const apply = () => { onApply(picked, picked.prompt.replaceAll("{topic}", topic.trim())); setPicked(null); setTopic(""); };
  return (
    <div data-testid="template-gallery" className="space-y-3">
      <label className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400"><LayoutTemplate className="h-3.5 w-3.5" /> Start from a template</label>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {templates.map((t) => (
          <button key={t.id} type="button" data-testid={`template-${t.id}`} onClick={() => setPicked(t)}
            className={`rounded-xl border p-3 text-left transition ${picked?.id === t.id ? "border-amber-400 bg-amber-500/10" : "border-white/10 bg-black/20 hover:border-white/30"}`}>
            <div className="text-sm font-semibold text-slate-100">{t.emoji} {t.name}</div>
            <div className="mt-1 line-clamp-2 text-[11px] text-slate-400">{t.blurb}</div>
            <div className="mt-1 text-[10px] uppercase text-slate-500">{t.mode} · {t.length_seconds}s</div>
          </button>
        ))}
      </div>
      {picked && (
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input autoFocus value={topic} onChange={(e) => setTopic(e.target.value)} onKeyDown={(e) => e.key === "Enter" && topic.trim() && apply()}
            placeholder={`Topic — ${picked.topic_hint}`} className="border-white/10 bg-black/30" />
          <Button size="sm" disabled={!topic.trim()} onClick={apply} className="bg-amber-500 font-semibold text-[#090A0F] hover:bg-amber-400">Use template</Button>
        </div>
      )}
    </div>
  );
}
