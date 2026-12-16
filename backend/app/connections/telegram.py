"""Chief's own Telegram bot as a remote control that works from any network.

The computer only makes outgoing connections, so nothing has to be reachable from outside. The bot answers one person:
whoever entered the short-lived code shown on this computer. Everyone else is ignored.
"""
import asyncio
import logging
import re
import time

import httpx

from app.core.events import bus
from app.database.models import Conversation
from app.database.session import db, get_pref, set_pref
from app.remote.service import Pairing
from app.security import audit, secrets
from app.security.gateway import Context, Denied, gateway

log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)  # its info lines contain the bot's token
ORIGIN, MAX_LEVEL, LATE = "telegram", 4, 300
HELP = ("I'm connected, Chief. Just write to me.\n\n/new starts a new chat\n/cancel stops the current job\n"
        "/stop puts me to sleep (waking me needs the computer)\n/yes or /no answers when I ask before doing something")


class TelegramBot:
    def __init__(self) -> None:
        self.pairing = Pairing()
        self.conversation_id: str | None = None
        self.approval: str | None = None
        self.error: str | None = None
        self._token = ""
        self._tasks: list[asyncio.Task] = []
        self._jobs: set[asyncio.Task] = set()

    def status(self) -> dict:
        saved = get_pref("telegram") or {}
        return {"username": saved.get("username"), "paired": bool(saved.get("chat")), "running": bool(self._tasks), "error": self.error}

    async def call(self, method: str, wait: float = 20, **data):
        try:
            async with httpx.AsyncClient(timeout=wait) as client:
                reply = (await client.post(f"https://api.telegram.org/bot{self._token}/{method}", json=data)).json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ConnectionError(f"Telegram could not be reached. This network may be blocking it; try your phone's hotspot ({type(exc).__name__})") from None  # the original names the token
        if not reply.get("ok"):
            raise ValueError("Telegram does not accept that token" if reply.get("error_code") in {401, 404}
                             else f"Telegram: {str(reply.get('description'))[:200]}")
        return reply["result"]

    async def connect(self, token: str) -> dict:
        token = token.strip()
        if not re.fullmatch(r"\d{6,12}:[\w-]{30,60}", token):
            raise ValueError("That is not a bot token. It looks like 123456789:ABC... and comes from @BotFather")
        await self.stop()
        self._token = token
        me = await self.call("getMe")
        secrets.set_key("telegram", token)
        set_pref("telegram", {"username": me["username"], "chat": None})
        audit.record("telegram.connected", username=me["username"])
        await self.start()
        return self.status()

    async def disconnect(self) -> None:
        await self.stop()
        secrets.delete_key("telegram")
        set_pref("telegram", None)
        audit.record("telegram.disconnected")

    async def start(self) -> None:
        if self._tasks or not get_pref("telegram"):
            return
        self._token = self._token or await asyncio.to_thread(secrets.get_key, "telegram") or ""
        if self._token:
            self._tasks = [asyncio.create_task(self._poll()), asyncio.create_task(self._watch_approvals())]

    async def stop(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._token, self.approval, self.conversation_id = "", None, None

    async def send(self, text: str) -> None:
        chat = (get_pref("telegram") or {}).get("chat")
        for start in range(0, len(text) if chat else 0, 4000):
            await self.call("sendMessage", chat_id=chat, text=text[start:start + 4000])

    async def _poll(self) -> None:
        offset, pause = 0, 2
        while True:
            try:
                for update in await self.call("getUpdates", wait=45, offset=offset, timeout=30, allowed_updates=["message"]):
                    offset = update["update_id"] + 1
                    if message := update.get("message"):
                        try:
                            await self.handle(message)
                        except (ConnectionError, ValueError) as exc:
                            log.warning("telegram message: %s", exc)
                self.error, pause = None, 2
            except (ConnectionError, ValueError) as exc:
                self.error = str(exc)
                await asyncio.sleep(pause)
                pause = min(pause * 2, 60)

    async def handle(self, message: dict) -> None:
        saved, text = get_pref("telegram") or {}, (message.get("text") or "").strip()
        sender = (message.get("from") or {}).get("id")
        if message.get("chat", {}).get("type") != "private" or not sender:
            return
        if text.startswith("/start"):
            code = text.removeprefix("/start").strip()
            if code and self.pairing.redeem(code):
                set_pref("telegram", {**saved, "chat": sender})
                audit.record("telegram.paired", ORIGIN, user=sender)
                bus.publish("notice", text="Your Telegram is now connected to me, Chief.")
                await self.send(HELP)
                return
        if sender != saved.get("chat"):
            return  # strangers get no answer at all
        if time.time() - message.get("date", 0) > LATE:
            return  # sent while the computer was off: acting on it now could surprise
        await self._command(text)

    async def _command(self, text: str) -> None:
        from app.agents import orchestrator
        from app.core import power
        word = text.lower()
        if not text:
            await self.send("I can only read text here, Chief.")
        elif word in {"/start", "/help"}:
            await self.send(HELP)
        elif word == "/new":
            self.conversation_id = None
            await self.send("New chat started, Chief.")
        elif word == "/cancel":
            stopped = self.conversation_id and orchestrator.cancel(self.conversation_id)
            await self.send("Cancelled." if stopped else "Nothing is running, Chief.")
        elif word == "/stop":
            await power.sleep(ORIGIN)
            await self.send("Stopped everything and went to sleep. Press Resume on the computer to wake me.")
        elif word in {"/yes", "/no", "yes", "no"} and self.approval:
            waiting, self.approval = self.approval, None
            try:
                gateway.decide(waiting, word.endswith("yes"), ORIGIN, MAX_LEVEL)
            except Denied as exc:
                await self.send(str(exc))
        elif gateway.stopped:
            await self.send("I'm asleep, Chief. Press Resume on the computer to wake me.")
        elif self.conversation_id in orchestrator.active:
            await self.send("Still working on your last message. /cancel stops it.")
        else:
            if not self.conversation_id:
                with db() as s:
                    row = Conversation(title="Telegram")
                    s.add(row)
                self.conversation_id = row.id
            job = asyncio.create_task(self._answer(self.conversation_id, text))
            self._jobs.add(job)
            job.add_done_callback(self._jobs.discard)
            await asyncio.sleep(0)

    async def _answer(self, conversation_id: str, text: str) -> None:
        from app.agents import orchestrator
        audit.record("telegram.chat", ORIGIN)
        try:
            chat = (get_pref("telegram") or {}).get("chat")
            await self.call("sendChatAction", chat_id=chat, action="typing")
            await self.send(await orchestrator.chat(conversation_id, text, ctx=Context(origin=ORIGIN, max_level=MAX_LEVEL)))
        except (ConnectionError, ValueError) as exc:
            log.warning("telegram answer: %s", exc)

    async def _watch_approvals(self) -> None:
        with bus.subscribe() as events:
            while True:
                event = await events.get()
                if event["type"] == "approval_resolved" and event["id"] == self.approval:
                    self.approval = None
                if event["type"] != "approval" or event["approval"]["origin"] != ORIGIN:
                    continue
                row: dict = event["approval"]
                details = "\n".join(x for x in (row["action"], *row["commands"], *row["files"], row["preview"]) if x)
                try:
                    if len(details) > 3500:  # never approve what could not be shown in full
                        await self.send(f"I need your OK for: {row['action'][:300]}\nIt is too long to show here, so please approve it on the computer.")
                    else:
                        self.approval = row["id"]
                        await self.send(f"May I do this, Chief?\n\n{details}\n\nReply /yes or /no")
                except (ConnectionError, ValueError) as exc:
                    log.warning("telegram approval: %s", exc)


bot = TelegramBot()
