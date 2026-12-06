"""Native Anthropic Messages API provider.

Uses Anthropic's own request, tool, image and SSE formats. It does not route
through an OpenAI-compatible endpoint or through Free Claude Code.
"""
from __future__ import annotations

import base64
import json
import re
import time
from importlib.util import find_spec
from typing import Any, AsyncIterator
from urllib.parse import urlsplit

from .base import Field, FunctionCall
from .llm_openai import _is_loopback, _terse, _validate_transport

_API_VERSION = "2023-06-01"
_DEFAULT_BASE = "https://api.anthropic.com"
_DEFAULT_MAX_TOKENS = 4096
_DATA_IMAGE = re.compile(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.*)$", re.S)
_SUPPORTED_IMAGES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def _normalise_base(value: str) -> str:
    base = (value or _DEFAULT_BASE).strip().rstrip("/") or _DEFAULT_BASE
    if "://" not in base:
        base = "https://" + base
    # The Messages and Models endpoints add /v1 themselves.
    if base.endswith("/v1"):
        base = base[:-3].rstrip("/")
    return base


def _message_content(content: Any) -> Any:
    """Convert the OpenAI-shaped history content into Anthropic blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return "" if content is None else str(content)

    blocks = []
    for part in content:
        if not isinstance(part, dict):
            continue
        kind = part.get("type")
        if kind == "text":
            text = str(part.get("text") or "")
            if text:
                blocks.append({"type": "text", "text": text})
            continue
        if kind != "image_url":
            continue
        image = part.get("image_url")
        url = image.get("url") if isinstance(image, dict) else image
        url = str(url or "").strip()
        if not url:
            continue
        match = _DATA_IMAGE.match(url)
        if match:
            media_type = match.group(1).lower()
            if media_type not in _SUPPORTED_IMAGES:
                blocks.append({"type": "text", "text": "[Unsupported image format omitted.]"})
                continue
            try:
                raw = base64.b64decode(match.group(2), validate=True)
            except (ValueError, TypeError):
                blocks.append({"type": "text", "text": "[Invalid image payload omitted.]"})
                continue
            blocks.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": base64.b64encode(raw).decode("ascii"),
                },
            })
        elif url.startswith("https://"):
            blocks.append({
                "type": "image",
                "source": {"type": "url", "url": url},
            })
        else:
            blocks.append({"type": "text", "text": "[Unsupported image source omitted.]"})
    return blocks or ""


def _tool_arguments(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def to_anthropic_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    """Translate MINDER's OpenAI-shaped history to Messages API history.

    Anthropic tool results are user content blocks, not top-level tool-role
    messages. Adjacent results are grouped into one user message.
    """
    system_parts: list[str] = []
    output: list[dict] = []
    i = 0

    while i < len(messages):
        item = messages[i] if isinstance(messages[i], dict) else {}
        role = item.get("role", "user")
        content = item.get("content")

        if role == "system":
            if isinstance(content, str) and content.strip():
                system_parts.append(content)
            i += 1
            continue

        if role == "tool":
            results = []
            while i < len(messages):
                row = messages[i]
                if not isinstance(row, dict) or row.get("role") != "tool":
                    break
                call_id = str(row.get("tool_call_id") or row.get("name") or "")
                result = row.get("content")
                results.append({
                    "type": "tool_result",
                    "tool_use_id": call_id,
                    "content": result if isinstance(result, str) else json.dumps(
                        result, ensure_ascii=False, default=str),
                })
                i += 1
            if results:
                output.append({"role": "user", "content": results})
            continue

        if role == "assistant" and item.get("tool_calls"):
            blocks = []
            if isinstance(content, str) and content:
                blocks.append({"type": "text", "text": content})
            for call in item.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                fn = call.get("function") or {}
                name = str(fn.get("name") or "").strip()
                call_id = str(call.get("id") or "").strip()
                if not name or not call_id:
                    continue
                blocks.append({
                    "type": "tool_use",
                    "id": call_id,
                    "name": name,
                    "input": _tool_arguments(fn.get("arguments")),
                })
            output.append({"role": "assistant", "content": blocks})
            i += 1
            continue

        if role in ("user", "assistant"):
            output.append({"role": role, "content": _message_content(content)})
        i += 1

    return "\n\n".join(system_parts), output


def parse_anthropic_response(data: dict) -> tuple[str, list[FunctionCall]]:
    text_parts = []
    calls = []
    for block in data.get("content") or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            text_parts.append(str(block.get("text") or ""))
        elif block.get("type") == "tool_use":
            name = str(block.get("name") or "").strip()
            if name:
                calls.append(FunctionCall(
                    id=str(block.get("id") or ""),
                    name=name,
                    args=block.get("input") if isinstance(block.get("input"), dict) else {},
                ))
    return "".join(text_parts), calls


def parse_stream_block(event_type: str, data: dict, blocks: dict) -> str:
    """Accumulate one SSE event and return text that is safe to emit now."""
    try:
        index = int(data.get("index", 0))
    except (TypeError, ValueError):
        return ""
    if event_type == "content_block_start":
        block = data.get("content_block") or {}
        if block.get("type") == "tool_use":
            blocks[index] = {
                "id": str(block.get("id") or ""),
                "name": str(block.get("name") or ""),
                "initial": block.get("input") if isinstance(block.get("input"), dict) else {},
                "json": "",
            }
        return ""
    if event_type == "content_block_delta":
        delta = data.get("delta") or {}
        if delta.get("type") == "text_delta":
            return str(delta.get("text") or "")
        if delta.get("type") == "input_json_delta" and index in blocks:
            blocks[index]["json"] += str(delta.get("partial_json") or "")
    return ""


def stream_tool_calls(blocks: dict) -> list[FunctionCall]:
    calls = []
    for index in sorted(blocks):
        block = blocks[index]
        name = block.get("name", "")
        if not name:
            continue
        raw = block.get("json", "")
        args = _tool_arguments(raw) if raw else block.get("initial", {})
        calls.append(FunctionCall(
            id=block.get("id", ""),
            name=name,
            args=args if isinstance(args, dict) else {},
        ))
    return calls


async def _sse_events(response) -> AsyncIterator[tuple[str, str]]:
    """Yield complete SSE event names and data, including an unterminated tail."""
    event_name = ""
    data_lines: list[str] = []
    async for line in response.aiter_lines():
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif not line and data_lines:
            yield event_name, "\n".join(data_lines)
            event_name, data_lines = "", []
    if data_lines:
        yield event_name, "\n".join(data_lines)


class AnthropicMessagesLLM:
    """Direct API-key connection to Anthropic's native Messages API."""

    def __init__(self, cfg: dict):
        self.base = _normalise_base(cfg.get("base_url") or _DEFAULT_BASE)
        self.key = str(cfg.get("api_key") or "").strip()
        _validate_transport(self.base, self.key)
        if not self.key:
            raise ValueError("A Claude Developer API key is required.")
        self.model = str(cfg.get("model") or "").strip()
        self.max_tokens = _positive_int(cfg.get("max_tokens"), _DEFAULT_MAX_TOKENS)
        self.timeout = _positive_float(cfg.get("timeout"), 60.0)
        self.caps = {
            "tools": True,
            "tool_format": "anthropic",
            "vision": _as_bool(cfg.get("vision"), True),
        }

        import httpx
        self._httpx = httpx
        self._trust_env = not _is_loopback(self.base)

    def _headers(self) -> dict:
        return {
            "content-type": "application/json",
            # Developer API keys use x-api-key. Bearer Authorization is for
            # OAuth access tokens and must not be used for an API key.
            "x-api-key": self.key,
            "anthropic-version": _API_VERSION,
        }

    def _body(self, messages: list[dict], tools: list[dict] | None,
              stream: bool, temperature: float | None) -> dict:
        system, converted = to_anthropic_messages(messages)
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": converted,
            "stream": bool(stream),
        }
        if system:
            body["system"] = system
        if tools:
            body["tools"] = tools
        if temperature is not None:
            body["temperature"] = float(temperature)
        return body

    def complete(self, messages: list[dict], tools: list[dict] | None = None,
                 *, timeout: float | None = None,
                 temperature: float | None = None) -> tuple[str, list[FunctionCall]]:
        if not self.model:
            raise RuntimeError("Choose an Anthropic model before sending a request.")
        try:
            with self._httpx.Client(
                timeout=timeout or self.timeout,
                trust_env=self._trust_env,
            ) as client:
                response = client.post(
                    f"{self.base}/v1/messages",
                    headers=self._headers(),
                    json=self._body(messages, tools, False, temperature),
                )
                if response.status_code >= 400:
                    raise RuntimeError(
                        f"{response.status_code} {_terse(response.text)}")
                data = response.json()
        except Exception as exc:
            raise _with_address(exc, self.base) from None
        return parse_anthropic_response(data)

    async def chat(self, messages: list[dict], tools: list[dict] | None = None,
                   *, stream: bool = True,
                   temperature: float | None = None) -> AsyncIterator[dict]:
        if not self.model:
            raise RuntimeError("Choose an Anthropic model before sending a request.")
        body = self._body(messages, tools, stream, temperature)
        async with self._httpx.AsyncClient(
            timeout=self.timeout,
            trust_env=self._trust_env,
        ) as client:
            if not stream:
                response = await client.post(
                    f"{self.base}/v1/messages",
                    headers=self._headers(),
                    json=body,
                )
                if response.status_code >= 400:
                    raise RuntimeError(
                        f"{response.status_code} {_terse(response.text)}")
                text, calls = parse_anthropic_response(response.json())
                if text:
                    yield {"text": text}
                if calls:
                    yield {"tool_calls": calls}
                return

            blocks: dict[int, dict] = {}
            async with client.stream(
                "POST", f"{self.base}/v1/messages",
                headers=self._headers(), json=body,
            ) as response:
                if response.status_code >= 400:
                    detail = _terse((await response.aread()).decode(
                        "utf-8", "replace"))
                    raise RuntimeError(f"{response.status_code} {detail}")

                async for event_type, raw in _sse_events(response):
                    try:
                        event = json.loads(raw)
                    except (TypeError, ValueError):
                        continue
                    kind = event_type or str(event.get("type") or "")
                    if kind == "error":
                        detail = event.get("error") or event
                        raise RuntimeError(_terse(json.dumps(detail)))
                    visible = parse_stream_block(kind, event, blocks)
                    if visible:
                        yield {"text": visible}

            calls = stream_tool_calls(blocks)
            if calls:
                yield {"tool_calls": calls}

    def _model_rows(self, timeout: float = 12.0) -> list[dict]:
        params = {"limit": 1000}
        rows = []
        seen = set()
        with self._httpx.Client(
            timeout=timeout, trust_env=self._trust_env,
        ) as client:
            for _ in range(5):
                response = client.get(
                    f"{self.base}/v1/models",
                    headers=self._headers(), params=params,
                )
                if response.status_code >= 400:
                    raise RuntimeError(
                        f"{response.status_code} {_terse(response.text)}")
                page = response.json()
                rows.extend(row for row in page.get("data", [])
                            if isinstance(row, dict) and row.get("id"))
                last_id = str(page.get("last_id") or "")
                if not page.get("has_more") or not last_id or last_id in seen:
                    break
                seen.add(last_id)
                params["after_id"] = last_id
        return rows

    def models(self, timeout: float = 12.0) -> list[str]:
        return [str(row["id"]) for row in self._model_rows(timeout)]

    def model_options(self, timeout: float = 12.0) -> list[tuple[str, str]]:
        rows = self._model_rows(timeout)
        options = []
        for row in rows:
            model_id = str(row["id"])
            name = str(row.get("display_name") or model_id)
            lifecycle = str(row.get("lifecycle") or "active").lower()
            label = name if lifecycle == "active" else f"{name} · {lifecycle.upper()}"
            options.append((model_id, label))
        return options

    def probe(self) -> tuple[bool, str]:
        if not self.model:
            return False, "Choose an Anthropic model."
        started = time.monotonic()
        try:
            self.complete(
                [{"role": "user", "content": "Reply with the single word: ok"}],
                timeout=20.0,
            )
        except Exception as exc:
            message = str(exc)
            if "401" in message or "403" in message:
                return False, "Anthropic rejected the API key or workspace access."
            if "404" in message:
                return False, f"No model called '{self.model}' is available to this API key."
            return False, _terse(message, 120)
        return True, f"Answered in {time.monotonic() - started:.2f}s"


