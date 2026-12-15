"""What the cat says the first time it is woken after a launch."""
import random
from datetime import datetime

OFFERS = ("What are we creating today?", "What do you need?", "Where shall we start?")


def compose(hour: int | None = None) -> str:
    hour = datetime.now().astimezone().hour if hour is None else hour
    part = "morning" if 4 <= hour < 12 else "afternoon" if 12 <= hour < 17 else "evening"
    return f"Good {part}. CY3ER CAT is online. {random.choice(OFFERS)}"
