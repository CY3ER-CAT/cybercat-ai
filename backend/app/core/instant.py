"""Commands that are complete as they stand and harmless, so they can start during Chief's pause instead of after it."""
import re

from app.computer import apps, everyday, settings, sites
from app.connections import notion
from app.core import brain

_OPEN_ENDED = re.compile(r"\b(and|then|that|called|named|titled|saying|about|from|of|my|your|to|the|a|an|in|on|at|with|for|is|type|write|send|because|if|but|or|so)\W*$", re.IGNORECASE)

_GOES_ON = re.compile(r"\b(and|then|to|the|an?|my|your|of|with|called|named|titled|saying|because|if|but|or)\W*$", re.IGNORECASE)  # words no sentence ends on


def unfinished(text: str) -> bool:
    """The last word promises more, as in "send a message to", so Chief is only pausing to think."""
    return len(text.split()) > 1 and bool(_GOES_ON.search(text))


def ready(text: str) -> bool:
    if not text or _OPEN_ENDED.search(text):
        return False  # the sentence is clearly going on
    page = notion.parse(text)
    return bool((page and not page["text"]) or sites.parse(text) or apps.find(text) or settings.parse(text) or brain.parse(text)
                or ((found := everyday.parse(text)) and found[0] != "news"))
