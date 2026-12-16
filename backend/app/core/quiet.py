"""Chief can turn the cat's voice off and go on working with it: it still listens and answers in text."""
import re

from app.core.events import bus
from app.database.session import get_pref, set_pref

_LEAD = r"^\W*(?:(?:hey|ok(?:ay)?|please|chief|bro|cyber ?cat|can you|could you|now|just)\W+)*"
_END = r"(?:\W+(?:please|bro|chief|now|for now|again))*\W*$"
_WHO = r"(?:yourself|(?:your|the|cat|cat's|the cat's|the cat)\s+(?:voice|sound)|the cat|cat)"
_OFF = re.compile(_LEAD + rf"(?:mute(?:\s+{_WHO})?|(?:turn|switch)\s+off\s+{_WHO}|(?:turn|switch)\s+{_WHO}\s+off|stop\s+{_WHO}|be silent|silent mode|voice off|"
                  r"(?:don'?t|do not|stop)\s+(?:talk|speak)(?:ing)? out loud|(?:answer|reply)\s+(?:only\s+)?in text(?: only)?)" + _END, re.IGNORECASE)
_ON = re.compile(_LEAD + rf"(?:un-?\s?mute(?:\s+{_WHO})?|(?:turn|switch)\s+on\s+{_WHO}|(?:turn|switch)\s+{_WHO}\s+(?:back\s+)?on|voice on|(?:you can\s+)?(?:speak|talk)(?:\s+(?:again|out loud|now))+)" + _END, re.IGNORECASE)


def on() -> bool:
    return bool(get_pref("cat_silent", False))


def parse(text: str) -> bool | None:
    """True to go quiet, False to speak again, None if it was about something else."""
    return True if _OFF.match(text) else False if _ON.match(text) else None


def switch_directly(text: str) -> str | None:
    wanted = parse(text)
    if wanted is None:
        return None
    from app.voice.engine import engine  # imported late: the voice uses this module
    set_pref("cat_silent", wanted)
    if wanted:
        engine.speaker.stop()
    bus.publish("settings")
    return "My voice is off, Chief. I'm still listening and I'll answer in text." if wanted else "My voice is back, Chief."
