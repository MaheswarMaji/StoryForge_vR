"""Content-addressed cache for LLM JSON calls.

Keyed by (model, system prompt hash, user prompt hash, kind). On a re-run of
the same story, script/editor/QA/metadata calls return instantly from MongoDB
instead of re-running the CPU inference — typically 3–5 minutes saved per
retry. Cache is bypassed when LLM_CACHE_BUST=1 is set (for prompt iteration).
"""
import hashlib
import json
import os

from db import db

_MAX_BYTES = int(os.environ.get("LLM_CACHE_MAX_BYTES", str(2 * 1024 * 1024)))


def _key(model: str, system: str, prompt: str, kind: str) -> str:
    h = hashlib.sha256()
    h.update(model.encode())
    h.update(b"\x00")
    h.update(system.encode())
    h.update(b"\x00")
    h.update(prompt.encode())
    h.update(b"\x00")
    h.update(kind.encode())
    return h.hexdigest()


async def get(model: str, system: str, prompt: str, kind: str):
    if os.environ.get("LLM_CACHE_BUST") == "1":
        return None
    doc = await db.llm_cache.find_one({"_id": _key(model, system, prompt, kind)})
    return doc.get("value") if doc else None


async def put(model: str, system: str, prompt: str, kind: str, value):
    if os.environ.get("LLM_CACHE_BUST") == "1":
        return
    try:
        serialized = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return
    if len(serialized) > _MAX_BYTES:
        return
    from models import utcnow
    await db.llm_cache.update_one(
        {"_id": _key(model, system, prompt, kind)},
        {"$set": {"value": value, "model": model, "kind": kind,
                  "size": len(serialized), "updated_at": utcnow()}},
        upsert=True,
    )