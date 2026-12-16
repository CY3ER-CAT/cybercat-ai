"""What the cat says when the app is opened."""
import random
from datetime import datetime

OFFERS = ("What are we creating today?", "What do you need?", "Where shall we start?")


def compose(now: datetime | None = None) -> str:
    now = now or datetime.now().astimezone()
    hour = now.hour
    part = "morning" if 4 <= hour < 12 else "afternoon" if 12 <= hour < 17 else "evening"
    clock = f"{hour % 12 or 12}:{now:%M} {'AM' if hour < 12 else 'PM'}"
    return f"Good {part}, Chief. It's {clock} on {now:%A}, {now.day} {now:%B}. CY3ER CAT is online. {random.choice(OFFERS)}"
