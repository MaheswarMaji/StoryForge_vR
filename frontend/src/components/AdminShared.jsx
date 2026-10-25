import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Film, KeyRound, Loader2, Share2, Trash2 } from "lucide-react";
import { toast } from "sonner";

const errMsg = (e) => {
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : "Request failed";
};

// Admin: share the admin account's approved videos with other allowed accounts, which publish them to THEIR OWN
// channels; and set an account's own Google OAuth client (owner 2026-10-25).
export default function AdminShared() {
  const [state, setState] = useState(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState("");
  const [app, setApp] = useState({ email: "", client_id: "", client_secret: "" });

  useEffect(() => { api.get("/admin/shared-library").then((r) => setState(r.data)).catch(() => {}); }, []);

  const grant = async () => {
    const e = email.trim().toLowerCase();
    if (!e) return;
    setBusy(e);
    try {
      const { data } = await api.post("/admin/shared-library", { email: e });
      setState(data); setEmail("");
      toast.success(`${e} can now publish your approved videos to their own channel`);
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(""); }
  };
  const revoke = async (e) => {
    setBusy(e);
    try {
      const { data } = await api.delete(`/admin/shared-library/${encodeURIComponent(e)}`);
      setState(data);
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(""); }
  };
  const saveApp = async () => {
    setBusy("app");
    try {
      await api.put(`/admin/users/${encodeURIComponent(app.email.trim())}/youtube-app`,
        { client_id: app.client_id.trim(), client_secret: app.client_secret.trim() || null });
      toast.success(`Google OAuth client saved for ${app.email.trim()} — they can now connect their channel`);
      setApp({ email: "", client_id: "", client_secret: "" });
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(""); }
  };

  return (
    <section data-testid="admin-shared" className="card-glow rounded-2xl border border-amber-500/10 bg-[#12141F] p-6">
      <h2 className="flex items-center gap-2 font-display text-2xl font-bold text-slate-100">
        <Share2 className="h-6 w-6 text-amber-400" /> Shared video library
      </h2>
      <p className="mt-1 text-xs text-slate-500">
        Accounts listed here see your <span className="text-slate-300">approved</span> videos under “Shared Videos” and can publish
        them to their own linked YouTube / Instagram — never to yours.
      </p>
      <form className="mt-4 flex flex-col gap-3 sm:flex-row" onSubmit={(e) => { e.preventDefault(); grant(); }}>
        <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="allowed account email"
          className="border-white/10 bg-black/30 text-slate-100 sm:max-w-sm" />
        <Button type="submit" disabled={!email.trim() || !!busy} className="bg-amber-500 font-semibold text-[#090A0F] hover:bg-amber-400">
          <Film className="mr-2 h-4 w-4" /> Share library
        </Button>
      </form>
      <div className="mt-4">
        {(state?.accounts || []).map((u) => (
          <div key={u.user_id} className="flex items-center justify-between border-b border-white/5 py-2.5 text-sm">
            <span className="text-slate-200">{u.email}{u.name ? <span className="text-slate-500"> · {u.name}</span> : null}</span>
            <button onClick={() => revoke(u.email)} disabled={busy === u.email} aria-label={`Stop sharing with ${u.email}`}
              className="rounded-md border border-white/10 bg-black/30 p-1.5 text-slate-400 hover:text-red-400">
              {busy === u.email ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
            </button>
          </div>
        ))}
        {state && !state.accounts?.length && <p className="text-xs text-slate-500">Not shared with any account yet.</p>}
      </div>

      <div className="mt-6 border-t border-white/5 pt-5">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-200"><KeyRound className="h-4 w-4 text-amber-400" /> Account's own Google OAuth client</h3>
        <p className="mt-1 text-xs text-slate-500">For an account whose YouTube channel is linked through its own Google Cloud project. Its OAuth client must list the redirect URI {window.location.origin}/api/oauth/callback.</p>
        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          <Input placeholder="account email" value={app.email} onChange={(e) => setApp({ ...app, email: e.target.value })} className="border-white/10 bg-black/30 text-slate-100" />
          <Input placeholder="Client ID" value={app.client_id} onChange={(e) => setApp({ ...app, client_id: e.target.value })} className="border-white/10 bg-black/30 text-slate-100" />
          <Input type="password" placeholder="Client secret" value={app.client_secret} onChange={(e) => setApp({ ...app, client_secret: e.target.value })} className="border-white/10 bg-black/30 text-slate-100" />
        </div>
        <Button size="sm" disabled={!app.email.trim() || !app.client_id.trim() || busy === "app"} onClick={saveApp}
          className="mt-3 bg-amber-500 font-semibold text-[#090A0F] hover:bg-amber-400">Save client</Button>
      </div>
    </section>
  );
}
