"""Model providers behind one streaming interface.

Neutral message format: {"role": system|user|assistant|tool, "content": str,
 "tool_calls": [{"id","name","args"}], "tool_call_id": str, "name": str, "images": [base64 png]}
Each stream yields ("text", str), ("tool", {"id","name","args"}) and finally ("usage", (input, output)).
"""
import json
import uuid
from collections.abc import AsyncIterator

import httpx

from app.security.secrets import get_key, redact

TIMEOUT = httpx.Timeout(300, connect=8)


class ProviderError(RuntimeError):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(redact(message))
        self.retryable = retryable


def _parse_args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"_invalid_json": str(raw)[:500]}
    return value if isinstance(value, dict) else {"_invalid_json": str(raw)[:500]}


class Provider:
    def __init__(self, name: str, base_url: str, local: bool):
        self.name, self.base_url, self.local = name, base_url.rstrip("/"), local

    def headers(self) -> dict:
        key = get_key(self.name)
        if not key and not self.local:
            raise ProviderError(f"No API key saved for {self.name}")
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def _lines(self, path: str, body: dict) -> AsyncIterator[str]:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                async with client.stream("POST", self.base_url + path, json=body, headers=self.headers()) as response:
                    if response.status_code >= 400:
                        detail = (await response.aread()).decode(errors="replace")[:400]
                        raise ProviderError(f"{self.name} returned {response.status_code}: {detail}",
                                            response.status_code in {408, 409, 429} or response.status_code >= 500)
                    async for line in response.aiter_lines():
                        if line:
                            yield line
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.name} is unreachable: {type(exc).__name__}", True) from exc

    async def _get(self, path: str) -> dict:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(self.base_url + path, headers=self.headers())
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            raise ProviderError(f"{self.name} returned {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.name} is unreachable", True) from exc


