import { toast } from "sonner";
import { api } from "@/lib/api";

// Start Google consent for the signed-in account's OWN YouTube channel.
// Google redirects back to /settings?youtube=connected when it is linked.
export async function connectYouTube() {
  try {
    const { data } = await api.get("/social/youtube/auth-url");
    window.location.assign(data.auth_url);
  } catch (e) {
    toast.error(e?.response?.data?.detail || "YouTube connect is not available");
  }
}

export async function disconnectYouTube() {
  await api.delete("/social/youtube");
  toast.success("YouTube channel disconnected");
}

export async function connectDrive() {
  try {
    const { data } = await api.get("/social/drive/auth-url");
    window.location.assign(data.auth_url);
  } catch (e) {
    toast.error(e?.response?.data?.detail || "Google Drive connect is not available");
  }
}

export async function disconnectDrive() {
  await api.delete("/social/drive");
  toast.success("Google Drive disconnected");
}
