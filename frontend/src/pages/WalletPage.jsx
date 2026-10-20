import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ArrowDownCircle, ArrowUpCircle, CheckCircle2, Coins, KeyRound, Loader2, Tag, Wallet as WalletIcon } from "lucide-react";
import { toast } from "sonner";
import { walletChanged } from "@/lib/wallet";

const PRESETS = [500, 1000, 5000, 10000];

const errMsg = (e, fallback) => {
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : fallback || e?.message || "Request failed";
};

function loadScript(src) {
  return new Promise((resolve) => {
    if (document.querySelector(`script[src="${src}"]`)) return resolve(true);
    const s = document.createElement("script");
    s.src = src; s.onload = () => resolve(true); s.onerror = () => resolve(false);
    document.body.appendChild(s);
  });
}

const card = "card-glow rounded-2xl border border-amber-500/10 bg-[#12141F] p-6";
const amberBtn = "bg-amber-500 font-semibold text-[#090A0F] hover:bg-amber-400";

function KeySourceCard({ wallet }) {
  const own = wallet?.key_source === "user";
  const costs = wallet?.video_costs || {};
  return (
    <div className={`${card} mt-6`} data-testid="key-source-card">
      <div className="mb-1 flex items-center gap-2">
        <KeyRound className="h-5 w-5 text-amber-400" />
        <h2 className="font-display text-lg font-semibold text-slate-100">Your API keys</h2>
      </div>
      <p className="text-sm text-slate-400">
        {own
          ? <>Videos render with <strong className="text-slate-200">your own keys</strong> — {costs.user ?? 25} tokens per video.</>
          : <>No keys saved — videos use the platform engines ({costs.platform ?? 50} tokens each). Add a provider key to pay {costs.user ?? 25} tokens instead.</>}
        {" "}<Link to="/settings" className="text-amber-300 underline-offset-2 hover:underline">Manage keys in Integrations →</Link>
      </p>
    </div>
  );
}

