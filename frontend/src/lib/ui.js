// Production modes: one name + description everywhere (create page, story header, style picker, lists).
// Ids match backend/services/catalog.py.
export const MODES = {
  slide: { label: "Slide-based", desc: "AI image slides & infographics + narration" },
  clip: { label: "AI video clips", desc: "Animated scenes — mix with slides or full clips" },
  storyboard: { label: "Instant storyboard", desc: "All slides in ONE image, sliced locally — fastest & cheapest" },
  stock: { label: "Stock footage", desc: "Real video clips matched to each scene — cheapest; best for factual topics" },
  stitch: { label: "Your media", desc: "Your uploaded images & clips, stitched" },
};
export const modeLabel = (m) => (MODES[m] || MODES.slide).label;

export const BEATS = [
  { key: "hook", label: "Hook", hint: "0–10s · grab attention", cls: "beat-hook", text: "text-amber-300", border: "border-amber-600/50" },
  { key: "story", label: "Story", hint: "setup · characters · conflict", cls: "beat-story", text: "text-blue-300", border: "border-blue-600/50" },
  { key: "twist", label: "Twist", hint: "the unexpected turn", cls: "beat-twist", text: "text-purple-300", border: "border-purple-600/50" },
  { key: "climax", label: "Climax", hint: "highest tension", cls: "beat-climax", text: "text-red-300", border: "border-red-600/50" },
  { key: "action", label: "Action", hint: "resolution unfolds", cls: "beat-action", text: "text-emerald-300", border: "border-emerald-600/50" },
  { key: "lesson", label: "Lesson", hint: "moral + CTA", cls: "beat-lesson", text: "text-teal-300", border: "border-teal-600/50" },
];

export const beatMeta = (k) => BEATS.find((b) => b.key === k) || BEATS[1];

export const STATUS = {
  draft: { label: "Draft", cls: "bg-slate-800 text-slate-300 border-slate-600" },
  scripting: { label: "Scripting", cls: "bg-blue-950 text-blue-300 border-blue-700" },
  script_ready: { label: "Script Ready", cls: "bg-indigo-950 text-indigo-300 border-indigo-700" },
  rendering: { label: "Rendering", cls: "bg-amber-950 text-amber-300 border-amber-600 animate-pulse" },
  qa_failed: { label: "QA Flagged", cls: "bg-orange-950 text-orange-300 border-orange-700" },
  in_review: { label: "In Review", cls: "bg-purple-950 text-purple-300 border-purple-600" },
  approved: { label: "Approved", cls: "bg-emerald-950 text-emerald-300 border-emerald-600" },
  published: { label: "Published", cls: "bg-teal-950 text-teal-300 border-teal-600" },
  rejected: { label: "Rejected", cls: "bg-rose-950 text-rose-300 border-rose-600" },
  edits_requested: { label: "Edits Requested", cls: "bg-yellow-950 text-yellow-300 border-yellow-700" },
  failed: { label: "Failed", cls: "bg-red-950 text-red-300 border-red-700" },
  needs_rework: { label: "Needs Rework", cls: "bg-orange-950 text-orange-300 border-orange-700" },
};

// Statuses from which a story can be (re)produced.
export const PRODUCIBLE = ["script_ready", "edits_requested", "rejected", "needs_rework"];

export const BOOK_STATUS = {
  uploaded: { label: "Uploaded", cls: "bg-slate-800 text-slate-300 border-slate-600" },
  ocr_running: { label: "OCR Running", cls: "bg-amber-950 text-amber-300 border-amber-600 animate-pulse" },
  segmenting: { label: "Finding Stories", cls: "bg-purple-950 text-purple-300 border-purple-600 animate-pulse" },
  ocr_done: { label: "OCR Done", cls: "bg-blue-950 text-blue-300 border-blue-700" },
  segmented: { label: "Segmented", cls: "bg-emerald-950 text-emerald-300 border-emerald-600" },
  ocr_failed: { label: "OCR Failed", cls: "bg-red-950 text-red-300 border-red-700" },
  failed: { label: "Failed", cls: "bg-red-950 text-red-300 border-red-700" },
};

export const statusMeta = (s) => STATUS[s] || BOOK_STATUS[s] || { label: s, cls: "bg-slate-800 text-slate-300 border-slate-600" };

export const PIPELINE_STEPS = [
  { key: "script", label: "Script" },
  { key: "voice", label: "Voices" },
  { key: "media", label: "Media" },
  { key: "stitch", label: "Compiled" },
  { key: "qa", label: "QA" },
  { key: "review", label: "Review" },
  { key: "published", label: "Uploaded" },
];

