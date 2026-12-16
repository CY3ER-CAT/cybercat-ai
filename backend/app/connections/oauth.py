"""Sign-in by browser for remote MCP servers: OAuth 2.1 with discovery, client registration and PKCE.

The service's own page asks Chief for permission. This app sees only the resulting token, never a password.
"""
import asyncio
import base64
import contextlib
import hashlib
import hmac
import html
import re
import secrets as random
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

CLIENT = "CY3ER CAT"
WAIT = 300
PAGE = """<!doctype html><meta charset="utf-8"><title>CY3ER CAT</title><body style="background:#05080f;color:#dcebf7;font:18px system-ui;
display:grid;place-items:center;height:90vh;text-align:center"><div><h1>{title}</h1><p>{text}</p></div>"""


def _https(url: str) -> str:
    parts = urlsplit(url or "")
    if parts.scheme != "https" or not parts.hostname or parts.username:
        raise ValueError("The service gave an unsafe sign-in address")
    return url


async def _json(client: httpx.AsyncClient, url: str) -> dict | None:
    with contextlib.suppress(httpx.HTTPError, ValueError):
        reply = await client.get(_https(url))
        if reply.status_code == 200 and isinstance(reply.json(), dict):
            return reply.json()
    return None


async def discover(client: httpx.AsyncClient, url: str, challenge: str) -> dict:
    """Find the service's sign-in endpoints from the challenge its server sent."""
    parts = urlsplit(url)
    root, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    given = re.search(r'resource_metadata="?([^",\s]+)', challenge)
    resource: dict = {}
    for place in ([given[1]] if given else []) + [f"{root}/.well-known/oauth-protected-resource{path}", f"{root}/.well-known/oauth-protected-resource"]:
        if found := await _json(client, place):
            resource = found
            break
    for server in resource.get("authorization_servers") or [root]:
        where = urlsplit(_https(server))
        base, tail = f"https://{where.netloc}", where.path.rstrip("/")
        for place in (f"{base}/.well-known/oauth-authorization-server{tail}", f"{base}{tail}/.well-known/oauth-authorization-server",
                      f"{base}/.well-known/openid-configuration{tail}", f"{base}{tail}/.well-known/openid-configuration"):
            meta = await _json(client, place)
            if meta and meta.get("authorization_endpoint") and meta.get("token_endpoint"):
                asked = re.search(r'scope="([^"]+)"', challenge)
                scopes = asked[1].split() if asked else list(resource.get("scopes_supported") or [])
                if "offline_access" in (meta.get("scopes_supported") or []) and "offline_access" not in scopes and scopes:
                    scopes.append("offline_access")  # otherwise Chief would have to sign in again every hour
                return {"authorize": _https(meta["authorization_endpoint"]), "token": _https(meta["token_endpoint"]),
                        "register": meta.get("registration_endpoint"), "revoke": meta.get("revocation_endpoint"),
                        "issuer": meta.get("issuer"), "resource": resource.get("resource") or url, "scope": " ".join(scopes)}
    raise ValueError("This service's sign-in page could not be found")


async def register(client: httpx.AsyncClient, found: dict, redirect: str, name: str = CLIENT) -> dict:
    if not found["register"]:
        raise ValueError("This service does not let new apps sign in")
    body = {"client_name": name, "redirect_uris": [redirect], "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none"}
    if found["scope"]:
        body["scope"] = found["scope"]
    reply = await client.post(_https(found["register"]), json=body)
    if reply.status_code not in {200, 201}:
        raise ValueError(f"The service did not accept this app ({reply.status_code}): {reply.text[:200]}")
    data = reply.json()
    return {"id": data["client_id"], "secret": data.get("client_secret"), "method": data.get("token_endpoint_auth_method", "none")}