def _as_bool(value: Any, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("0", "false", "no", "off")
    return bool(value)


def _positive_int(value: Any, fallback: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return parsed if 1 <= parsed <= 200000 else fallback


def _positive_float(value: Any, fallback: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return parsed if 1 <= parsed <= 600 else fallback


def _with_address(exc: Exception, base: str) -> Exception:
    message = " ".join(str(exc).split())
    if base and base not in message:
        message = f"{message} (at {base})" if message else f"could not reach {base}"
    try:
        return type(exc)(message)
    except Exception:
        return RuntimeError(f"{type(exc).__name__}: {message}")


def _make(cfg: dict) -> AnthropicMessagesLLM:
    return AnthropicMessagesLLM(cfg)


PROVIDER = {
    "id": "anthropic",
    "kind": "llm",
    "label": "Anthropic — Messages API",
    "hint": "Direct Claude API · native tools and streaming",
    "requires": ("httpx",),
    "install": "httpx",
    "needs": (
        Field("base_url", "API address", default=_DEFAULT_BASE,
              hint="Official endpoint: https://api.anthropic.com"),
        Field("model", "Model", kind="choice", choices=(),
              hint="Press REFRESH to load models available to your API key"),
        Field("api_key", "Claude API key", kind="secret", required=True,
              hint="Developer API key from Claude Console; API billing applies"),
        Field("max_tokens", "Maximum output tokens", kind="number",
              default=_DEFAULT_MAX_TOKENS, required=False, advanced=True),
        Field("timeout", "Request timeout (seconds)", kind="number",
              default=60, required=False, advanced=True),
        Field("vision", "Can see images", kind="bool",
              default=True, required=False, advanced=True),
    ),
    "caps": {"tools": True, "tool_format": "anthropic", "vision": True},
    "factory": _make,
}


def available() -> bool:
    return find_spec("httpx") is not None
