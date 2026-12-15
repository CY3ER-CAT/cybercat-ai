"""Remote access for paired devices.

Runs as a separate TLS server that exposes only the routes below, never the desktop API. It is off by default.
A device pairs with a short-lived code, waits for approval on this computer, then proves it holds its secret by
answering a one-time challenge. Sessions last 15 minutes.
"""
import asyncio
import hashlib
import hmac
import ipaddress
import os
import secrets
import socket
import time
from collections import defaultdict, deque
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psutil
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.agents import orchestrator
from app.core import power
from app.core.config import data_dir
from app.core.events import bus
from app.database.models import (
    AgentTask,
    ApprovalRequest,
    Conversation,
    Message,
    Project,
    RemoteDevice,
    RemoteSession,
    now,
)
from app.database.session import db, get_pref
from app.security import audit
from app.security.gateway import Context, Denied, gateway

SESSION = timedelta(minutes=15)
sha = lambda text: hashlib.sha256(text.encode()).hexdigest()


class Limiter:
    def __init__(self, limit: int, window: float):
        self.limit, self.window, self.hits = limit, window, defaultdict(deque)

    def check(self, key: str) -> None:
        hits, at = self.hits[key], time.monotonic()
        while hits and hits[0] < at - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            raise HTTPException(429, "Too many attempts. Wait a minute.")
        hits.append(at)


class Pairing:
    """One active code at a time; five wrong guesses or five minutes end it."""
    code: str | None = None
    expires = 0.0
    failures = 0

    def create(self) -> str:
        self.code, self.expires, self.failures = f"{secrets.randbelow(10**8):08d}", time.monotonic() + 300, 0
        return self.code

    def redeem(self, code: str) -> bool:
        if self.code is None or time.monotonic() > self.expires:
            return False
        if not hmac.compare_digest(self.code.encode(), code.encode()):
            self.failures += 1
            if self.failures >= 5:
                self.code = None
            return False
        self.code = None
        return True


pairing = Pairing()
challenges: dict[str, tuple[str, float]] = {}
auth_limit, request_limit = Limiter(10, 60), Limiter(120, 60)
app = FastAPI(title="CY3ER CAT Remote", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request: Request, call_next) -> Response:
    if int(request.headers.get("content-length") or 0) > 100_000:
        return Response("Too large", 413)
    response = await call_next(request)
    response.headers.update({
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store", "Content-Security-Policy":
        "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:"})
    return response


class PairBody(BaseModel):
    code: str = Field(max_length=12)
    name: str = Field(min_length=1, max_length=60)
    os: str = Field("", max_length=60)


class DeviceBody(BaseModel):
    device_id: str = Field(max_length=40)


class LoginBody(DeviceBody):
    proof: str = Field(max_length=64)


class ChatBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None


class DecisionBody(BaseModel):
    approve: bool


def client(request: Request) -> str:
    return request.client.host if request.client else "?"


@app.get("/")
def page() -> HTMLResponse:
    return HTMLResponse((Path(__file__).parent / "remote.html").read_text())


@app.post("/pair")
async def pair(body: PairBody, request: Request) -> dict:
    auth_limit.check(client(request))
    if not pairing.redeem(body.code):
        audit.record("remote.pair_failed", "remote", address=client(request))
        raise HTTPException(403, "That code is wrong or has expired")
    secret = secrets.token_urlsafe(32)
    with db() as s:
        device = RemoteDevice(name=body.name, os=body.os, secret_hash=sha(secret))
        s.add(device)
    audit.record("remote.pair_requested", device.id, name=body.name, address=client(request))
    bus.publish("device", device=device.as_dict("secret_hash"))
    return {"device_id": device.id, "secret": secret}


@app.post("/challenge")
def challenge(body: DeviceBody, request: Request) -> dict:
    auth_limit.check(client(request))
    at = time.monotonic()
    for key in [k for k, v in challenges.items() if v[1] < at]:
        del challenges[key]
    nonce = secrets.token_hex(32)
    challenges[body.device_id] = (nonce, at + 60)
    return {"nonce": nonce}  # same answer for unknown devices, so ids cannot be probed