async def token(client: httpx.AsyncClient, login: dict, **form) -> dict:
    """Exchange a code or refresh token, and return the login with its new tokens."""
    app, headers = login["client"], {"Accept": "application/json"}
    form = {**form, "client_id": app["id"], "resource": login["resource"]}
    if app["secret"] and app["method"] == "client_secret_basic":
        headers["Authorization"] = "Basic " + base64.b64encode(f"{app['id']}:{app['secret']}".encode()).decode()
    elif app["secret"]:
        form["client_secret"] = app["secret"]
    reply = await client.post(_https(login["token"]), data=form, headers=headers)
    if reply.status_code != 200:
        raise PermissionError("The service did not accept the sign-in. Connect it again")
    data = reply.json()
    return {**login, "access": data["access_token"], "refresh": data.get("refresh_token") or login.get("refresh"),
            "expires": time.time() + float(data.get("expires_in") or 3600 * 24 * 365)}


class Callback:
    """A one-use page on this computer that the browser returns to."""

    def __init__(self, state: str, issuer: str | None) -> None:
        self.state, self.issuer = state, issuer
        self.answer: asyncio.Future = asyncio.get_running_loop().create_future()
        self.server: asyncio.Server | None = None

    async def open(self) -> str:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        return f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/callback"

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        title, text, status = "Not found", "", "404 Not Found"
        with contextlib.suppress(Exception):
            line = (await asyncio.wait_for(reader.readline(), 10)).decode(errors="replace").split(" ")
            target = urlsplit(line[1])
            if line[0] == "GET" and target.path == "/callback":
                query = {k: v[0] for k, v in parse_qs(target.query).items()}
                if not hmac.compare_digest(query.get("state", "").encode(), self.state.encode()):
                    title, status = "This sign-in is not the one I started", "400 Bad Request"
                elif query.get("iss") and self.issuer and query["iss"].rstrip("/") != self.issuer.rstrip("/"):
                    title, status = "The answer came from another service", "400 Bad Request"
                else:
                    status = "200 OK"
                    title, text = ("Connected, Chief", "You can close this tab.") if query.get("code") else ("Not connected", query.get("error_description") or query.get("error", ""))
                    if not self.answer.done():
                        self.answer.set_result(query.get("code"))
        with contextlib.suppress(Exception):
            page = PAGE.format(title=html.escape(title), text=html.escape(text)).encode()
            writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(page)}\r\nConnection: close\r\n\r\n".encode() + page)
            await writer.drain()
            writer.close()

    async def wait(self) -> str:
        code = await asyncio.wait_for(asyncio.shield(self.answer), WAIT)
        if not code:
            raise PermissionError("Access was not allowed on the page")
        return code

    async def close(self) -> None:
        if self.server:
            await asyncio.sleep(0.2)  # let the last page reach the browser
            self.server.close()


async def sign_in(url: str, challenge: str, open_page, name: str = CLIENT) -> dict:
    verifier, state = random.token_urlsafe(48), random.token_urlsafe(24)
    async with httpx.AsyncClient(timeout=25) as client:
        found = await discover(client, url, challenge)
        callback = Callback(state, found["issuer"])
        redirect = await callback.open()
        try:
            app = await register(client, found, redirect, name)
            asked = {"response_type": "code", "client_id": app["id"], "redirect_uri": redirect, "state": state, "resource": found["resource"],
                     "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
                     "code_challenge_method": "S256", **({"scope": found["scope"]} if found["scope"] else {})}
            await open_page(found["authorize"] + ("&" if "?" in found["authorize"] else "?") + urlencode(asked))
            code = await callback.wait()
            login = {"client": app, "token": found["token"], "revoke": found["revoke"], "resource": found["resource"]}
            return await token(client, login, grant_type="authorization_code", code=code, redirect_uri=redirect, code_verifier=verifier)
        finally:
            await callback.close()


async def refresh(login: dict) -> dict:
    if not login.get("refresh"):
        raise PermissionError("The sign-in has expired. Connect it again")
    async with httpx.AsyncClient(timeout=25) as client:
        return await token(client, login, grant_type="refresh_token", refresh_token=login["refresh"])


async def revoke(login: dict) -> None:
    if login.get("revoke"):
        with contextlib.suppress(httpx.HTTPError, ValueError):
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(_https(login["revoke"]), data={"token": login.get("refresh") or login["access"], "client_id": login["client"]["id"]})
