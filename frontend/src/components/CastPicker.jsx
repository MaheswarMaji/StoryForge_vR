import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { UserRound } from "lucide-react";
import { api } from "@/lib/api";

// Pick character-library characters to cast in an AI-written story (their description + portrait are pinned).
export default function CastPicker({ value, onChange }) {
  const [chars, setChars] = useState([]);
  useEffect(() => { api.get("/characters").then((r) => setChars(r.data.characters || [])).catch(() => {}); }, []);
  const toggle = (id) => onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id].slice(0, 8));
  return (
    <div data-testid="cast-picker">
      <label className="mb-2 block text-xs font-semibold uppercase tracking-wider text-slate-400">Cast from your character library</label>
      {chars.length === 0 ? (
        <p className="text-xs text-slate-500">No library characters yet — <Link to="/characters" className="text-amber-300 hover:underline">create one</Link> to keep a character's look the same across stories. Characters the story names are matched automatically too.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {chars.map((c) => (
            <button key={c.id} type="button" onClick={() => toggle(c.id)}
              className={`flex items-center gap-2 rounded-full border px-2 py-1 text-xs ${value.includes(c.id) ? "border-amber-400 bg-amber-500/15 text-amber-200" : "border-white/10 text-slate-400 hover:border-white/30"}`}>
              {c.has_portrait ? <img alt="" src={c.portrait_url} className="h-6 w-6 rounded-full object-cover object-top" /> : <UserRound className="h-4 w-4" />}
              {c.name}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