@app.post("/login")
def login(body: LoginBody, request: Request) -> dict:
    auth_limit.check(client(request))
    nonce, expires = challenges.pop(body.device_id, ("", 0.0))  # popped: a captured proof cannot be replayed
    with db() as s:
        device = s.get(RemoteDevice, body.device_id)
        expected = hmac.new((device.secret_hash if device else "x").encode(), nonce.encode(), hashlib.sha256).hexdigest()
        if not (device and nonce and time.monotonic() < expires and hmac.compare_digest(expected.encode(), body.proof.encode())):
            audit_failure = True
        else:
            audit_failure = False
            if device.status != "approved":
                raise HTTPException(403, f"This device is {device.status}. Approve it on the computer.")
            token = secrets.token_urlsafe(32)
            device.last_seen_at = now()
            s.add(RemoteSession(device_id=device.id, token_hash=sha(token), expires_at=now() + SESSION))
    if audit_failure:
        audit.record("remote.login_failed", "remote", address=client(request))
        raise HTTPException(401, "Sign-in failed")
    audit.record("remote.login", body.device_id)
    return {"token": token, "expires_in": int(SESSION.total_seconds()), "max_level": device.max_level}


def session(request: Request) -> RemoteDevice:
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    with db() as s:
        row = s.execute(select(RemoteSession, RemoteDevice).join(RemoteDevice).where(
            RemoteSession.token_hash == sha(token), RemoteSession.revoked.is_(False),
            RemoteSession.expires_at > now(), RemoteDevice.status == "approved")).first()
        if row is None:
            raise HTTPException(401, "Session expired")
        row[1].last_seen_at = now()
    request_limit.check(row[1].id)
    return row[1]


@app.get("/status")
def status(device: RemoteDevice = Depends(session)) -> dict:
    from app.computer.tools import system_status
    with db() as s:
        return {
            "stopped": gateway.stopped, "system": system_status(), "max_level": device.max_level,
            "tasks": [t.as_dict("result") for t in s.scalars(select(AgentTask).order_by(AgentTask.created_at.desc()).limit(8))],
            "projects": [{"name": p.name, "status": p.status} for p in s.scalars(select(Project))],
            "approvals": [a.as_dict("digest") for a in s.scalars(
                select(ApprovalRequest).where(ApprovalRequest.status == "pending"))]}


def owned(conversation_id: str, device: RemoteDevice) -> None:
    """A device sees only the conversations it started."""
    with db() as s:
        first = s.scalar(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.seq).limit(1))
    if first is None or first.meta.get("origin") != device.id:
        raise HTTPException(404, "No such conversation")


@app.post("/chat")
async def chat(body: ChatBody, device: RemoteDevice = Depends(session)) -> dict:
    if gateway.stopped:
        raise HTTPException(409, "Asleep. Press Resume on the computer.")
    if body.conversation_id:
        owned(body.conversation_id, device)
    conversation_id = body.conversation_id
    if not conversation_id:
        with db() as s:
            row = Conversation()
            s.add(row)
        conversation_id = row.id
    if conversation_id in orchestrator.active:
        raise HTTPException(409, "Still working on your last message")
    audit.record("remote.chat", device.id)
    _spawn(orchestrator.chat(conversation_id, body.text, ctx=Context(origin=device.id, max_level=device.max_level)))
    await asyncio.sleep(0)
    return {"conversation_id": conversation_id}


_jobs: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _jobs.add(task)
    task.add_done_callback(_jobs.discard)


@app.get("/chat/{conversation_id}")
def messages(conversation_id: str, device: RemoteDevice = Depends(session)) -> dict:
    owned(conversation_id, device)
    with db() as s:
        rows = [{"role": m.role, "content": m.content} for m in s.get(Conversation, conversation_id).messages]
    return {"busy": conversation_id in orchestrator.active, "messages": rows}


@app.post("/chat/{conversation_id}/cancel")
async def cancel(conversation_id: str, device: RemoteDevice = Depends(session)) -> dict:
    owned(conversation_id, device)
    return {"cancelled": orchestrator.cancel(conversation_id)}


@app.post("/approvals/{approval_id}")
async def decide(approval_id: str, body: DecisionBody, device: RemoteDevice = Depends(session)) -> dict:
    try:
        gateway.decide(approval_id, body.approve, device.id, device.max_level)
    except Denied as exc:
        raise HTTPException(403, str(exc)) from exc
    return {"ok": True}


