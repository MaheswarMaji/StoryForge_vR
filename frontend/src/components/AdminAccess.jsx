import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Loader2, ShieldCheck, Trash2, UserPlus } from "lucide-react";
import { toast } from "sonner";

const errMsg = (e) => {
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : "Request failed";
};

export default function AdminAccess() {
  const [state, setState] = useState(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => { api.get("/admin/access").then((r) => setState(r.data)).catch(() => {}); }, []);

  const add = async (value) => {
    const e = (value || "").trim().toLowerCase();
    if (!e) return;
    setBusy(e);
    try {
      const { data } = await api.post("/admin/access", { email: e });
      setState(data);
      setEmail("");
      toast.success(`${e} can now sign in`);
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(""); }
  };

  const remove = async (e) => {
    if (!window.confirm(`Remove ${e}? They will be signed out immediately.`)) return;
    setBusy(e);
    try {
      const { data } = await api.delete(`/admin/access/${encodeURIComponent(e)}`);
      setState(data);
      toast.success(`${e} removed and signed out`);
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(""); }
  };

  const Row = ({ e, tag, removable }) => (
    <div className="flex items-center justify-between gap-3 border-b border-white/5 py-2.5 text-sm" data-testid="access-row">
      <div className="flex min-w-0 items-center gap-2">
        <span className="truncate text-slate-200">{e}</span>
        {tag && <Badge className="border border-amber-600/50 bg-amber-950/50 text-[9px] text-amber-300">{tag}</Badge>}
      </div>
      {removable && (
        <button onClick={() => remove(e)} disabled={busy === e} aria-label={`Remove ${e}`}
          className="rounded-md border border-white/10 bg-black/30 p-1.5 text-slate-400 hover:text-red-400">
          {busy === e ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
        </button>
      )}
    </div>
  );

  const total = (state?.admins?.length || 0) + (state?.env_allowed?.length || 0) + (state?.emails?.length || 0);
  return (
    <section data-testid="admin-access" className="card-glow rounded-2xl border border-amber-500/10 bg-[#12141F] p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-display text-2xl font-bold text-slate-100"><ShieldCheck className="h-6 w-6 text-amber-400" /> Access control</h2>
          <p className="mt-1 text-xs text-slate-500">Only these Google accounts can sign in or open videos. Removing an email signs that person out immediately.</p>
        </div>
        <span className="text-xs text-slate-400">{total} allowed</span>
      </div>

      <form className="mt-4 flex flex-col gap-3 sm:flex-row" onSubmit={(e) => { e.preventDefault(); add(email); }}>
        <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@gmail.com"
          data-testid="access-email-input" className="border-white/10 bg-black/30 text-slate-100 sm:max-w-sm" />
        <Button type="submit" disabled={!email.trim() || !!busy} data-testid="access-add-button"
          className="bg-amber-500 font-semibold text-[#090A0F] hover:bg-amber-400">
          <UserPlus className="mr-2 h-4 w-4" /> Allow email
        </Button>
      </form>

      <div className="mt-5 grid gap-6 lg:grid-cols-2">
        <div>
          <div className="mb-1 text-xs uppercase tracking-wider text-slate-500">Allowed</div>
          {(state?.admins || []).map((e) => <Row key={e} e={e} tag="admin" />)}
          {(state?.env_allowed || []).map((e) => <Row key={e} e={e} tag=".env" />)}
          {(state?.emails || []).map((e) => <Row key={e} e={e} removable />)}
          {state && !state.emails?.length && <div className="py-3 text-xs text-slate-500">No other accounts allowed yet — only admins can sign in.</div>}
        </div>
        <div>
          <div className="mb-1 text-xs uppercase tracking-wider text-slate-500">Existing accounts without access</div>
          {(state?.blocked_accounts || []).map((u) => (
            <div key={u.email} className="flex items-center justify-between gap-3 border-b border-white/5 py-2.5 text-sm" data-testid="blocked-row">
              <div className="min-w-0">
                <div className="truncate text-slate-300">{u.email}</div>
                <div className="text-[11px] text-slate-500">{u.name || "—"} · joined {u.created_at?.slice(0, 10)}</div>
              </div>
              <Button size="sm" variant="outline" disabled={busy === u.email} onClick={() => add(u.email)}
                className="border-amber-500/40 bg-amber-500/10 text-xs text-amber-300 hover:bg-amber-500/20">
                Allow
              </Button>
            </div>
          ))}
          {state && !state.blocked_accounts?.length && <div className="py-3 text-xs text-slate-500">Every existing account has access.</div>}
        </div>
      </div>
    </section>
  );
}
