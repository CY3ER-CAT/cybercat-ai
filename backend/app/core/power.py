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
_opening = asyncio.Lock()
_starting: asyncio.Task | None = None


async def start_ollama() -> bool:
    """Open the Ollama app in the background if the local AI is not answering, then load its model list. False if it could not."""
    try:
        await router.refresh("ollama")
        return True
    except ProviderError:
        pass
    if IS_MAC:
        command = ["/usr/bin/open", "-g", "-j", "-a", "Ollama"]
    elif IS_WINDOWS:
        command = [os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama app.exe")]
    else:
        return False
    try:
        process = await asyncio.create_subprocess_exec(*command, stderr=asyncio.subprocess.DEVNULL)
        missing = IS_MAC and await process.wait() != 0
    except OSError:
        missing = True
    if missing:
        bus.publish("notice", text="I need the free Ollama app for my local AI. Install it from ollama.com, then reopen me.")
        return False
    for _ in range(40):
        await asyncio.sleep(1)
        with contextlib.suppress(ProviderError):
            await router.refresh("ollama")
            bus.publish("notice", text="My local AI is ready, Chief.")
            return True
    bus.publish("notice", text="Ollama is taking too long to start. Please open it yourself.")
    return False


def later(job) -> None:
    task = asyncio.create_task(job)
    _jobs.add(task)
    task.add_done_callback(_jobs.discard)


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


async def sleep(actor: str = "local", listen: bool = False) -> None:
    """STOP turns the microphone off. Asked by voice, it stays on for the wake-up call only."""
    gateway.stop(actor)  # first and synchronous: everything after this is tidying up
    for conversation_id in list(orchestrator.active):
        orchestrator.cancel(conversation_id)
    await engine.stop()
    modes.activate("normal", speak=False)
    if listen:
        await engine.start("asleep")
    else:
        await listen_for_wake()
    if actor == "local":  # after the microphone, because starting it cuts speech off
        engine.speaker.say("Normal mode activated, Chief. Going to sleep.")
    task = asyncio.create_task(unload_models())
    _jobs.add(task)
    task.add_done_callback(_jobs.discard)


async def listen_for_wake() -> None:
    """Optional: keep the microphone on while asleep, hearing only the wake-up call."""
    if get_pref("wake_by_voice", False):
        await engine.start("asleep")


async def wake_by_voice() -> None:
    if gateway.stopped:
        await wake_up(hello="I'm awake! ")


async def start_microphone() -> None:
    """Listen while awake. A missing speech model is not downloaded here, and a broken microphone must not block waking."""
    if not engine.recognizer.downloaded():
        return
    try:
        await engine.start(get_pref("listen_mode", "conversation"))
    except Exception as exc:
        bus.publish("notice", text=f"My microphone didn't start, Chief: {exc}")


async def wake_up(hello: str = "") -> None:
    gateway.resume()
    await start_microphone()
    if not gateway.stopped:  # STOP may have been pressed meanwhile
        wake(hello)


async def opened() -> None:
    """Chief opened the window: wake up, listen and say hello. Does nothing if already awake and listening."""
    global _greeted
    async with _opening:
        if not gateway.stopped and engine.mode != "off":
            return
        gateway.resume()
        ensure_ollama()
        modes.activate("hacker", speak=False)
        await start_microphone()
        if gateway.stopped:
            return
        _greeted = True
        if get_pref("greeting", True):
            engine.speaker.say(greeting.compose().replace("CY3ER CAT", "Cyber Cat"))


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
    """The service starts asleep; it wakes when the window is opened, so a background start or a restart stays quiet."""
    gateway.stopped = True
    set_pref("stopped", True)
    set_pref("mode", "normal")
