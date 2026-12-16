import argparse
import asyncio
import hmac
import logging
import os
import socket
from contextlib import asynccontextmanager

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

from app.agents import tools as agent_tools
from app.api.routes import api
from app.computer import everyday, hands, settings, sites
from app.computer import tools as computer_tools
from app.connections import chats, gmail, hub, notion, whatsapp
from app.connections.telegram import bot
from app.core import power
from app.core.config import VERSION, local_token, port
from app.core.events import bus
from app.database.models import AgentTask, ApprovalRequest, Notification, ProjectTask, now
from app.database.session import db, init_db
from app.development import files, terminal
from app.intelligence import router
from app.intelligence.providers import ProviderError
from app.memory import learn
from app.remote.service import remote
from app.research import social, web
from app.security import scanner
from app.security.gateway import Denied, gateway
from app.skills import library as skills
from app.voice.engine import engine

log = logging.getLogger(__name__)
ORIGINS = ["tauri://localhost", "http://tauri.localhost", "http://localhost:1420", "http://127.0.0.1:1420"]


def register_tools() -> None:
    for module in (files, terminal, web, social, computer_tools, hands, sites, everyday, settings, gmail, chats, hub, whatsapp, notion, agent_tools, scanner, skills):
        module.register()


async def reminders() -> None:
    while True:
        with db() as s:
            for task in s.scalars(select(ProjectTask).where(ProjectTask.due_at <= now(), ProjectTask.status != "done")):
                task.due_at = None
                s.add(Notification(title="Reminder", body=task.title))
                bus.publish("notice", text=f"Chief, a reminder: {task.title}")
        await asyncio.sleep(15)


async def watch_parent(pid: int, server: uvicorn.Server) -> None:
    """Shut down if the desktop app that started us goes away, so no orphan keeps the port."""
    import psutil
    while psutil.pid_exists(pid):
        await asyncio.sleep(2)
    server.should_exit = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    local_token()  # the desktop app reads this file as soon as /health answers
    init_db()
    router.seed()
    if getattr(app.state, "start_asleep", False):
        power.start_asleep()
    else:
        gateway.restore()
    if not gateway.tools:
        register_tools()
    with db() as s:  # anything still open belonged to a previous run
        s.execute(update(ApprovalRequest).where(ApprovalRequest.status == "pending").values(status="expired"))
        s.execute(update(AgentTask).where(AgentTask.status == "running").values(status="interrupted", finished_at=now()))
    jobs = [asyncio.create_task(reminders()), asyncio.create_task(learn.observe())]
    jobs.append(asyncio.create_task(bot.start()))
    if getattr(app.state, "start_asleep", False):  # a real launch, not a test
        power.ensure_ollama()
    if gateway.stopped:
        jobs.append(asyncio.create_task(power.listen_for_wake()))
    if parent := getattr(app.state, "parent", None):
        jobs.append(asyncio.create_task(watch_parent(parent, app.state.server)))
    yield
    for job in jobs:
        job.cancel()
    await engine.stop()
    await remote.stop()
    await bot.stop()


def require_token(request: Request) -> None:
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not hmac.compare_digest(supplied.encode(), local_token().encode()):
        raise HTTPException(401, "Not authorised")


app = FastAPI(title="CY3ER CAT", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["*"], allow_headers=["Authorization", "Content-Type"])
app.include_router(api, dependencies=[Depends(require_token)])


def _handler(status: int):
    async def handle(_request, exc):
        return JSONResponse({"detail": str(exc).strip("'\"")}, status)
    return handle


for error, code in ((Denied, 403), (PermissionError, 403), (KeyError, 404), (ValueError, 422), (ProviderError, 502),
                    (RuntimeError, 500), (OSError, 500)):
    app.add_exception_handler(error, _handler(code))


@app.get("/health")
def health() -> dict:
    return {"app": "cy3er-cat", "version": VERSION}


windows: set[WebSocket] = set()
_closing: set[asyncio.Task] = set()


async def mic_off_when_unattended(delay: float = 8) -> None:
    """With no window connected nothing shows that the microphone is on, so turn it off."""
    await asyncio.sleep(delay)
    if not windows and engine.mode != "off":
        await engine.stop()


@app.websocket("/ws")
async def events(socket: WebSocket) -> None:
    if socket.headers.get("origin") not in {None, *ORIGINS}:
        await socket.close(4403)
        return
    await socket.accept()
    try:  # browsers cannot set headers here, so the token is the first message
        token = await asyncio.wait_for(socket.receive_text(), 5)
    except (TimeoutError, WebSocketDisconnect):
        return
    if not hmac.compare_digest(token.encode(), local_token().encode()):
        await socket.close(4401)
        return
    with bus.subscribe() as queue:
        async def send():
            while True:
                await socket.send_json(await queue.get())
        sender = asyncio.create_task(send())
        windows.add(socket)
        try:
            while True:
                await socket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            sender.cancel()
            windows.discard(socket)
            if not windows:
                task = asyncio.create_task(mic_off_when_unattended())
                _closing.add(task)
                task.add_done_callback(_closing.discard)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent", type=int, help="exit when this process exits")
    args = parser.parse_args()
    os.umask(0o077)
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port())) == 0:
            raise SystemExit(f"Port {port()} is in use. CY3ER CAT is probably already running.")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port(), log_level="warning"))
    app.state.parent, app.state.server, app.state.start_asleep = args.parent, server, True
    server.run()


if __name__ == "__main__":
    main()
