"""WhatsApp, Telegram and Instagram chats, opened with the message already written. Chief presses Send.

These services have no official way for an app to send from a personal account, and unofficial ones get accounts banned.
"""
import asyncio
import re
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from app.computer.adapters import adapter
from app.security.gateway import Assessment, Tool, gateway
from app.security.secrets import contains_secret


class ChatArgs(BaseModel):
    app: Literal["whatsapp", "telegram", "instagram"]
    to: str = Field("", max_length=60, description="WhatsApp: phone number with country code, or empty to let Chief pick the person. "
                    "Telegram and Instagram: username")
    text: str = Field("", max_length=3000, description="The message to prepare. Instagram cannot be filled in, so show Chief the text there")


def link(args: ChatArgs) -> str:
    text = quote(args.text, safe="")
    if args.app == "whatsapp":
        digits = re.sub(r"[\s()+.-]", "", args.to)
        if digits and not re.fullmatch(r"[1-9]\d{7,14}", digits):
            raise PermissionError("WhatsApp needs a phone number with country code, such as +91 98765 43210. Look it up in memory or ask "
                                  "Chief, or leave it empty so Chief can pick the person")
        if digits and len(digits) == 10:
            raise PermissionError("The country code is missing. For India it is +91")
        return f"whatsapp://send?text={text}" + (f"&phone={digits}" if digits else "")
    name = args.to.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_.]{2,40}", name):
        raise PermissionError(f"Give the person's {args.app.title()} username")
    return f"tg://resolve?domain={name}" + (f"&text={text}" if text else "") if args.app == "telegram" else f"https://ig.me/m/{name}"


def _assess(args: ChatArgs, _ctx) -> Assessment:
    if contains_secret(args.text):
        raise PermissionError("The message appears to contain a password or key")
    link(args)
    return Assessment(2, f"Open {args.app.title()}{' for ' + args.to if args.to else ''} with a prepared message", args.app)


async def _run(args: ChatArgs, _ctx) -> str:
    await asyncio.to_thread(adapter.open_url, link(args), None)
    if args.app == "instagram":
        return "Opened the Instagram chat. The text could not be filled in: give it to Chief to paste. Nothing has been sent"
    return "Opened with the message written. Nothing has been sent: Chief must press Send"


def register() -> None:
    gateway.register(Tool("open_chat", "Open a WhatsApp, Telegram or Instagram chat with a message prepared. It never sends by itself",
                          ChatArgs, _assess, _run, 30))
