"""Sleep and wake. Asleep means nothing runs: no tools, chat, microphone or loaded AI model."""
import asyncio
import contextlib
import os

import httpx
from sqlalchemy import select

from app.agents import orchestrator
from app.core import modes
from app.core.config import IS_MAC, IS_WINDOWS
from app.core.events import bus
from app.database.models import AIModel, AIProvider
from app.database.session import db, get_pref, set_pref
from app.intelligence import router
from app.intelligence.providers import ProviderError
from app.security.gateway import gateway
from app.voice import greeting
from app.voice.engine import engine

_jobs: set[asyncio.Task] = set()
_greeted = False
_starting: asyncio.Task | None = None


async def start_ollama() -> None:
    """Open the Ollama app in the background if the local AI is not answering, then load its model list."""
    try:
        await router.refresh("ollama")
        return
    except ProviderError:
        pass
    if IS_MAC:
        command = ["/usr/bin/open", "-g", "-j", "-a", "Ollama"]
    elif IS_WINDOWS:
        command = [os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama app.exe")]
    else:
        return
    try:
        process = await asyncio.create_subprocess_exec(*command, stderr=asyncio.subprocess.DEVNULL)
        missing = IS_MAC and await process.wait() != 0
    except OSError:
        missing = True
    if missing:
        bus.publish("notice", text="I need the free Ollama app for my local AI. Install it from ollama.com, then reopen me.")
        return
    for _ in range(40):
        await asyncio.sleep(1)
        with contextlib.suppress(ProviderError):
            await router.refresh("ollama")
            bus.publish("notice", text="My local AI is ready, Chief.")
            return
    bus.publish("notice", text="Ollama is taking too long to start. Please open it yourself.")


def ensure_ollama() -> None:
    global _starting
    if get_pref("brain") == "claude":
        return
    if _starting is None or _starting.done():
        _starting = asyncio.create_task(start_ollama())


async def unload_models() -> None:
    """Ask Ollama to free the memory of any model this app uses. It loads again on the next question."""
    with db() as s:
        url = s.scalar(select(AIProvider.base_url).where(AIProvider.name == "ollama"))
        ours = set(s.scalars(select(AIModel.name).join(AIProvider).where(AIProvider.name == "ollama")))
    with contextlib.suppress(httpx.HTTPError, ValueError, KeyError):
        async with httpx.AsyncClient(timeout=10) as client:
            for model in (await client.get(f"{url}/api/ps")).json()["models"]:
                if model["name"] in ours:
                    await client.post(f"{url}/api/generate", json={"model": model["name"], "keep_alive": 0})


async def sleep(actor: str = "local") -> None:
    gateway.stop(actor)  # first and synchronous: everything after this is tidying up
    for conversation_id in list(orchestrator.active):
        orchestrator.cancel(conversation_id)
    await engine.stop()
    modes.activate("normal", speak=False)
    if actor == "local":
        engine.speaker.say("Normal mode activated, Chief. Going to sleep.")
    await listen_for_wake()
    task = asyncio.create_task(unload_models())
    _jobs.add(task)
    task.add_done_callback(_jobs.discard)


async def listen_for_wake() -> None:
    """Optional: keep the microphone on while asleep, hearing only the wake-up call."""
    if get_pref("wake_by_voice", False):
        await engine.start("asleep")


async def wake_by_voice() -> None:
    if gateway.stopped:
        await engine.start("conversation")  # Chief called out loud, so keep listening for what comes next
        wake(hello="I'm awake! ")


def wake(hello: str = "") -> None:
    global _greeted
    gateway.resume()
    ensure_ollama()
    if engine.mode == "asleep":  # woken by the button: that microphone was only for the wake-up call
        task = asyncio.create_task(engine.stop())
        _jobs.add(task)
        task.add_done_callback(_jobs.discard)
    message = hello + modes.activate("hacker", speak=False)
    if not _greeted and get_pref("greeting", True):
        message += " " + greeting.compose()
    _greeted = True
    engine.speaker.say(message.replace("CY3ER CAT", "Cyber Cat"))


def start_asleep() -> None:
    """Every launch waits for Chief to press Resume."""
    gateway.stopped = True
    set_pref("stopped", True)
    set_pref("mode", "normal")
