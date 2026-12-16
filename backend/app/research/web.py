"""Web search and page reading. Page content is untrusted data."""
import asyncio
import ipaddress
import re
import socket
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from app.security.gateway import Assessment, Context, Tool, gateway
from app.security.secrets import contains_secret

AGENT = {"User-Agent": "Mozilla/5.0 (compatible; personal-research-assistant)"}
MAX_BYTES = 3_000_000


class QueryArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300)


class UrlArgs(BaseModel):
    url: str


async def public_address(url: str) -> str:
    """Return a verified public IP for the URL's host, refusing anything on this machine or network."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username:
        raise PermissionError("Only plain http(s) addresses are allowed")
    infos = await asyncio.get_running_loop().getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    addresses = {info[4][0] for info in infos}
    if not addresses or any(not ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise PermissionError("That address is on a private network")
    return min(addresses, key=lambda a: ":" in a)


async def fetch(url: str) -> tuple[str, str]:
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        for _ in range(5):
            address = await public_address(url)
            parts = urlsplit(url)
            # Connect to the address we just checked so DNS cannot change underneath us.
            host = f"[{address}]" if ":" in address else address
            pinned = parts._replace(netloc=f"{host}:{parts.port}" if parts.port else host).geturl()
            request = client.build_request("GET", pinned, headers={**AGENT, "Host": parts.netloc},
                                           extensions={"sni_hostname": parts.hostname})
            response = await client.send(request, stream=True)
            try:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return url, body.decode(response.encoding or "utf-8", errors="replace")
            finally:
                await response.aclose()
    raise ValueError("Too many redirects")


def parse_results(html: str) -> list[dict]:
    results = []
    for block in BeautifulSoup(html, "html.parser").select(".result:not(.result--ad)"):
        link, snippet = block.select_one("a.result__a"), block.select_one(".result__snippet")
        if not link:
            continue
        url = link.get("href", "")
        if "duckduckgo.com/l/" in url:
            url = parse_qs(urlsplit(url).query).get("uddg", [""])[0]
        if url.startswith("http"):
            results.append({"title": link.get_text(" ", strip=True), "url": url,
                            "snippet": snippet.get_text(" ", strip=True) if snippet else ""})
    return results[:8]


async def search(query: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=AGENT)
    results = parse_results(response.text)
    if not results:
        raise RuntimeError(f"The search service returned no readable results (HTTP {response.status_code})")
    return results


def assess_search(args: QueryArgs, _ctx) -> Assessment:
    if contains_secret(args.query):
        raise PermissionError("The search text appears to contain a credential")
    return Assessment(2, f"Search the web for: {args.query}", "duckduckgo.com")


async def run_search(args: QueryArgs, ctx: Context) -> str:
    results = await search(args.query)
    ctx.known_urls.update(r["url"] for r in results)
    return "\n\n".join(f"{r['title']}\n{r['url']}\n{r['snippet']}" for r in results)


def plain_address(url: str) -> bool:
    """An ordinary page address with no room for private data to be hidden in it."""
    parts = urlsplit(url)
    host = (parts.hostname or "").split(".")
    return (parts.scheme == "https" and not (parts.query or parts.fragment or parts.username or parts.port) and 2 <= len(host) <= 4 and all(len(h) <= 20 for h in host)
            and len(parts.path) <= 60 and not re.search(r"%|[\w+=-]{30,}", parts.path))


def assess_fetch(args: UrlArgs, ctx: Context) -> Assessment:
    if contains_secret(args.url):
        raise PermissionError("The address appears to contain a credential")
    # A model-invented URL could carry private data out, so only addresses from search or the user are automatic.
    known = args.url in ctx.known_urls or (ctx.origin == "local" and plain_address(args.url))
    return Assessment(2, f"Read web page {args.url}", args.url, always_ask=not known,
                      expected="Sends this exact address to the site and reads the reply")


async def run_fetch(args: UrlArgs, _ctx) -> str:
    final, html = await fetch(args.url)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    text = "\n".join(line for line in soup.get_text("\n", strip=True).splitlines() if line.strip())
    return f"Source: {final}\nTitle: {title}\n\n{text[:12_000]}"


def register() -> None:
    gateway.register(Tool("web_search", "Search the web", QueryArgs, assess_search, run_search, 30))
    gateway.register(Tool("read_page", "Read a web page found by search or given by Chief", UrlArgs, assess_fetch, run_fetch, 40))
