"""Chats in the WhatsApp Mac app, by name, through the macOS accessibility API.

It opens the chat Chief names and writes the message. Sending is confirmed first, and only in a chat whose name matches exactly.
"""
import asyncio
import difflib
import re
import subprocess
import time
from collections.abc import Iterator

from pydantic import BaseModel, Field

from app.computer.adapters import adapter, with_access
from app.core.config import IS_MAC
from app.security.gateway import Assessment, Context, Tool, gateway
from app.security.secrets import contains_secret

APP = "net.whatsapp.WhatsApp"
SEARCH, CLEAR, HEADER, COMPOSER = "TokenizedSearchBar_TextView", "TokenizedSearchBar_DeleteButton", "NavigationBar_HeaderViewButton", "ChatBar_ComposerTextView"


class WhatsAppArgs(BaseModel):
    chat: str = Field(min_length=1, max_length=80, description="Name of the person or group as Chief said it")
    text: str = Field("", max_length=3000, description="Message to write. Empty only opens the chat")
    send: bool = Field(False, description="True if Chief asked to send it, not only to type it")

MYSELF = {"me", "myself", "my self", "you", "my own chat", "my chat", "my number", "self"}  # WhatsApp marks this chat with (You)


def is_me(name: str) -> bool:
    return plain(name) in MYSELF


