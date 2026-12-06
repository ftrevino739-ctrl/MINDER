"""Official ChatGPT plan-usage LLM over the public Responses API.

Uses Sign in with ChatGPT credentials from the OS vault. It deliberately does
not call ChatGPT backend APIs, Codex private endpoints, or silently fall back
to a paid API-key provider.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from .base import Field, FunctionCall
from .chatgpt_oauth import ChatGPTOAuth, ChatGPTOAuthError

_API = "https://api.openai.com/v1"
_MODELS_URL = f"{_API}/models"
_RESPONSES_URL = f"{_API}/responses"


def _content_to_responses(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return "" if content is None else str(content)
    output = []
    for part in content:
        if not isinstance(part, dict):
            continue
        kind = part.get("type")
        if kind in ("text", "input_text"):
            value = str(part.get("text") or "")
            if value:
                output.append({"type": "input_text", "text": value})
        elif kind in ("image_url", "input_image"):
            image = part.get("image_url") if kind == "image_url" else part
            url = image.get("url") if isinstance(image, dict) else image
            if isinstance(url, str) and (
                url.startswith("https://") or url.startswith("data:image/")
            ):
                output.append({"type": "input_image", "image_url": url})
    return output


def to_responses_input(messages: list[dict]) -> tuple[str, list[dict]]:
    """Convert Chat Completions-shaped history to Responses input items."""
    instructions = []
    items: list[dict] = []
    for row in messages or []:
        if not isinstance(row, dict):
            continue
        role = str(row.get("role") or "user")
        if role in ("system", "developer"):
            value = row.get("content")
            if isinstance(value, str) and value.strip():
                instructions.append(value)
            continue
        if role == "tool":
            call_id = str(row.get("tool_call_id") or "").strip()
            if not call_id:
                continue
            result = row.get("content")
            items.append({
                "type": "function_call_output",
                "call_id": call_id,
                "output": result if isinstance(result, str) else json.dumps(
                    result, ensure_ascii=False, default=str
                ),
            })
            continue
        if role == "assistant" and row.get("tool_calls"):
            if row.get("content"):
                items.append({
                    "role": "assistant",
                    "content": _content_to_responses(row["content"]),
                })
            for call in row.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                fn = call.get("function") or {}
                name = str(fn.get("name") or "").strip()
                call_id = str(call.get("id") or "").strip()
                if not name or not call_id:
                    continue
                raw_args = fn.get("arguments")
                if isinstance(raw_args, dict):
                    raw_args = json.dumps(raw_args, ensure_ascii=False)
                elif not isinstance(raw_args, str):
                    raw_args = "{}"
                items.append({
                    "type": "function_call",
                    "call_id": call_id,
                    "name": name,
                    "arguments": raw_args,
                })
            continue
        if role in ("user", "assistant"):
            items.append({
                "role": role,
                "content": _content_to_responses(row.get("content")),
            })
    return "\n\n".join(instructions), items


def to_responses_tools(tools: list[dict] | None) -> list[dict]:
    converted = []
    for tool in tools or []:
        if not isinstance(tool, dict) or tool.get("type") != "function":
            continue
        fn = tool.get("function") or {}
        name = str(fn.get("name") or "").strip()
        parameters = fn.get("parameters")
        if not name or not isinstance(parameters, dict):
            continue
        item = {
            "type": "function",
            "name": name,
            "parameters": parameters,
        }
        if fn.get("description"):
            item["description"] = str(fn["description"])
        if "strict" in fn:
            item["strict"] = bool(fn["strict"])
        converted.append(item)
    return converted


def _arguments(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_function_item(item: dict) -> FunctionCall | None:
    if not isinstance(item, dict) or item.get("type") != "function_call":
        return None
    name = str(item.get("name") or "").strip()
    call_id = str(item.get("call_id") or item.get("id") or "").strip()
    if not name or not call_id:
        return None
    return FunctionCall(id=call_id, name=name,
                        args=_arguments(item.get("arguments")))


def _error_message(status: int, body: Any) -> str:
    """Preserve useful Responses API diagnostics without exposing credentials."""
    data = body if isinstance(body, dict) else {}
    err = data.get("error") if isinstance(data.get("error"), dict) else data
    code = str(err.get("code") or "").strip()
    param = str(err.get("param") or "").strip()
    message = str(err.get("message") or err.get("detail") or "").strip()
    parts = [f"ChatGPT Responses API returned HTTP {status}."]
    if code:
        parts.append(f"code={code}")
    if param:
        parts.append(f"param={param}")
    if message:
        parts.append(" ".join(message.split())[:500])
    return " ".join(parts)


async def _sse_events(response) -> AsyncIterator[tuple[str, dict]]:
    event_name = ""
    data_lines = []
    async for line in response.aiter_lines():
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif not line and data_lines:
            raw = "\n".join(data_lines)
            data_lines = []
            if raw == "[DONE]":
                yield event_name or "done", {}
            else:
                try:
                    data = json.loads(raw)
                except (TypeError, ValueError):
                    event_name, data_lines = "", []
                    continue
                yield event_name or str(data.get("type") or ""), data
            event_name = ""
    if data_lines:
        raw = "\n".join(data_lines)
        if raw != "[DONE]":
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                return
            yield event_name or str(data.get("type") or ""), data


class ChatGPTResponsesLLM:
    """ChatGPT plan-usage provider with strict no-fallback behavior."""

    def __init__(self, cfg: dict):
        self.model = str(cfg.get("model") or "").strip()
        self.timeout = _positive_float(cfg.get("timeout"), 120.0)
        self.auth = ChatGPTOAuth()
        self.caps = {
            "tools": True,
            "tool_format": "openai",
            "vision": True,
        }

    async def _token(self) -> str:
        try:
            return await asyncio.to_thread(self.auth.get_access_token)
        except ChatGPTOAuthError:
            raise
        except Exception:
            raise ChatGPTOAuthError(
                "MINDER could not access the saved ChatGPT credential vault."
            ) from None

    def models(self, timeout: float = 20.0) -> list[str]:
        import httpx
        token = self.auth.get_access_token()
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                response = client.get(
                    _MODELS_URL,
                    headers={"Authorization": f"Bearer {token}"},
                )
                if response.status_code >= 400:
                    raise RuntimeError(_error_message(response.status_code, _safe_json(response)))
                data = response.json()
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("Could not load models for the connected ChatGPT account.") from None
        rows = data.get("models") if isinstance(data, dict) else []
        return [
            str(row["slug"]) for row in (rows or [])
            if isinstance(row, dict) and row.get("slug")
            and row.get("visibility") == "list"
        ]

    def model_options(self, timeout: float = 20.0) -> list[tuple[str, str]]:
        import httpx
        token = self.auth.get_access_token()
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                response = client.get(
                    _MODELS_URL,
                    headers={"Authorization": f"Bearer {token}"},
                )
                if response.status_code >= 400:
                    raise RuntimeError(_error_message(response.status_code, _safe_json(response)))
                data = response.json()
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("Could not load models for the connected ChatGPT account.") from None
        rows = data.get("models") if isinstance(data, dict) else []
        return [
            (str(row["slug"]), str(row.get("display_name") or row["slug"]))
            for row in (rows or [])
            if isinstance(row, dict) and row.get("slug")
            and row.get("visibility") == "list"
        ]

    async def chat(self, messages: list[dict], tools: list[dict] | None = None,
                   *, stream: bool = True) -> AsyncIterator[dict]:
        if not self.model:
            raise RuntimeError("Choose a model from the connected ChatGPT account.")
        import httpx
        token = await self._token()
        instructions, input_items = to_responses_input(messages)
        body: dict[str, Any] = {
            "model": self.model,
            "input": input_items,
            "store": False,
            # Sign in with ChatGPT's plan-usage flow requires streaming.
            "stream": True,
        }
        if instructions:
            body["instructions"] = instructions
        response_tools = to_responses_tools(tools)
        if response_tools:
            body["tools"] = response_tools
            body["tool_choice"] = "auto"

        calls: dict[str, FunctionCall] = {}
        completed = False
        async with httpx.AsyncClient(
            timeout=self.timeout, follow_redirects=False, max_redirects=0,
        ) as client:
            async with client.stream(
                "POST", _RESPONSES_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json=body,
            ) as response:
                if response.status_code >= 400:
                    raw = await response.aread()
                    try:
                        data = json.loads(raw.decode("utf-8", "replace"))
                    except (TypeError, ValueError):
                        data = {"detail": raw.decode("utf-8", "replace")[:500]}
                    raise RuntimeError(_error_message(response.status_code, data))

                async for event_type, event in _sse_events(response):
                    kind = event_type or str(event.get("type") or "")
                    if kind == "response.output_text.delta":
                        delta = str(event.get("delta") or "")
                        if delta:
                            yield {"text": delta}
                    elif kind == "response.output_item.done":
                        item = event.get("item") or {}
                        call = parse_function_item(item)
                        if call:
                            calls[call.id] = call
                    elif kind == "response.completed":
                        completed = True
                        response_data = event.get("response") or {}
                        for item in response_data.get("output") or []:
                            call = parse_function_item(item)
                            if call:
                                calls[call.id] = call
                    elif kind in ("response.failed", "response.incomplete", "error"):
                        details = event.get("response") or event
                        error = details.get("error") if isinstance(details, dict) else {}
                        raise RuntimeError(_error_message(
                            int(error.get("status") or 500),
                            error if isinstance(error, dict) else details,
                        ))

        if not completed:
            raise RuntimeError("ChatGPT response stream ended without response.completed.")
        if calls:
            yield {"tool_calls": list(calls.values())}


def _safe_json(response):
    try:
        return response.json()
    except Exception:
        return {"detail": str(getattr(response, "text", ""))[:500]}


def _positive_float(value: Any, fallback: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return parsed if 1 <= parsed <= 600 else fallback


def _make(cfg: dict) -> ChatGPTResponsesLLM:
    return ChatGPTResponsesLLM(cfg)


def available() -> bool:
    try:
        import httpx  # noqa: F401
        from memory import secure_store  # noqa: F401
        return True
    except Exception:
        return False


PROVIDER = {
    "id": "chatgpt_oauth",
    "kind": "llm",
    "label": "ChatGPT — Sign in with ChatGPT",
    "hint": "OAuth sign-in · ChatGPT plan usage · public Responses API",
    "requires": ("httpx", "keyring", "PyJWT"),
    "install": "httpx keyring PyJWT[crypto]",
    "needs": (
        Field("model", "Model", kind="choice", choices=(),
              required=True,
              hint="Connect ChatGPT first, then refresh account-specific models"),
        Field("timeout", "Request timeout", kind="number", default=120.0,
              required=False, advanced=True),
    ),
    "caps": {"tools": True, "tool_format": "openai", "vision": True},
    "factory": _make,
}
