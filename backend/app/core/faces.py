"""The assistant chooses its own expression with a tag such as <face:sad>. Tags steer the cat and are never shown or spoken."""
import re

MOODS = ("neutral", "happy", "laugh", "love", "curious", "thinking", "focused", "surprised", "sad", "worried", "angry")
_TAG = re.compile(r"<\s*/?\s*face\s*:?\s*(\w*)\s*/?>\s?", re.IGNORECASE)
_STARTS = "<face:"
GUIDE = """You have a real animated 3D cat face on screen, and it shows what you feel. Begin every reply with one tag for the face that suits the
situation, and add another later only where the feeling truly changes, such as at a joke's punchline. The tags are <face:neutral>, <face:happy>,
<face:laugh>, <face:love>, <face:curious>, <face:thinking>, <face:focused>, <face:surprised>, <face:sad>, <face:worried>, <face:angry>.
Choose as a thoughtful person would. neutral: ordinary answers, facts, and routine things done; this is most replies. happy: a greeting, praise, or news
that is really good for Chief. laugh: only the funny moment. love: thanks or affection. curious: you need an answer from Chief. sad: you failed, or Chief
has bad news or feels low. worried: a risk or warning. focused: serious work or study. surprised: something unexpected. angry: only if Chief asks to
see it, or about a scam or injustice, never at Chief. If Chief asks for a face, show it with its tag and say one short line; do not draw one with symbols.
Your whole body of light turns red when angry, and the
screen changes your colour by itself when Chief names one, so just agree in one short line; never say you cannot. Never mention the tags."""


def split(text: str) -> tuple[str | None, str]:
    """(the last expression asked for, the text without tags)"""
    found = [m.lower() for m in _TAG.findall(text) if m.lower() in MOODS]
    return (found[-1] if found else None), _TAG.sub("", text)


def clean(text: str) -> str:
    return split(text)[1]


class Stream:
    """Removes tags from text that arrives in pieces, holding back a piece that may be the start of a tag."""

    def __init__(self) -> None:
        self.held = ""

    def feed(self, chunk: str) -> tuple[str | None, str]:
        text = self.held + chunk
        at = text.rfind("<")
        tail = text[at:] if at >= 0 else ""
        partial = tail and ">" not in tail and (_STARTS.startswith(tail.lower()) or (tail.lower().startswith(_STARTS) and len(tail) < 20))
        self.held = tail if partial else ""
        return split(text[:at] if partial else text)
