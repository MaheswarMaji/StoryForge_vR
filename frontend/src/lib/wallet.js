import { toast } from "sonner";

// Tell the header balance chip to re-read the wallet balance.
export const walletChanged = () => window.dispatchEvent(new Event("wallet:changed"));

// Toast an API error; a 402 (not enough tokens) gets a shortcut to the wallet.
export function toastApiError(e, fallback = "Action failed") {
  const detail = e?.response?.data?.detail;
  const msg = typeof detail === "string" ? detail : fallback;
  if (e?.response?.status === 402) {
    toast.error(msg, { action: { label: "Recharge", onClick: () => window.location.assign("/wallet") } });
  } else {
    toast.error(msg);
  }
}

export const reservedNote = (data) => (data?.tokens_reserved ? ` · ${data.tokens_reserved} tokens reserved` : "");
