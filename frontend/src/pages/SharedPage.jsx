import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Facebook, Film, Instagram, Loader2, Youtube } from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";

const mmss = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}` : "");

// The admin's approved videos, shared with this account: publish them to YOUR OWN linked channel (owner 2026-10-25).
export default function SharedPage() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState("");

  const load = useCallback(() => {
    api.get("/shared/videos").then((r) => setData(r.data)).catch(() => setData({ granted: false, videos: [] }));
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [load]);

  const publish = async (id, platform) => {
    setBusy(`${id}:${platform}`);
    try {
      await api.post(`/shared/videos/${id}/publish`, { platform });
      toast.success(`Queued for your ${{ youtube: "YouTube channel", instagram: "Instagram", facebook: "Facebook Page" }[platform]}`);
      load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Publish failed");
    } finally {
      setBusy("");
    }
  };

  if (!data) {
    return <div className="flex items-center gap-2 p-8 text-slate-400"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>;
  }
  return (
    <div data-testid="shared-page" className="space-y-6">
      <div className="flex items-center gap-2">
        <Film className="h-6 w-6 text-amber-400" />
        <h1 className="font-display text-2xl font-semibold text-slate-100">Shared videos</h1>
      </div>
      {!data.granted ? (
        <p className="text-sm text-slate-400">The admin has not shared the video library with your account yet.</p>
      ) : !data.videos.length ? (
        <p className="text-sm text-slate-400">No approved videos have been shared yet.</p>
      ) : (
        <>
          <p className="text-sm text-slate-400">
            Approved videos from the studio. Publishing uploads them to <span className="text-slate-200">your own</span> linked
            channel — connect it in <Link to="/settings" className="text-amber-300 underline">Integrations</Link> first.
          </p>
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {data.videos.map((v) => (
              <div key={v.id} data-testid={`shared-video-${v.id}`} className="card-glow overflow-hidden rounded-2xl border border-amber-500/10 bg-[#12141F]">
                <video src={v.final} poster={v.thumbnail} controls preload="none" className="aspect-video w-full bg-black object-contain" />
                <div className="space-y-3 p-4">
                  <div className="text-sm font-semibold text-slate-100">{v.title}</div>
                  <div className="text-xs text-slate-500">{mmss(v.duration_sec)}{v.aspect ? ` · ${v.aspect}` : ""}</div>
                  <div className="flex flex-wrap gap-2">
                    {["youtube", "instagram", "facebook"].map((p) => {
                      const done = v.published?.[p];
                      const Icon = { youtube: Youtube, instagram: Instagram, facebook: Facebook }[p];
                      return (
                        <Button key={p} size="sm" variant="outline" disabled={!!busy || !!done} onClick={() => publish(v.id, p)}
                          className={{ youtube: "border-red-500/40 text-red-300 hover:bg-red-500/10", instagram: "border-pink-500/40 text-pink-300 hover:bg-pink-500/10", facebook: "border-blue-500/40 text-blue-300 hover:bg-blue-500/10" }[p]}>
                          {busy === `${v.id}:${p}` ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Icon className="mr-1.5 h-3.5 w-3.5" />}
                          {done ? "Published" : { youtube: "Publish to my YouTube", instagram: "Publish to my Instagram", facebook: "Publish to my Facebook" }[p]}
                        </Button>
                      );
                    })}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
