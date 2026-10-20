"""Character library API (roadmap #1): reusable characters with a bible text and a reference portrait."""
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from db import db
from job_queue import enqueue
from models import utcnow
from routes import _owned_story
from routers.features import _user
from services import character_library as lib

router = APIRouter(prefix="/api")
MAX_CHARACTERS = 200


class CharacterBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=10, max_length=1400)
    aliases: list[str] = Field(default_factory=list, max_length=8)


class PortraitBody(BaseModel):
    style: str = Field(default="", max_length=400)


async def _owned(request: Request, char_id: str) -> dict:
    user = await _user(request)
    q = {"_id": char_id} if user.get("is_admin") else {"_id": char_id, "owner_id": user["user_id"]}
    c = await db.characters.find_one(q)
    if not c:
        raise HTTPException(404, "character not found")
    return c


@router.get("/characters")
async def list_characters(request: Request, style: str = ""):
    user = await _user(request)
    return {"characters": [lib.out(c, style) for c in await lib.list_for(user["user_id"])],
            "standard": [lib.out(c, style) for c in await lib.list_for(lib.STANDARD_OWNER)]}


@router.post("/characters")
async def create_character(request: Request, body: CharacterBody):
    user = await _user(request)
    if await db.characters.count_documents({"owner_id": user["user_id"]}) >= MAX_CHARACTERS:
        raise HTTPException(400, f"library is full ({MAX_CHARACTERS} characters)")
    clash = [l["name"] for l in await lib.list_for(user["user_id"]) if lib.keys(l) & lib.keys(body.model_dump())]
    if clash:
        raise HTTPException(409, f"'{clash[0]}' already uses that name or alias")
    return lib.out(await lib.create(user["user_id"], body.name, body.description, body.aliases, source="manual"))


@router.put("/characters/{char_id}")
async def update_character(request: Request, char_id: str, body: CharacterBody):
    c = await _owned(request, char_id)
    clash = [l["name"] for l in await lib.list_for(c["owner_id"])
             if l["_id"] != char_id and lib.keys(l) & lib.keys(body.model_dump())]
    if clash:
        raise HTTPException(409, f"'{clash[0]}' already uses that name or alias")
    await db.characters.update_one({"_id": char_id}, {"$set": {
        "name": body.name.strip(), "description": body.description.strip(),
        "aliases": [a.strip()[:60] for a in body.aliases if a.strip()], "updated_at": utcnow()}})
    return lib.out(await db.characters.find_one({"_id": char_id}))


@router.delete("/characters/{char_id}")
async def delete_character(request: Request, char_id: str):
    await lib.delete(await _owned(request, char_id))
    return {"ok": True}


@router.get("/characters/{char_id}/portrait")
async def character_portrait(request: Request, char_id: str, style: str = ""):
    await _user(request)
    c = await db.characters.find_one({"_id": char_id})
    if c and c.get("owner_id") != lib.STANDARD_OWNER:
        c = await _owned(request, char_id)
    p = lib.portrait_for(c or {}, style)
    if not p:
        raise HTTPException(404, "no portrait yet")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-cache"})


@router.post("/characters/{char_id}/portrait")
async def upload_portrait(request: Request, char_id: str, file: UploadFile = File(...)):
    c = await _owned(request, char_id)
    data = await file.read()
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(413, "portrait must be under 12 MB")
    with tempfile.NamedTemporaryFile(suffix=Path(file.filename or "x.png").suffix or ".png") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            await lib.set_portrait(c, Path(tmp.name))
        except Exception:
            raise HTTPException(400, "that file is not an image")
    await db.characters.update_one({"_id": char_id}, {"$set": {"portrait_status": "ready", "portrait_error": ""}})
    return lib.out(await db.characters.find_one({"_id": char_id}))


@router.post("/characters/{char_id}/portrait/generate")
async def generate_portrait(request: Request, char_id: str, body: PortraitBody):
    await _owned(request, char_id)
    job = await enqueue("character_portrait", char_id, "Character portrait", payload={"style": body.style})
    if not job:
        raise HTTPException(409, "a portrait is already being rendered for this character")
    await db.characters.update_one({"_id": char_id}, {"$set": {"portrait_status": "queued", "portrait_error": ""}})
    return {"job_id": job}


@router.post("/stories/{story_id}/characters/{char_id}/save-to-library")
async def save_story_character(request: Request, story_id: str, char_id: str):
    user = await _user(request)
    story = await _owned_story(request, story_id)
    try:
        c = await lib.save_from_story(user["user_id"], story, char_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return lib.out(c)


@router.post("/stories/{story_id}/characters/apply-library")
async def apply_library(request: Request, story_id: str):
    story = await _owned_story(request, story_id)
    if story.get("status") in ("rendering", "scripting"):
        raise HTTPException(409, "wait for the active job to finish")
    return {"matched": await lib.apply_to_story(story_id)}
