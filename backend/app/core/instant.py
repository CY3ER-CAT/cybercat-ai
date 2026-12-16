"""Commands that are complete as they stand and harmless, so they can start during Chief's pause instead of after it."""
import re

from app.computer import apps, everyday, settings, sites
from app.connections import notion
from app.core import brain

_OPEN_ENDED = re.compile(r"\b(and|then|that|called|named|to|the|a|in|on|with|for|type|write|send)\W*$", re.IGNORECASE)


def ready(text: str) -> bool:
    if not text or _OPEN_ENDED.search(text):
        return False  # the sentence is clearly going on
    page = notion.parse(text)
    return bool((page and not page["text"]) or sites.parse(text) or apps.find(text) or settings.parse(text) or brain.parse(text)
                or ((found := everyday.parse(text)) and found[0] != "news"))
