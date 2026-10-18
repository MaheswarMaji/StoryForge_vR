import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Coins, Download, FileText, IndianRupee, TrendingUp, Users, Wallet } from "lucide-react";

const num = (n) => (n || 0).toLocaleString("en-IN");
const inr = (n) => `₹${(n || 0).toLocaleString("en-IN")}`;
const ts = (v) => (v || "").slice(0, 19).replace("T", " ");

function Stat({ icon: Icon, label, value, sub, testid }) {
  return (
    <div data-testid={testid} className="card-glow rounded-2xl border border-amber-500/10 bg-[#12141F] p-5">
      <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-slate-500">
        {Icon && <Icon className="h-4 w-4 text-amber-400" />} {label}
      </div>
      <div className="mt-2 font-display text-2xl font-bold text-slate-100">{value}</div>
      {sub && <div className="mt-1 text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

const CsvBtn = ({ name, label, onClick }) => (
  <button onClick={() => onClick(name)} data-testid={`export-${name}`}
    className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-black/30 px-3 py-1.5 text-xs text-slate-300 hover:bg-white/5">
    <Download className="h-3.5 w-3.5" /> {label}
  </button>
);

const statusCls = (s) => (s === "CAPTURED" ? "border-emerald-600/40 text-emerald-300"
  : s === "FAILED" ? "border-red-600/40 text-red-300" : "border-amber-600/40 text-amber-300");

function Table({ title, testid, head, children, empty, colSpan }) {
  return (
    <div className="card-glow overflow-hidden rounded-2xl border border-amber-500/10 bg-[#12141F]">
      <div className="border-b border-white/5 px-6 py-4 font-display text-lg font-semibold text-amber-300">{title}</div>
      <div data-testid={testid} className="max-h-[420px] overflow-auto">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-[#12141F] text-xs uppercase tracking-wider text-slate-500">
            <tr>{head.map((h, i) => <th key={h} className={`py-3 font-medium ${i ? "px-4" : "px-6"}`}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {children}
            {empty && <tr><td colSpan={colSpan} className="px-6 py-10 text-center text-sm text-slate-500">{empty}</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function AdminWallet() {
  const [day, setDay] = useState("");
  const [biz, setBiz] = useState(null);
  const [daily, setDaily] = useState(null);
  const [users, setUsers] = useState([]);
  const [payments, setPayments] = useState([]);
  const [ledger, setLedger] = useState([]);

  useEffect(() => {
    const q = day ? `?day=${day}` : "";
    api.get(`/admin/wallet/business${q}`).then((r) => setBiz(r.data)).catch(() => {});
    api.get(`/admin/wallet/daily-report${q}`).then((r) => setDaily(r.data)).catch(() => {});
    api.get("/admin/wallet/users").then((r) => setUsers(r.data)).catch(() => {});
    api.get("/admin/wallet/payments").then((r) => setPayments(r.data)).catch(() => {});
    api.get("/admin/wallet/ledger").then((r) => setLedger(r.data)).catch(() => {});
  }, [day]);

  const downloadCsv = async (name) => {
    const q = day ? `?day=${day}` : "";
    try {
      const r = await api.get(`/admin/wallet/export/${name}.csv${q}`, { responseType: "blob" });
      const url = window.URL.createObjectURL(new Blob([r.data], { type: "text/csv" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `${name}${day ? "_" + day : ""}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      /* no-op: blocked or unauthorized */
    }
  };

  const t = biz?.tokens || {};
  const v = biz?.videos || {};
  return (
    <section data-testid="admin-wallet" className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-display text-2xl font-bold text-slate-100"><Wallet className="h-6 w-6 text-amber-400" /> Wallet, Tokens &amp; Payments</h2>
          <p className="mt-1 text-xs text-slate-500">
            Razorpay gateway: <span className="font-mono2 text-slate-300">{biz?.gateway_mode || "—"}</span> · token use, recharges and balances across every account.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-white/5 bg-[#12141F] p-4">
        <label className="text-sm text-slate-400">Report date</label>
        <input type="date" value={day} onChange={(e) => setDay(e.target.value)} data-testid="admin-wallet-date"
          className="rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm text-slate-200 [color-scheme:dark]" />
        {day && <button onClick={() => setDay("")} className="text-xs text-slate-500 underline">Reset to today</button>}
        <div className="flex-1" />
        <span className="mr-1 text-xs text-slate-500">Export CSV:</span>
        <CsvBtn name="daily-report" label="Daily report" onClick={downloadCsv} />
        <CsvBtn name="users" label="Users" onClick={downloadCsv} />
        <CsvBtn name="payments" label="Payments" onClick={downloadCsv} />
        <CsvBtn name="ledger" label="Token ledger" onClick={downloadCsv} />
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat testid="wallet-stat-rev-today" icon={TrendingUp} label={day ? "Revenue (day)" : "Revenue today"} value={inr(biz?.revenue?.today)} sub={`Month ${inr(biz?.revenue?.month)}`} />
        <Stat testid="wallet-stat-rev-total" icon={IndianRupee} label="Total revenue" value={inr(biz?.revenue?.total)} sub={`${num(biz?.payments?.successful)} paid · ${num(biz?.payments?.failed)} failed · ${num(biz?.payments?.created)} abandoned`} />
        <Stat testid="wallet-stat-users" icon={Users} label="Users" value={num(biz?.users?.total)} sub={`${num(biz?.users?.paying)} paying · ${num(biz?.users?.new_today)} new ${day ? "that day" : "today"}`} />
        <Stat testid="wallet-stat-videos" icon={FileText} label="Videos charged" value={num(v.total)} sub={`${num(v.successful)} ok · ${num(v.failed)} refunded · ${num(v.in_progress)} rendering`} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Stat testid="wallet-stat-sold" icon={Coins} label="Tokens sold" value={num(t.sold)} />
        <Stat testid="wallet-stat-consumed" icon={Coins} label="Tokens consumed" value={num(t.consumed)} sub={`${num(v.own_key)} own-key · ${num(v.platform_key)} platform renders`} />
        <Stat testid="wallet-stat-signup" icon={Coins} label="Welcome grants" value={num(t.signup_granted)} />
        <Stat testid="wallet-stat-refunded" icon={Coins} label="Tokens refunded" value={num(t.refunded)} />
        <Stat testid="wallet-stat-outstanding" icon={Coins} label="Outstanding tokens" value={num(t.outstanding)} />
      </div>

      {daily && (
        <div data-testid="wallet-daily-report" className="rounded-2xl border border-white/5 bg-[#12141F] px-5 py-4 text-xs text-slate-400">
          <span className="font-semibold text-slate-200">Daily report {daily.date?.slice(0, 10)}:</span>{" "}
          {num(daily.users?.new)} new users · collection {inr(daily.revenue?.collection)} ({num(daily.revenue?.payments_successful)} paid, {num(daily.revenue?.payments_failed)} failed) ·
          tokens +{num(daily.tokens?.signup)} welcome, +{num(daily.tokens?.purchased)} purchased, +{num(daily.tokens?.coupon)} coupon, −{num(daily.tokens?.consumed)} consumed, {num(daily.tokens?.refunded)} refunded ·
          videos {num(daily.videos?.started)} started, {num(daily.videos?.completed)} completed, {num(daily.videos?.failed)} refunded
        </div>
      )}

      <Table title="User balances" testid="admin-wallet-users" colSpan={7}
        head={["User", "Balance", "Videos", "Tokens used", "Recharges", "Paid", "Joined"]}
        empty={!users.length && "No accounts yet"}>
        {users.map((u) => (
          <tr key={u.user_id} data-testid="admin-wallet-user-row" className="border-b border-white/5">
            <td className="max-w-xs px-6 py-3">
              <div className="text-xs font-semibold text-slate-200">{u.name || "—"} {u.role === "admin" && <Badge className="ml-1 border border-amber-600/50 bg-amber-950/50 text-[9px] text-amber-300">admin</Badge>}</div>
              <div className="text-[11px] text-slate-500">{u.email}</div>
            </td>
            <td className="px-4 py-3 font-mono2 text-amber-300">{num(u.balance)}</td>
            <td className="px-4 py-3 font-mono2 text-slate-300">{num(u.videos)}</td>
            <td className="px-4 py-3 font-mono2 text-slate-300">{num(u.tokens_used)}</td>
            <td className="px-4 py-3 font-mono2 text-slate-300">{num(u.recharges)}</td>
            <td className="px-4 py-3 font-mono2 text-emerald-300">{inr(u.paid_inr)}</td>
            <td className="px-4 py-3 text-[11px] text-slate-500">{u.created_at?.slice(0, 10)}</td>
          </tr>
        ))}
      </Table>

      <div className="grid gap-5 lg:grid-cols-2">
        <Table title="Recent payments" testid="admin-wallet-payments" colSpan={4}
          head={["User", "Amount", "Tokens", "Status"]} empty={!payments.length && "No payments yet"}>
          {payments.map((p) => (
            <tr key={p.payment_id} className="border-b border-white/5">
              <td className="px-6 py-3">
                <div className="text-xs text-slate-200">{p.email || p.user_id}</div>
                <div className="text-[11px] text-slate-500">{ts(p.created_at)} · {p.gateway_mode}{p.coupon_id ? ` · ${p.coupon_id}` : ""}</div>
              </td>
              <td className="px-4 py-3 font-mono2 text-slate-300">{inr(p.amount_inr)}</td>
              <td className="px-4 py-3 font-mono2 text-slate-300">{num(p.tokens_credited || p.tokens_quoted)}</td>
              <td className="px-4 py-3"><Badge variant="outline" className={`text-[10px] ${statusCls(p.status)}`}>{p.status}</Badge></td>
            </tr>
          ))}
        </Table>
        <Table title="Token ledger" testid="admin-wallet-ledger" colSpan={3}
          head={["User", "Type", "Amount"]} empty={!ledger.length && "No token movements yet"}>
          {ledger.map((l) => (
            <tr key={l.id} className="border-b border-white/5">
              <td className="px-6 py-3">
                <div className="text-xs text-slate-200">{l.email || l.user_id}</div>
                <div className="text-[11px] text-slate-500">{ts(l.created_at)}{l.reference ? ` · ${l.reference}` : ""}</div>
              </td>
              <td className="px-4 py-3 text-[11px] text-slate-400">{l.type.replaceAll("_", " ")}</td>
              <td className={`px-4 py-3 font-mono2 ${l.amount >= 0 ? "text-emerald-300" : "text-red-300"}`}>{l.amount >= 0 ? "+" : ""}{l.amount}<div className="text-[10px] text-slate-500">bal {l.balance_after}</div></td>
            </tr>
          ))}
        </Table>
      </div>
    </section>
  );
}