def plain(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", name.lower()).split())


class Window:
    def __init__(self) -> None:
        import ApplicationServices as AS
        from AppKit import NSWorkspace
        self.api = AS
        if not AS.AXIsProcessTrusted():
            adapter.request_permissions()
            adapter.open_url("x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility", None)
            raise PermissionError("macOS must allow me to control WhatsApp: switch on CY3ER CAT in System Settings > Privacy & Security > Accessibility, "
                                  "then ask again")
        if subprocess.run(["/usr/bin/open", "-b", APP], capture_output=True, timeout=20).returncode:
            raise ValueError("The WhatsApp app is not installed")
        running = self.wait(lambda: next((a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.bundleIdentifier() == APP), None), 10)
        if not running:
            raise ValueError("WhatsApp did not open")
        self.root = AS.AXUIElementCreateApplication(running.processIdentifier())
        if not self.wait(lambda: self.find(SEARCH), 12):
            raise ValueError("WhatsApp is open but not ready. Is it signed in?")

    @staticmethod
    def wait(check, seconds: float):
        end = time.monotonic() + seconds
        while not (found := check()) and time.monotonic() < end:
            time.sleep(0.1)
        return found

    def get(self, element, name: str):
        error, value = self.api.AXUIElementCopyAttributeValue(element, name, None)
        return None if error else value

    def walk(self, element=None, depth: int = 0) -> Iterator:
        element = element or self.root
        yield element
        for child in (self.get(element, "AXChildren") or []) if depth < 40 else []:
            if self.get(child, "AXRole") != "AXMenuBar":
                yield from self.walk(child, depth + 1)

    def find(self, identifier: str):
        return next((e for e in self.walk() if self.get(e, "AXIdentifier") == identifier), None)

    def label(self, element) -> str:
        return str(self.get(element, "AXDescription") or self.get(element, "AXTitle") or "").replace("‎", "").strip()

    def press(self, element) -> None:
        self.api.AXUIElementPerformAction(element, "AXPress")

    def type(self, text: str) -> None:
        if "WhatsApp" not in adapter.front_app():
            subprocess.run(["/usr/bin/open", "-b", APP], capture_output=True, timeout=20)
        if not self.wait(lambda: "WhatsApp" in adapter.front_app(), 2):  # never type into another app
            raise ValueError("WhatsApp lost the focus, so I stopped typing")
        adapter.type_text(text)

    def rows(self) -> list[tuple[str, object]]:
        """Chats on screen. Rows have no identifier; those that do are buttons and found messages."""
        return [(label, e) for e in self.walk() if self.get(e, "AXRole") == "AXButton" and not self.get(e, "AXIdentifier") and (label := self.label(e))]

    def clear_search(self) -> None:
        if button := self.find(CLEAR):
            self.press(button)
            time.sleep(0.4)

    def open(self, name: str) -> str:
        """Open the chat and return its real name, or raise with the closest names."""
        self.clear_search()
        header = self.find(HEADER)  # an open chat is not listed as a button
        if header is not None and choose(name, [(self.label(header), header), *self.rows()])[0] is header:
            return title(self.label(header))
        row, seen = choose(name, self.rows())
        if row is None and is_me(name):  # not among the recent chats: the new chat list has it at the top
            self.press(self.find("NavigationBar_NewChatButton"))
            row = self.wait(lambda: choose(name, self.rows())[0], 2.5)
            if row is None:
                adapter.hotkey(["escape"])
                raise ValueError("I could not find your own chat. Send yourself one message in WhatsApp, then I can find it")
        if row is None:
            self.press(self.find(SEARCH))
            time.sleep(0.2)
            self.type(name)

            def result():
                nonlocal seen
                found, names = choose(name, self.rows())
                seen += names
                return found
            row = self.wait(result, 2.5)
        if row is None:
            self.clear_search()
            near = difflib.get_close_matches(plain(name), list(dict.fromkeys(plain(s) for s in seen)), 3, 0.5)
            raise ValueError(f"WhatsApp has no chat called {name}" + (f". Did you mean {' or '.join(near)}?" if near else ". Say the name as it appears in WhatsApp"))
        self.press(row)

        def opened():
            header = self.find(HEADER)
            return title(self.label(header)) if header is not None and matches(name, self.label(header)) else None
        real = self.wait(opened, 4)
        if not real:
            raise ValueError(f"I could not open the chat {name}")
        self.clear_search()
        return real

    def write(self, text: str) -> None:
        box = self.find(COMPOSER)
        if box is None:
            raise ValueError("You cannot write in this chat")
        draft = str(self.get(box, "AXValue") or "").strip()
        if draft and plain(draft) == plain(text):
            return  # already written, by an earlier try
        if draft:
            raise ValueError("That chat already has an unsent draft, so I left it alone")
        self.press(box)
        self.api.AXUIElementSetAttributeValue(box, "AXFocused", True)
        time.sleep(0.2)
        self.type(text.replace("\r", "").replace("\n", " "))  # Return would send it
        if not self.wait(lambda: plain(str(self.get(self.find(COMPOSER), "AXValue") or "")) == plain(text), 2):
            raise ValueError("The text did not arrive in the message box. Please check it")

    def send(self) -> None:
        button = self.wait(lambda: self.find("ChatBar_SendButton"), 1)
        if button is not None:
            self.press(button)
        elif "WhatsApp" in adapter.front_app():
            adapter.hotkey(["enter"])
        if not self.wait(lambda: not str(self.get(self.find(COMPOSER), "AXValue") or "").strip(), 3):
            raise ValueError("The message is written, but WhatsApp did not send it. Press Send")


def title(label: str) -> str:
    return re.split(r"[,\n]", label)[0].strip()


def matches(name: str, label: str) -> bool:
    if is_me(name):
        return "(you)" in label.lower()
    wanted, real = plain(name), plain(title(label))
    return bool(wanted) and (real == wanted or real.startswith(wanted + " ") or difflib.SequenceMatcher(None, wanted, real).ratio() >= 0.8)


def choose(name: str, rows: list[tuple[str, object]]) -> tuple[object | None, list[str]]:
    """The row for a name: exact first, then one that begins with it, then a near spelling from mishearing."""
    names = [title(label) for label, _ in rows]
    if is_me(name):
        return next((e for label, e in rows if matches(name, label)), None), names
    wanted = plain(name)
    for test in (lambda n: n == wanted, lambda n: n.startswith(wanted + " "), lambda n: difflib.SequenceMatcher(None, wanted, n).ratio() >= 0.8):
        if found := [e for n, (_, e) in zip(names, rows, strict=True) if n and test(plain(n))]:
            return found[0], names
    return None, names


def _work(args: WhatsAppArgs) -> str:
    window = Window()
    real = window.open(args.chat)
    if not args.text:
        return f"Opened the chat {real}"
    window.write(args.text)
    if not args.send:
        return f'Wrote "{args.text}" in the chat {real}. It is not sent: Chief presses Send'
    if not is_me(args.chat) and plain(real) != plain(args.chat):
        return f'Wrote "{args.text}" in the chat {real}, but did not send it, because that name is not exactly {args.chat}. Chief should check and press Send'
    window.send()
    return f'Sent "{args.text}" to {real}'


def _assess(args: WhatsAppArgs, _ctx) -> Assessment:
    if not IS_MAC:
        raise PermissionError("This works only with the WhatsApp Mac app")
    if contains_secret(args.text):
        raise PermissionError("The message appears to contain a password or key")
    if args.send and args.text and not is_me(args.chat):  # a note to Chief's own chat can do no harm
        return Assessment(4, f"Send a WhatsApp message to {args.chat}", "whatsapp", preview=args.text, always_ask=True, expected="The message is sent from your WhatsApp")
    return Assessment(2, f"Open the WhatsApp chat {args.chat}", "whatsapp")


async def _run(args: WhatsAppArgs, _ctx) -> str:
    return await asyncio.to_thread(with_access, _work, args)


_W = r"whats ?app"
_DONE = r"(?:\W+(?:please|bro|chief|now))*"  # only after the name of the app: anywhere else it could be part of the message
_START = r"^\W*(?:(?:hey|ok(?:ay)?|please|chief|bro|cyber ?cat|can you|could you|now)\W+)*"
_PATTERNS = [re.compile(_START + p + r"\W*$", re.IGNORECASE) for p in (
    (rf"(?:open|launch|go to)\s+{_W}\W+(?:(?:and|then)\W+)*(?:open|go to|find|search(?: for)?|select)\W+(?:the\W+|my\W+)?(?:chat|group|contact)?\W*(?:(?:of|with|named|called|for)\W+)?"
    r"(?P<chat>.+?)(?:\W+(?:and|then)\W+(?:and\W+|then\W+)*(?P<verb>type|write|say|send)\W+(?:a message\W+)?(?P<text>.+?))?"),
    rf"(?P<verb>send|type|write)\s+(?P<text>.+?)\s+(?:to|in)\s+(?P<chat>.+?)\s+(?:on|in|through)\s+{_W}{_DONE}",
    rf"(?:open|launch|go to)\s+{_W}\W+(?:(?:and|then)\W+)*(?P<verb>send|type|write)\s+(?P<text>.+?)\s+(?:to|in)\s+(?P<chat>.+?)",
    rf"(?P<verb>message|text|tell)\s+(?P<chat>.+?)\s+(?:on|in|through)\s+{_W}\W+(?:that\s+|saying\s+)?(?P<text>.+?)",
    rf"open\s+(?:the\s+)?(?P<chat>.+?)(?:'s)?\s+chat\s+(?:on|in)\s+{_W}{_DONE}")]


def parse(text: str) -> dict | None:
    text = re.sub(r"^\W*(?:and\W+)?(?=open the (?:chat|group)\b)", "open WhatsApp and ", text, flags=re.IGNORECASE)  # said after a pause
    for pattern in _PATTERNS:
        if match := pattern.match(text):
            found = match.groupdict()
            chat = found["chat"].strip(" .,\"'")
            if plain(chat) and plain(chat) not in {"it", "him", "her", "them", "chat"}:
                return {"chat": chat, "text": re.sub(r"^high(?: note)?$", "hi", (found.get("text") or "").strip(), flags=re.IGNORECASE),  # how "hi" is often heard
                         "send": (found.get("verb") or "").lower() in {"send", "message", "text", "tell"}}
    return None


async def open_directly(text: str, ctx: Context) -> str | None:
    if not IS_MAC or ctx.origin != "local" or not (found := parse(text)):
        return None
    ctx.reason = text[:1000]
    try:
        return (await gateway.execute("whatsapp_chat", found, ctx)).replace("Chief presses Send", "press Send, Chief").replace("Chief should check", "Check it, Chief,") + "."
    except Exception as exc:
        return f"{str(exc).rstrip('.')}, Chief."


def register() -> None:
    gateway.register(Tool("whatsapp_chat", "Open a WhatsApp chat or group by name, write a message in it, and send it if asked. Use this first for WhatsApp",
                          WhatsAppArgs, _assess, _run, 60))
