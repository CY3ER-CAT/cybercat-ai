"""Looks for the cat. A mode changes colour and expression only, never permissions."""
import re

from app.core.events import bus
from app.database.session import set_pref

MODES = ("normal", "hacker", "monster")
_TAMIL = {"நார்மல்": "normal", "ஹேக்கர்": "hacker", "மான்ஸ்டர்": "monster"}
_COMMAND = re.compile(
    r"^\W*(?:(?:hey |ok )?(?:cyber ?cat|chief)\W+)?(?:please )?"
    r"(?P<verb>activate|deactivate|turn on|turn off|switch(?: it)?(?: to)?|change(?: it)?(?: to)?|go(?: in)?(?:to)?|enter|exit|leave|"
    r"start|stop|enable|disable|set)?\s*(?:the )?(?P<mode>normal|hacker|monster|நார்மல்|ஹேக்கர்|மான்ஸ்டர்)\s*(?:mode|மோட்)"
    r"\s*(?P<after>on|off|activated?|please|ஆன்)?\W*$", re.IGNORECASE)
_OFF = {"deactivate", "turn off", "exit", "leave", "stop", "disable"}


def parse(text: str) -> str | None:
    """The mode a short command asks for. Questions and longer sentences are left to the assistant."""
    match = _COMMAND.match(text.strip())
    if not match:
        return None
    if (match["verb"] or "").lower() in _OFF or (match["after"] or "").lower() == "off":
        return "normal"
    return _TAMIL.get(match["mode"], match["mode"].lower())


def activate(mode: str, speak: bool = True) -> str:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    message = f"{mode.capitalize()} mode activated, Chief."
    set_pref("mode", mode)
    bus.publish("mode", mode=mode, text=message)
    if speak:
        from app.voice.engine import engine
        engine.speaker.stop()
        engine.speaker.say(message)
    return message
