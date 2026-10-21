"""2D asset library API: browse the idle-time generated backgrounds and elements, stats, pause/resume (admin)."""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from db import db
from routers.features import _user
from services import asset_catalog, assets

router = APIRouter(prefix="/api")


def out(d: dict) -> dict:
    return {"id": d["_id"], "style": d["style"], "category": d["category"], "kind": d["kind"], "subject": d["subject"],
            "variant": d["variant"], "url": f"/api/asset-files/{d['_id']}", "cutout_url": f"/api/asset-files/{d['_id']}?cut=1" if d.get("cutout") not in (None, "", "-") else None,
            "source_story": d.get("source_story")}


@router.get("/assets")
async def list_assets(request: Request, style: str = "", category: str = "", kind: str = "", q: str = "", limit: int = 120):
    await _user(request)
    filt = {k: v for k, v in (("style", style), ("category", category), ("kind", kind)) if v}
    if q:
        filt["subject"] = {"$regex": q, "$options": "i"}
    docs = await db.assets.find(filt).sort([("category", 1), ("slug", 1), ("variant", 1)]).to_list(max(1, min(limit, 500)))
    cats = {c: k for c, (k, _) in asset_catalog.CATALOG.items()}
    cats.update({"story_locations": "background", "story_scenes": "scene", "story_characters": "element"})
    return {"assets": [out(d) for d in docs], "categories": cats,
            "styles": assets.STYLE_ORDER}


@router.get("/asset-files/{asset_id:path}")
async def asset_file(asset_id: str, request: Request, cut: int = 0):
    await _user(request)
    d = await db.assets.find_one({"_id": asset_id})
    p = Path((d or {}).get("cutout" if cut else "path") or "-")
    if not d or not p.is_file():
        raise HTTPException(404, "asset not found")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@router.get("/assets/stats")
async def asset_stats(request: Request):
    await _user(request)
    return await assets.stats()


class PauseBody(BaseModel):
    paused: bool


@router.post("/admin/assets/pause")
async def pause_assets(body: PauseBody, request: Request):
    user = await _user(request)
    if not user.get("is_admin"):
        raise HTTPException(403, "admin only")
    await db.settings.update_one({"key": "asset_gen"}, {"$set": {"paused": body.paused}}, upsert=True)
    return await assets.stats()


# ---------- autopilot (daily production) ----------
class AutopilotBody(BaseModel):
    enabled: bool | None = None
    videos_per_day: int | None = None
    lengths: list[int] | None = None
    daily_minutes: float | None = None
    channels: list[str] | None = None
    length_seconds: int | None = None
    art_style: str | None = None
    clip_coverage: str | None = None
    max_backlog: int | None = None


@router.get("/admin/autopilot")
async def autopilot_status(request: Request):
    from services import autopilot
    user = await _user(request)
    if not user.get("is_admin"):
        raise HTTPException(403, "admin only")
    return {"settings": await autopilot.settings(), "status": await autopilot.status()}


@router.put("/admin/autopilot")
async def autopilot_update(body: AutopilotBody, request: Request):
    from services import autopilot, render_opts
    user = await _user(request)
    if not user.get("is_admin"):
        raise HTTPException(403, "admin only")
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if "daily_minutes" in patch:
        patch["daily_minutes"] = max(0.0, min(60.0, float(patch["daily_minutes"])))
    if "videos_per_day" in patch:
        patch["videos_per_day"] = max(0, min(12, int(patch["videos_per_day"])))
    if "lengths" in patch:
        patch["lengths"] = [max(60, min(600, int(x))) for x in patch["lengths"]][:6] or [300]
    if "max_backlog" in patch:
        patch["max_backlog"] = max(1, min(4, int(patch["max_backlog"])))
    if "art_style" in patch and patch["art_style"] not in render_opts.ART_STYLES:
        raise HTTPException(400, "unknown art style")
    if "clip_coverage" in patch and patch["clip_coverage"] not in ("mix", "full"):
        raise HTTPException(400, "clip_coverage must be mix or full")
    await db.settings.update_one({"key": "autopilot"}, {"$set": patch}, upsert=True)
    return await autopilot_status(request)