class Ollama(Provider):
    async def models(self) -> list[dict]:
        out = []
        async with httpx.AsyncClient(timeout=10) as client:
            for item in (await self._get("/api/tags"))["models"]:
                info = (await client.post(self.base_url + "/api/show", json={"model": item["name"]})).json()
                out.append({"name": item["name"], "capabilities": info.get("capabilities", [])})
        return out

    async def stream(self, model, messages, tools, max_tokens=4096, schema=None):
        converted = []
        for m in messages:
            item = {"role": m["role"], "content": m["content"]}
            if m.get("images"):
                item["images"] = m["images"]
            if m.get("tool_calls"):
                item["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["args"]}} for c in m["tool_calls"]]
            if m["role"] == "tool":
                item["tool_name"] = m["name"]
            converted.append(item)
        body = {"model": model, "messages": converted, "stream": True, "think": False, "keep_alive": "10m",
                "options": {"num_ctx": 16384, "num_predict": max_tokens, "temperature": 0.3 if tools or schema else 0.7}}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        if schema:
            body["format"] = schema
        async for line in self._lines("/api/chat", body):
            data = json.loads(line)
            if data.get("error"):
                raise ProviderError(f"{self.name}: {data['error']}")
            message = data.get("message", {})
            if message.get("content"):
                yield "text", message["content"]
            for call in message.get("tool_calls") or []:
                fn = call["function"]
                yield "tool", {"id": uuid.uuid4().hex[:12], "name": fn["name"], "args": _parse_args(fn.get("arguments"))}
            if data.get("done"):
                yield "usage", (data.get("prompt_eval_count", 0), data.get("eval_count", 0))

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(self.base_url + "/api/embed", json={"model": model, "input": texts})
                response.raise_for_status()
                return response.json()["embeddings"]
        except httpx.HTTPError as exc:
            raise ProviderError("Embedding model unavailable", True) from exc


class OpenAICompatible(Provider):
    """OpenAI, Gemini's OpenAI endpoint, LM Studio, vLLM and similar."""

    async def models(self) -> list[dict]:
        # This API does not report capabilities, so they stay unknown until used or set by the user.
        return [{"name": m["id"].removeprefix("models/"), "capabilities": []} for m in (await self._get("/models"))["data"]]

    async def stream(self, model, messages, tools, max_tokens=4096, schema=None):
        converted = []
        for m in messages:
            item = {"role": m["role"], "content": m["content"]}
            if m.get("images"):
                item["content"] = [{"type": "text", "text": m["content"]}] + [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{i}"}} for i in m["images"]]
            if m.get("tool_calls"):
                item["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                    "name": c["name"], "arguments": json.dumps(c["args"])}} for c in m["tool_calls"]]
            if m["role"] == "tool":
                item["tool_call_id"] = m["tool_call_id"]
            converted.append(item)
        limit = "max_completion_tokens" if self.name == "openai" else "max_tokens"
        body = {"model": model, "messages": converted, "stream": True, limit: max_tokens,
                "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "result", "schema": schema}}
        calls: dict[int, dict] = {}
        usage = (0, 0)
        async for line in self._lines("/chat/completions", body):
            if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                continue
            data = json.loads(line[5:])
            if data.get("usage"):
                usage = (data["usage"].get("prompt_tokens", 0), data["usage"].get("completion_tokens", 0))
            for choice in data.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    yield "text", delta["content"]
                for part in delta.get("tool_calls") or []:
                    call = calls.setdefault(part.get("index", len(calls)), {"id": "", "name": "", "args": ""})
                    fn = part.get("function") or {}
                    call["id"] = part.get("id") or call["id"]
                    call["name"] += fn.get("name") or ""
                    call["args"] += fn.get("arguments") or ""
        for call in calls.values():
            yield "tool", {"id": call["id"] or uuid.uuid4().hex[:12], "name": call["name"], "args": _parse_args(call["args"])}
        yield "usage", usage


class Anthropic(Provider):
    def headers(self) -> dict:
        key = get_key(self.name)
        if not key:
            raise ProviderError(f"No API key saved for {self.name}")
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}

    async def models(self) -> list[dict]:
        return [{"name": m["id"], "capabilities": ["completion", "tools", "vision"]}
                for m in (await self._get("/models?limit=100"))["data"]]

    @staticmethod
    def convert(messages: list[dict]) -> tuple[str, list[dict]]:
        system, out = [], []

        def add(role, blocks):
            if out and out[-1]["role"] == role:
                out[-1]["content"] += blocks
            else:
                out.append({"role": role, "content": blocks})

        for m in messages:
            if m["role"] == "system":
                system.append(m["content"])
            elif m["role"] == "tool":
                add("user", [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"] or "(empty)"}])
            else:
                blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": i}}
                          for i in m.get("images") or []]
                if m["content"].strip():
                    blocks.append({"type": "text", "text": m["content"]})
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]}
                           for c in m.get("tool_calls") or []]
                if blocks:
                    add(m["role"], blocks)
        return "\n\n".join(system), out

    async def stream(self, model, messages, tools, max_tokens=4096, schema=None):
        system, converted = self.convert(messages)
        body = {"model": model, "system": system, "messages": converted, "max_tokens": max_tokens, "stream": True}
        if tools:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                             for t in tools]
        if schema:
            body["system"] += "\n\nReply with only JSON matching this schema:\n" + json.dumps(schema)
        call, tokens_in, tokens_out = None, 0, 0
        async for line in self._lines("/messages", body):
            if not line.startswith("data:"):
                continue
            data = json.loads(line[5:])
            kind = data["type"]
            if kind == "error":
                raise ProviderError(f"{self.name}: {data['error'].get('message')}", True)
            if kind == "message_start":
                tokens_in = data["message"]["usage"].get("input_tokens", 0)
            elif kind == "content_block_start" and data["content_block"]["type"] == "tool_use":
                call = {"id": data["content_block"]["id"], "name": data["content_block"]["name"], "args": ""}
            elif kind == "content_block_delta":
                delta = data["delta"]
                if delta["type"] == "text_delta":
                    yield "text", delta["text"]
                elif delta["type"] == "input_json_delta" and call:
                    call["args"] += delta["partial_json"]
            elif kind == "content_block_stop" and call:
                yield "tool", {**call, "args": _parse_args(call["args"])}
                call = None
            elif kind == "message_delta":
                tokens_out = data.get("usage", {}).get("output_tokens", tokens_out)
        yield "usage", (tokens_in, tokens_out)


KINDS = {"ollama": Ollama, "openai": OpenAICompatible, "anthropic": Anthropic}
DEFAULTS = [
    ("ollama", "ollama", "http://127.0.0.1:11434", True, True),
    ("openai", "openai", "https://api.openai.com/v1", False, False),
    ("gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai", False, False),
    ("anthropic", "anthropic", "https://api.anthropic.com/v1", False, False),
]
