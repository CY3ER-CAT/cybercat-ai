"""What the cat says when Chief opens the app."""
import random
import time
from datetime import datetime

from app.database.session import get_pref
from app.security.gateway import gateway
from app.voice.engine import engine

_last = 0.0
OFFERS = ("What are we creating today?", "What do you need?", "I'm ready when you are.", "Where shall we start?")


def compose(hour: int, stopped: bool) -> str:
    part = "morning" if 4 <= hour < 12 else "afternoon" if hour < 17 and hour >= 12 else "evening"
    if stopped:
        return f"Good {part}, Chief. I'm stopped right now. Press Resume when you need me."
    return f"Good {part}, Chief. CY3ER CAT is online. {random.choice(OFFERS)}"


def greet(quiet_for: float = 20) -> str | None:
    """Speak once per opening. Reloads and second tabs within a few seconds stay quiet."""
    global _last
    now = time.monotonic()
    if not get_pref("greeting", True) or (_last and now - _last < quiet_for) or engine.speaker.speaking:
        return None
    _last = now
    text = compose(datetime.now().astimezone().hour, gateway.stopped)
    engine.speaker.say(text.replace("CY3ER CAT", "Cyber Cat"))  # spelled the way it is spoken
    return text