// Index into PIPELINE_STEPS for a story, from its status and live stage text (stages come from backend/pipeline.py).
export function pipelineStepIndex(story, hasVideo, hasScript) {
  if (story.status === "published") return PIPELINE_STEPS.length;
  if (["approved", "edits_requested", "rejected", "needs_rework", "in_review"].includes(story.status)) return PIPELINE_STEPS.length - 2;
  const s = story.stage || "";
  if (/Translat|Script|Scripting|Fact check|Character sheet|Storyboard/i.test(s)) return 0;
  if (/Segments|Voices/i.test(s)) return 1;
  if (/Clips|clip|stock footage|parallax/i.test(s)) return 2;
  if (/Stitch/i.test(s)) return 3;
  if (/QA|Metadata|Thumbnail/i.test(s)) return 4;
  if (/review/i.test(s)) return 5;
  if (/Queued/i.test(s)) return 1;
  return hasVideo ? 5 : hasScript ? 1 : 0;
}

export const EDGE_VOICES = [
  "edge:hi-IN-SwaraNeural", "edge:hi-IN-MadhurNeural", "edge:en-IN-NeerjaNeural", "edge:en-IN-PrabhatNeural",
  "edge:bn-IN-TanishaaNeural", "edge:bn-IN-BashkarNeural", "edge:ta-IN-PallaviNeural", "edge:ta-IN-ValluvarNeural",
  "edge:te-IN-ShrutiNeural", "edge:te-IN-MohanNeural", "edge:mr-IN-AarohiNeural", "edge:mr-IN-ManoharNeural",
  "edge:gu-IN-DhwaniNeural", "edge:gu-IN-NiranjanNeural", "edge:kn-IN-SapnaNeural", "edge:kn-IN-GaganNeural",
  "edge:ml-IN-SobhanaNeural", "edge:ml-IN-MidhunNeural", "edge:ur-IN-GulNeural", "edge:ur-IN-SalmanNeural",
];

export const TTS_VOICES = [
  "local:auto", "kokoro:hf_alpha", "kokoro:hf_beta", "kokoro:hm_omega", "kokoro:hm_psi",
  "kokoro:af_heart", "kokoro:af_bella", "kokoro:af_nicole", "kokoro:af_sky",
  "kokoro:am_adam", "kokoro:am_michael", "kokoro:am_echo", "xtts:default", "gtts:default",
  "gemini:Charon", "gemini:Kore", "gemini:Puck", "gemini:Leda", "gemini:Aoede",
  "gemini:Fenrir", "gemini:Zephyr", "onyx", "coral", "fable", "nova", "ash", "sage", "shimmer", "alloy", "echo",
  ...EDGE_VOICES,
];
export const ttsVoiceLabel = (voice) => voice === 'local:auto'
  ? 'Local automatic · Kokoro → XTTS → gTTS'
  : voice.startsWith('gemini:') ? `${voice} · cloud, explicit opt-in`
  : voice === 'xtts:default' ? 'XTTS · local (gTTS fallback)'
  : voice === 'gtts:default' ? 'gTTS · online, no Gemini'
  : voice.startsWith('edge:') ? `${voice.slice(5).replace(/^[a-z]{2}-[A-Z]{2}-/, '').replace('Neural', '')} · neural voice (${voice.slice(5, 7)}), free`
  : voice.startsWith('clone:') ? 'Cloned voice'
  : voice;
export const MUSIC_MOODS = ["devotional", "suspense", "horror", "moral", "action", "sad", "happy"];
// Same language set as backend/services/render_opts.py LANG_NAMES.
export const LANGS = [
  { value: "hi", label: "Hindi / Devanagari" }, { value: "en", label: "English" }, { value: "bn", label: "Bengali" },
  { value: "ta", label: "Tamil" }, { value: "te", label: "Telugu" }, { value: "mr", label: "Marathi" },
  { value: "gu", label: "Gujarati" }, { value: "kn", label: "Kannada" }, { value: "ml", label: "Malayalam" },
  { value: "pa", label: "Punjabi" }, { value: "ur", label: "Urdu" },
];

export const jobDuration = (j) => {
  if (!j?.started_at) return null;
  const end = j.finished_at ? new Date(j.finished_at) : new Date();
  return Math.max(0, Math.round((end - new Date(j.started_at)) / 1000));
};
