export const ART_STYLES = [
  ["", "Channel default", "The channel's own style"],
  ["painterly_cinematic", "Painterly cinematic", "Most realistic 2D: film keyframe, dramatic light"],
  ["anime_2d", "2D animated film", "Clean cel-shaded, hand-painted backgrounds"],
  ["amar_chitra_katha", "Indian comic", "Bold ink, flat vivid colours"],
  ["miniature", "Miniature painting", "Rajput-Pahari, gold accents"],
  ["watercolor_storybook", "Watercolour storybook", "Soft, for kids & bedtime"],
  ["pattachitra", "Pattachitra folk", "Odisha folk art"],
];

// Art-style presets with real samples (ops/style_test_20261020). Full-bleed, no decorative borders.
export default function ArtStylePicker({ value, onChange }) {
  return (
    <div data-testid="art-style-picker">
      <label className="mb-2 block text-xs font-semibold uppercase tracking-wider text-slate-400">Art style</label>
      <div className="grid grid-cols-3 gap-2 sm:grid-cols-4 lg:grid-cols-7">
        {ART_STYLES.map(([k, name, hint]) => (
          <button key={k || "default"} type="button" title={hint} data-testid={`art-style-${k || "default"}`} onClick={() => onChange(k)}
            className={`overflow-hidden rounded-xl border text-left transition ${value === k ? "border-amber-400 ring-1 ring-amber-400" : "border-white/10 hover:border-white/30"}`}>
            {k ? <img alt={name} src={`/styles/${k}.jpg`} className="aspect-[9/12] w-full object-cover object-top" />
               : <div className="flex aspect-[9/12] w-full items-center justify-center bg-black/30 text-[10px] text-slate-500">channel</div>}
            <div className="px-2 py-1 text-[10px] font-semibold text-slate-200">{name}</div>
          </button>
        ))}
      </div>
    </div>
  );
}
