import { useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { api } from "@/lib/api";

// Component health from backend/health.py (checked every 5 min; Telegram alert when red for 30 min).
const DOT = { green: "bg-emerald-400", amber: "bg-amber-400", red: "bg-rose-500" };
const LABEL = { api: "API", public_site: "Public site", database: "Database", job_queue: "Job queue", renders: "Renders (24 h)",
  character_qc: "Character QC", local_ai: "Local AI models", studio_gpu_queue: "Studio GPU queue", disk: "Disk" };

export default function SystemHealth() {
  const [h, setH] = useState(null);
  useEffect(() => {
    const load = () => api.get("/admin/health").then((r) => setH(r.data)).catch(() => {});
    load(); const t = setInterval(load, 60000); return () => clearInterval(t);
  }, []);
  if (!h?.components) return null;
  return (
    <div data-testid="system-health-card" className="card-glow space-y-3 rounded-2xl border border-white/10 bg-[#12141F] p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-display text-lg font-semibold text-slate-100">
          <Activity className="h-5 w-5 text-emerald-300" /> System health
          <span className={`ml-1 h-2.5 w-2.5 rounded-full ${DOT[h.overall]}`} />
        </h2>
        <span className="text-[11px] text-slate-500">checked {new Date(h.checked_at).toLocaleTimeString()} · every 5 min · Telegram alert after 30 min red</span>
      </div>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {h.components.map((c) => (
          <div key={c.name} className="flex items-start gap-2 rounded-xl border border-white/5 bg-black/20 px-3 py-2">
            <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${DOT[c.status]}`} />
            <div className="min-w-0 text-xs"><div className="font-semibold text-slate-200">{LABEL[c.name] || c.name}</div>
              <div className="text-slate-400">{c.summary}</div></div>
          </div>
        ))}
      </div>
    </div>
  );
}
