"""Append-only audit trail. Each row hashes the one before it, so edits are detectable."""
import hashlib
import json
import threading

from sqlalchemy import select

from app.database.models import AuditLog, now
from app.database.session import db
from app.security.secrets import redact

_lock = threading.Lock()


def _digest(prev: str, at, actor: str, event: str, detail: dict) -> str:
    payload = json.dumps([prev, at.isoformat(), actor, event, detail], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def record(event: str, actor: str = "local", **detail) -> None:
    detail = json.loads(json.dumps(redact(detail), default=str))
    with _lock, db() as s:
        last = s.scalar(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1))
        prev, at = (last.hash if last else "0" * 64), now()
        s.add(AuditLog(created_at=at, actor=actor, event=event, detail=detail, prev_hash=prev,
                       hash=_digest(prev, at, actor, event, detail)))


def verify() -> dict:
    prev, count = "0" * 64, 0
    with db() as s:
        for row in s.scalars(select(AuditLog).order_by(AuditLog.seq)):
            if row.prev_hash != prev or row.hash != _digest(prev, row.created_at, row.actor, row.event, row.detail):
                return {"ok": False, "broken_at": row.seq}
            prev, count = row.hash, count + 1
    return {"ok": True, "entries": count}
