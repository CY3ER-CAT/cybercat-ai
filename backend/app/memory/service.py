"""Long-term memory with semantic search, falling back to word overlap if no embedding model is available."""
import re

import numpy as np
from sqlalchemy import or_, select

from app.database.models import Memory, now
from app.database.session import db, get_pref
from app.intelligence import router
from app.intelligence.providers import ProviderError
from app.security.secrets import contains_secret

CATEGORIES = ("personal", "project", "conversation", "technical")
DEFAULT_EMBED = "qwen3-embedding:0.6b"


async def _embed(text: str) -> tuple[np.ndarray | None, str | None]:
    if get_pref("brain") == "claude":
        return None, None  # the local AI is switched off; memories are matched by words instead
    model = get_pref("embedding_model", DEFAULT_EMBED)
    try:
        vector = np.asarray((await router.build("ollama").embed(model, [text]))[0], dtype=np.float32)
        return vector / (np.linalg.norm(vector) or 1), model
    except (ProviderError, KeyError, IndexError):
        return None, None


async def save(content: str, category: str, project_id: str | None = None, source: str = "user",
               memory_id: str | None = None) -> dict:
    content = content.strip()
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
    if not content or len(content) > 4000:
        raise ValueError("Memory must be 1-4000 characters")
    if contains_secret(content):
        raise ValueError("That looks like a password or key. Credentials are never stored in memory.")
    vector, model = await _embed(content)
    with db() as s:
        row = s.get(Memory, memory_id) if memory_id else s.scalar(select(Memory).where(
            Memory.content == content, Memory.project_id == project_id))
        if memory_id and row is None:
            raise KeyError("No such memory")
        if row is None:
            row = Memory(source=source)
            s.add(row)
        row.content, row.category, row.project_id = content, category, project_id
        row.embedding, row.embedding_model = (vector.tobytes() if vector is not None else None), model
        s.flush()
        return row.as_dict("embedding")


async def recall(query: str, project_id: str | None = None, limit: int = 6) -> list[dict]:
    with db() as s:
        rows = list(s.scalars(select(Memory).where(
            or_(Memory.expires_at.is_(None), Memory.expires_at > now()),
            or_(Memory.project_id.is_(None), Memory.project_id == project_id))))
    if not rows:
        return []
    vector, model = await _embed(query)
    words = set(re.findall(r"\w{3,}", query.lower()))
    scored = []
    for row in rows:
        overlap = len(words & set(re.findall(r"\w{3,}", row.content.lower()))) / (len(words) or 1)
        similarity = 0.0
        if vector is not None and row.embedding and row.embedding_model == model:
            similarity = float(vector @ np.frombuffer(row.embedding, dtype=np.float32))
        # Unrelated sentences score about 0.35 with the default model, related ones about 0.55 and up.
        if similarity >= 0.45 or overlap >= 0.3:
            scored.append((max(similarity, overlap), row))
    scored.sort(key=lambda item: -item[0])
    return [{**row.as_dict("embedding"), "score": round(score, 3)} for score, row in scored[:limit]]