@app.post("/stop")
async def stop(device: RemoteDevice = Depends(session)) -> dict:
    """Any paired device may stop everything. Resuming needs the computer itself."""
    await power.sleep(device.id)
    return {"stopped": True}


@app.get("/screenshot")
async def screenshot(device: RemoteDevice = Depends(session)) -> Response:
    from app.computer.tools import capture
    if device.max_level < 2 or not get_pref("remote_screenshots", False):
        raise HTTPException(403, "Remote screenshots are turned off in Settings on the computer")
    audit.record("remote.screenshot", device.id)
    bus.publish("notice", text=f"{device.name} viewed the screen")
    image, _ = await asyncio.to_thread(capture)
    return Response(image, media_type="image/png")


def approve_device(device_id: str, max_level: int) -> None:
    with db() as s:
        device = s.get(RemoteDevice, device_id)
        if device is None:
            raise KeyError("No such device")
        device.status, device.max_level = "approved", max_level
    audit.record("remote.device_approved", id=device_id, max_level=max_level)


def revoke_device(device_id: str) -> None:
    with db() as s:
        device = s.get(RemoteDevice, device_id)
        if device is None:
            raise KeyError("No such device")
        device.status = "revoked"
        s.execute(update(RemoteSession).where(RemoteSession.device_id == device_id).values(revoked=True))
    audit.record("remote.device_revoked", id=device_id)


def certificate(address: str) -> tuple[Path, Path, str]:
    """Self-signed certificate for one address. Its fingerprint is shown in the app for comparison."""
    cert_path, key_path = (data_dir() / f"remote-{address.replace(':', '_')}.{ext}" for ext in ("crt", "key"))
    if cert_path.exists():
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        if cert.not_valid_after_utc < datetime.now(UTC) + timedelta(days=7):
            cert_path.unlink()
    if not cert_path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CY3ER CAT")])
        start = datetime.now(UTC) - timedelta(minutes=5)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(start + timedelta(days=365))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]), False)
                .add_extension(x509.BasicConstraints(False, None), True).sign(key, hashes.SHA256()))
        key_path.unlink(missing_ok=True)
        with os.fdopen(os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    return cert_path, key_path, cert.fingerprint(hashes.SHA256()).hex(":").upper()


def addresses() -> list[dict]:
    """Private addresses that may be listened on. Public addresses are never offered."""
    tailnet = ipaddress.ip_network("100.64.0.0/10")
    out = []
    for name, entries in psutil.net_if_addrs().items():
        for entry in entries:
            if entry.family == socket.AF_INET:
                ip = ipaddress.ip_address(entry.address)
                if ip in tailnet:
                    out.append({"address": entry.address, "interface": name, "kind": "vpn"})
                elif ip.is_private and not ip.is_loopback and not ip.is_link_local:
                    out.append({"address": entry.address, "interface": name, "kind": "local network"})
    return sorted(out, key=lambda a: a["kind"] != "vpn")


class RemoteServer:
    def __init__(self) -> None:
        self.server: uvicorn.Server | None = None
        self.task: asyncio.Task | None = None
        self.info: dict = {}

    def status(self) -> dict:
        return {"running": self.task is not None and not self.task.done(), **self.info}

    async def start(self, address: str, port: int = 8738) -> dict:
        if address not in {a["address"] for a in addresses()}:
            raise ValueError("Choose one of this computer's private addresses")
        await self.stop()
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((address, port))  # uvicorn exits the process on a bind failure, so fail here first
        cert, key, fingerprint = certificate(address)
        self.server = uvicorn.Server(uvicorn.Config(app, host=address, port=port, ssl_certfile=cert, ssl_keyfile=key,
                                                    log_level="warning", server_header=False))
        self.server.capture_signals = nullcontext  # the main server owns signals
        self.task = asyncio.create_task(self.server.serve())
        self.info = {"url": f"https://{address}:{port}", "fingerprint": fingerprint}
        audit.record("remote.server_on", address=address, port=port)
        return self.status()

    async def stop(self) -> None:
        if self.server and self.task:
            self.server.should_exit = True
            await asyncio.wait([self.task], timeout=5)
            self.task.cancel()
            self.server, self.task, self.info = None, None, {}
            audit.record("remote.server_off")


remote = RemoteServer()