export default function WalletPage() {
  const [user, setUser] = useState(null);
  const [wallet, setWallet] = useState(null);
  const [ledger, setLedger] = useState([]);
  const [payments, setPayments] = useState([]);
  const [paymentConfig, setPaymentConfig] = useState(null);
  const [amount, setAmount] = useState(1000);
  const [coupon, setCoupon] = useState("");
  const [quote, setQuote] = useState(null);
  const [couponInfo, setCouponInfo] = useState(null);
  const [busy, setBusy] = useState(false);
  const [redeemCode, setRedeemCode] = useState("");
  const [redeeming, setRedeeming] = useState(false);

  const load = () => {
    api.get("/wallet").then((r) => setWallet(r.data)).catch(() => {});
    api.get("/wallet/ledger").then((r) => setLedger(r.data)).catch(() => {});
    api.get("/payments/history").then((r) => setPayments(r.data)).catch(() => {});
    api.get("/payments/config").then((r) => setPaymentConfig(r.data)).catch(() => {
      setPaymentConfig({ enabled: false, gateway_mode: "unavailable" });
    });
    walletChanged();
  };
  useEffect(load, []);
  useEffect(() => { api.get("/auth/me").then((r) => setUser(r.data)).catch(() => {}); }, []);

  useEffect(() => {
    if (!amount || amount < 1) { setQuote(null); return; }
    const t = setTimeout(() => {
      api.get(`/wallet/quote?amount_inr=${amount}`).then((r) => setQuote(r.data)).catch(() => {});
      if (coupon.trim()) {
        api.get(`/coupons/preview?code=${encodeURIComponent(coupon.trim())}&amount_inr=${amount}`)
          .then((r) => setCouponInfo(r.data)).catch(() => setCouponInfo(null));
      } else setCouponInfo(null);
    }, 400);
    return () => clearTimeout(t);
  }, [amount, coupon]);

  const recharge = async () => {
    setBusy(true);
    try {
      const { data: order } = await api.post("/payments/order",
        { amount_inr: Number(amount), coupon_code: coupon.trim() || null });
      if (["test", "live"].includes(order.gateway_mode)) {
        const ok = await loadScript("https://checkout.razorpay.com/v1/checkout.js");
        if (!ok) throw new Error("Failed to load payment gateway");
        const rzp = new window.Razorpay({
          key: order.key_id, amount: order.amount_paise, currency: "INR",
          name: "StoryForge", description: `${order.total_tokens} StoryForge usage credits`,
          order_id: order.gateway_order_id,
          prefill: { name: user?.name, email: user?.email },
          theme: { color: "#f59e0b" },
          handler: async (resp) => {
            try {
              const { data } = await api.post("/payments/verify", resp);
              if (data.status === "CAPTURED") {
                toast.success("Payment successful — usage credits added");
              } else {
                toast.info("Payment received and awaiting capture confirmation");
              }
              load();
            } catch (e) {
              toast.error(errMsg(e, "Payment verification failed"));
            }
          },
        });
        rzp.on("payment.failed", (resp) => {
          toast.error(resp?.error?.description || "Payment failed");
          load();
        });
        rzp.open();
      } else if (order.gateway_mode === "mock") {
        const { data } = await api.post("/payments/verify", { razorpay_order_id: order.gateway_order_id });
        toast.success(`Payment simulated (development only) — ${data.tokens_credited} usage credits added`);
        load();
      } else {
        throw new Error("Payments are temporarily unavailable");
      }
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  const redeem = async () => {
    setRedeeming(true);
    try {
      const { data } = await api.post("/coupons/redeem", { code: redeemCode.trim() });
      toast.success(`${data.tokens} tokens added to your wallet`);
      setRedeemCode("");
      load();
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setRedeeming(false);
    }
  };

  const totalTokens = (quote?.total_tokens || 0) + (couponInfo?.ok ? couponInfo.bonus_tokens : 0);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex items-center gap-3">
        <WalletIcon className="h-7 w-7 text-amber-400" />
        <h1 className="font-display text-3xl font-extrabold tracking-tight text-slate-100 lg:text-4xl">Wallet &amp; Tokens</h1>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-2xl border border-amber-500/25 bg-gradient-to-br from-amber-500/15 to-[#12141F] p-6">
          <div className="text-sm text-slate-400">Current balance</div>
          <div className="mt-2 flex items-center gap-2 font-display text-5xl font-bold text-amber-100" data-testid="wallet-balance">
            <Coins className="h-8 w-8 text-amber-400" />{wallet?.balance ?? "—"}
          </div>
          <div className="mt-3 space-y-0.5 text-sm text-slate-400" data-testid="video-costs">
            <div>Cost per successful video:</div>
            <div>· Stock footage: {wallet?.price_list?.stock ?? 10} tokens</div>
            <div>· AI slides, own API keys: {wallet?.video_costs?.user ?? 25} · platform keys: {wallet?.video_costs?.platform ?? 50}</div>
            <div>· Language version of a video: {wallet?.price_list?.language_version ?? 15}</div>
            <div>· Extras: 3D parallax +{wallet?.price_list?.parallax_extra ?? 10} · cloned voice +{wallet?.price_list?.clone_voice_extra ?? 10}</div>
            <div>· AI clip scenes: {wallet?.price_list?.clip_studio ?? 20} each (studio) · {wallet?.price_list?.clip_veo ?? 5} with your own Veo key — refunded if a scene falls back to a still</div>
            {wallet?.price_list?.cloud_tokens_per_sec && (
              <div>· Cloud clip scenes, per second of video: {Object.entries({ minimax_h3: "MiniMax", wan3: "Wan 3", kling3: "Kling 3", seedance25: "Seedance 2.5" })
                .map(([k, n]) => `${n} ${wallet.price_list.cloud_tokens_per_sec[k]}`).join(" · ")} — or {wallet.price_list.cloud_own_key_per_scene} per scene with your own fal key</div>
            )}
          </div>
          <div className="mt-1 text-xs text-slate-500">1 usage credit = ₹{wallet?.token_price_inr ?? 1} · failed or stopped renders are refunded</div>
        </div>

        <div className={`${card} lg:col-span-2`}>
          <h2 className="mb-4 font-display text-lg font-semibold text-slate-100">Recharge wallet</h2>
          <div className="mb-4 flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button key={p} onClick={() => setAmount(p)}
                data-testid={`preset-${p}`}
                className={`rounded-lg border px-4 py-2 text-sm transition-colors ${Number(amount) === p ? "border-amber-500 bg-amber-500 font-semibold text-[#090A0F]" : "border-white/10 text-slate-300 hover:border-amber-500/40"}`}>
                ₹{p.toLocaleString("en-IN")}
              </button>
            ))}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label className="text-slate-300">Amount (₹)</Label>
              <Input type="number" min={1} value={amount} data-testid="recharge-amount"
                onChange={(e) => setAmount(e.target.value)} className="mt-1.5 border-white/10 bg-black/30 text-slate-100" />
            </div>
            <div>
              <Label className="text-slate-300">Coupon code</Label>
              <Input value={coupon} placeholder="e.g. WELCOME10" data-testid="coupon-input"
                onChange={(e) => setCoupon(e.target.value.toUpperCase())} className="mt-1.5 border-white/10 bg-black/30 text-slate-100" />
            </div>
          </div>

          {quote && (
            <div className="mt-4 space-y-1 rounded-xl border border-white/5 bg-black/20 p-4 text-sm text-slate-300">
              <div className="flex justify-between"><span className="text-slate-500">Amount payable</span><span>₹{quote.amount_inr}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Base tokens</span><span>{quote.base_tokens}</span></div>
              {quote.bonus_tokens > 0 && <div className="flex justify-between text-emerald-400"><span>Tier bonus (+{Math.round(quote.bonus_fraction * 100)}%)</span><span>+{quote.bonus_tokens}</span></div>}
              {couponInfo?.ok && <div className="flex justify-between text-emerald-400"><span className="flex items-center gap-1"><Tag className="h-3.5 w-3.5" /> Coupon {coupon}</span><span>+{couponInfo.bonus_tokens}</span></div>}
              {coupon && couponInfo && !couponInfo.ok && <div className="text-xs text-red-400">{couponInfo.reason}</div>}
              <div className="flex justify-between border-t border-white/10 pt-2 font-bold text-slate-100"><span>Total tokens</span><span data-testid="quote-total-tokens">{totalTokens}</span></div>
            </div>
          )}

          <Button onClick={recharge} disabled={busy || !amount || paymentConfig?.enabled !== true} data-testid="recharge-button"
            className={`mt-4 h-11 w-full ${amberBtn}`}>
            {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />} Recharge ₹{Number(amount || 0).toLocaleString("en-IN")}
          </Button>
          {paymentConfig?.enabled === false ? (
            <p className="mt-2 text-xs text-amber-400">Online payments are temporarily unavailable.</p>
          ) : (
            <p className="mt-2 text-xs text-slate-500">Usage credits are added only after server-side payment verification.</p>
          )}
        </div>
      </div>

      <div className={card} data-testid="redeem-card">
        <h2 className="flex items-center gap-2 font-display text-lg font-semibold text-slate-100"><Tag className="h-4 w-4 text-amber-400" /> Have a coupon code?</h2>
        <p className="mt-1 text-sm text-slate-400">Redeem it to add tokens to your wallet straight away. No payment needed.</p>
        <form className="mt-4 flex flex-col gap-3 sm:flex-row" onSubmit={(e) => { e.preventDefault(); redeem(); }}>
          <Input value={redeemCode} placeholder="Enter coupon code" data-testid="redeem-input"
            onChange={(e) => setRedeemCode(e.target.value.toUpperCase())} className="border-white/10 bg-black/30 text-slate-100 sm:max-w-xs" />
          <Button type="submit" disabled={redeeming || !redeemCode.trim()} data-testid="redeem-button" className={amberBtn}>
            {redeeming && <Loader2 className="mr-2 h-4 w-4 animate-spin" />} Redeem
          </Button>
        </form>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <div className={card}>
          <h2 className="mb-4 font-display text-lg font-semibold text-slate-100">Credit ledger</h2>
          <div className="max-h-80 space-y-2 overflow-auto">
            {ledger.length === 0 && <div className="text-sm text-slate-500">No transactions yet.</div>}
            {ledger.map((l) => (
              <div key={l.id} className="flex items-center justify-between border-b border-white/5 pb-2 text-sm">
                <div className="flex items-center gap-2">
                  {l.amount >= 0 ? <ArrowUpCircle className="h-4 w-4 text-emerald-400" /> : <ArrowDownCircle className="h-4 w-4 text-red-400" />}
                  <div>
                    <div className="text-slate-200">{l.type.replaceAll("_", " ")}</div>
                    <div className="text-xs text-slate-500">{(l.created_at || "").slice(0, 19).replace("T", " ")}{l.reference ? ` · ${l.reference}` : ""}</div>
                  </div>
                </div>
                <div className="text-right">
                  <div className={`font-mono2 font-medium ${l.amount >= 0 ? "text-emerald-400" : "text-red-400"}`}>{l.amount >= 0 ? "+" : ""}{l.amount}</div>
                  <div className="text-xs text-slate-500">bal {l.balance_after}</div>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className={card}>
          <h2 className="mb-4 font-display text-lg font-semibold text-slate-100">Payment history</h2>
          <div className="max-h-80 space-y-2 overflow-auto">
            {payments.length === 0 && <div className="text-sm text-slate-500">No payments yet.</div>}
            {payments.map((p) => (
              <div key={p.payment_id} className="flex items-center justify-between border-b border-white/5 pb-2 text-sm">
                <div>
                  <div className="text-slate-200">₹{p.amount_inr} · {p.tokens_credited || p.tokens_quoted} tokens</div>
                  <div className="text-xs text-slate-500">{(p.created_at || "").slice(0, 19).replace("T", " ")}</div>
                </div>
                <span className={`rounded-full px-2 py-1 text-xs ${p.status === "CAPTURED" ? "bg-emerald-500/10 text-emerald-300" : p.status === "FAILED" ? "bg-red-500/10 text-red-300" : "bg-amber-500/10 text-amber-300"}`}>
                  {p.status === "CAPTURED" && <CheckCircle2 className="mr-1 inline h-3 w-3" />}{p.status}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
      <KeySourceCard wallet={wallet} />
    </div>
  );
}
