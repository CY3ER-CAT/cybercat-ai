"""Opening websites in Chief's browser, and recognising simple requests for it without asking a model."""
import asyncio
import logging
import re
from urllib.parse import quote_plus, urlsplit

from pydantic import BaseModel, Field

from app.computer.adapters import adapter
from app.research.web import plain_address
from app.security.gateway import Assessment, Context, Tool, gateway
from app.security.secrets import contains_secret

log = logging.getLogger(__name__)
SITES = {
    "youtube": "https://www.youtube.com/", "google": "https://www.google.com/", "gmail": "https://mail.google.com/",
    "google maps": "https://www.google.com/maps", "google drive": "https://drive.google.com/", "github": "https://github.com/",
    "instagram": "https://www.instagram.com/", "facebook": "https://www.facebook.com/", "twitter": "https://x.com/",
    "linkedin": "https://www.linkedin.com/", "reddit": "https://www.reddit.com/", "netflix": "https://www.netflix.com/",
    "amazon": "https://www.amazon.in/", "wikipedia": "https://www.wikipedia.org/", "whatsapp web": "https://web.whatsapp.com/",
}
SEARCH = {
    "youtube": "https://www.youtube.com/results?search_query=", "google": "https://www.google.com/search?q=",
    "amazon": "https://www.amazon.in/s?k=", "github": "https://github.com/search?q=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
}
BROWSERS = {"brave": "Brave Browser", "chrome": "Google Chrome", "safari": "Safari", "firefox": "Firefox", "edge": "Microsoft Edge"}

_START = r"^\W*(?:(?:hey|ok(?:ay)?|please|chief|bro|sir|cyber ?cat|can you|could you|just|now|i (?:told|asked|want)(?: you)?(?: to| two| too)?)\W+)*"
_END = r"(?:\W+(?:please|sir|bro|chief|now|fast|quickly|for me))*\W*$"
_IN = r"(?:\s+(?:in|on|and|using|with)\s+(?:the\s+|my\s+)?(?P<browser>brave|brav|brab|chrome|safari|firefox|edge)(?:\s+browser)?)?"
_NAMES = "|".join(sorted(map(re.escape, SITES), key=len, reverse=True)).replace("youtube", "you ?tube")
_FIND = "|".join(SEARCH).replace("youtube", "you ?tube")
_GO = r"(?:open(?: up)?|launch|go to|start|visit)"
_FIRST = r"(?:(?:open|launch)\s+(?P<first>brave|chrome|safari|firefox|edge)(?:\s+browser)?\s+and\s+)?"
_OPEN = re.compile(rf"{_START}{_FIRST}{_GO}\s+(?:the\s+)?(?:(?P<site>{_NAMES})(?:\.com)?|(?P<domain>(?:https://)?(?:[a-z0-9-]+\.)+"
                   rf"(?:com|org|net|in|io|dev|ai|co|edu|gov|app)))(?:\s+(?:website|site|page))?{_IN}{_END}", re.IGNORECASE)
_SEARCHES = [re.compile(_START + middle + _IN + _END, re.IGNORECASE) for middle in (
    rf"{_GO}\s+(?P<site>{_FIND})\s+and\s+(?:search(?: for)?|find|play|look for)\s+(?P<query>.+?)",
    rf"search\s+(?P<site>{_FIND})\s+for\s+(?P<query>.+?)",
    rf"(?:search(?: for)?|find|play|look for)\s+(?P<query>.+?)\s+on\s+(?P<site>{_FIND})")]


def parse(text: str) -> tuple[str, str | None, str] | None:
    """(address, browser, what it is) for a plain "open YouTube in Brave"; anything longer is left to the assistant."""
    for pattern in _SEARCHES:
        if match := pattern.match(text):
            if re.search(r"\b(and|then)\b", match["query"], re.IGNORECASE) and not re.match(r"(?i).*\bplay\b", text):
                return None  # more than one request
            site = match["site"].lower().replace("you tube", "youtube")
            return SEARCH[site] + quote_plus(match["query"]), _browser(match["browser"]), f"{match['query']} on {_title(site)}"
    if match := _OPEN.match(text):
        browser = _browser(match["browser"] or match["first"])
        if match["site"]:
            site = match["site"].lower().replace("you tube", "youtube")
            return SITES[site], browser, _title(site)
        domain = match["domain"].lower().removeprefix("https://")
        return f"https://{domain}/", browser, domain
    return None


def _browser(name: str | None) -> str | None:
    return {"brav": "brave", "brab": "brave"}.get(name.lower(), name.lower()) if name else None


def _title(site: str) -> str:
    return {"youtube": "YouTube", "github": "GitHub", "linkedin": "LinkedIn", "whatsapp web": "WhatsApp Web"}.get(site, site.title())


class SiteArgs(BaseModel):
    url: str = Field(max_length=2000, description="Full address, such as https://www.youtube.com/results?search_query=lofi+music")
    browser: str | None = Field(None, description=f"Only if Chief named one: {', '.join(BROWSERS)}")


def _assess(args: SiteArgs, ctx: Context) -> Assessment:
    parts = urlsplit(args.url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or re.search(r"[\s\"'<>\\]", args.url):
        raise PermissionError("Only plain web addresses can be opened")
    if contains_secret(args.url):
        raise PermissionError("The address appears to contain a credential")
    if args.browser and args.browser.lower() not in BROWSERS:
        raise PermissionError(f"Unknown browser. Use one of: {', '.join(BROWSERS)}")
    # As with reading pages, an address the model made up could carry private data out, so it is confirmed first.
    known = args.url in ctx.known_urls or args.url.rstrip("/") in {u.rstrip("/") for u in SITES.values()} \
        or args.url.startswith(tuple(SEARCH.values())) or (ctx.origin == "local" and plain_address(args.url))
    return Assessment(2, f"Open {args.url}" + (f" in {args.browser.title()}" if args.browser else ""), args.url, always_ask=not known)


async def _run(args: SiteArgs, _ctx) -> str:
    await asyncio.to_thread(adapter.open_url, args.url, BROWSERS[args.browser.lower()] if args.browser else None)
    return "Opened in the browser"


async def open_directly(text: str, ctx: Context) -> str | None:
    """Carry out a plain request at once. None means it was not one."""
    found = parse(text)
    if not found:
        return None
    url, browser, label = found
    if url.startswith(SEARCH["youtube"]) and re.search(r"\bplay\b", text, re.IGNORECASE) and not gateway.stopped:
        from app.computer import everyday  # imported late, as only this needs it
        try:
            query = label.removesuffix(" on YouTube")
            return f"Playing {await everyday.play(query, BROWSERS[browser] if browser else None)}, Chief."
        except Exception:
            log.info("no direct video; showing the results instead")
    ctx.known_urls.add(url)  # Chief's own words, not the model's
    ctx.reason = text[:1000]
    try:
        await gateway.execute("open_website", {"url": url, "browser": browser}, ctx)
    except Exception as exc:
        return f"I couldn't open {label}, Chief. {exc}"
    where = f" in {browser.title()}" if browser else ""
    return f"Here are the results for {label}{where}, Chief." if "?" in url else f"Opened {label}{where}, Chief."


def register() -> None:
    gateway.register(Tool("open_website", "Open a website, or a search on it, in Chief's browser. No permission or window reading is needed",
                          SiteArgs, _assess, _run, 30))
