"""
Discovery and configuration for the providers folder.

WHAT THIS DELIBERATELY DOES NOT DO
    It does not scan the folder and execute every file in it.

    That is what `core/plugin_loader.py` does, and it is correct there: a plugin
    is a skill and the app cannot know what a skill is without running its
    module. The cost is real and this project has already measured it — plugin
    discovery took 201 ms because two modules imported `requests` at file scope.

    Providers do not need that. There will be a handful of them and they are
    part of the app rather than dropped in by a user, so they are listed by name
    below and imported ONE AT A TIME, only when something asks for one. Choosing
    a provider in the panel imports one small module. Running the assistant on
    Gemini imports none of them, ever.

WHERE THE SETTINGS LIVE
    In `config/api_keys.json` under "providers", alongside every other setting
    the app already keeps there. Not a second config file: one place to back up,
    one place already in `.gitignore`, and one place a user already knows to
    look. `memory/config_manager.py` owns the reading and writing; this module
    only shapes what goes in.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import threading
from typing import Any, Optional

from .base import Field, caps_of, validate

# Every provider module in this package, by kind. Listed rather than scanned —
# see the module docstring. A name here that does not import is reported and
# skipped, never raised.
_MODULES: dict[str, tuple[str, ...]] = {
    "llm": ("llm_openai", "llm_anthropic", "llm_chatgpt"),
    "stt": ("stt_whisper",),
    "tts": ("tts_piper", "tts_system", "tts_elevenlabs", "tts_xkiro"),
    "engine": ("engine_pipeline",),
}

_declarations: dict[str, dict] = {}     # id -> PROVIDER, for modules imported so far
_instances: dict[str, Any] = {}         # id -> built provider, keyed by config
_failed: dict[str, str] = {}            # module name -> why it would not import
_instances_lock = threading.RLock()  # protects cache and in-flight build records
_building: dict[str, threading.Event] = {}
_registry_generation = 0


def _load(module_name: str) -> Optional[dict]:
    """Import one provider module and return its declaration, or None."""
    try:
        mod = importlib.import_module(f".{module_name}", __package__)
    except Exception as e:
        _failed[module_name] = f"{type(e).__name__}: {e}"
        return None

    decl = getattr(mod, "PROVIDER", None)
    err = validate(decl or {})
    if err:
        _failed[module_name] = err
        return None

    decl = dict(decl)
    decl["_module"] = module_name
    decl["_available"] = bool(getattr(mod, "available", lambda: True)())
    _declarations[decl["id"]] = decl
    return decl


def discover(kind: str = "") -> list[dict]:
    """Declarations for one kind, or all of them.

    This is the only thing that imports provider modules, and the settings panel
    is the only thing that calls it — on click, not at startup, for the same
    reason the wake-word check was moved off the UI thread: a drawer that opens
    in a measured 2.1 seconds is a drawer people think is broken.
    """
    names = (_MODULES.get(kind, ()) if kind
             else tuple(n for group in _MODULES.values() for n in group))
    out = []
    for n in names:
        found = next((d for d in _declarations.values() if d.get("_module") == n),
                     None)
        out.append(found or _load(n))
    return [d for d in out if d]


def split_id(provider_id: str) -> tuple[str, str]:
    """"openai_compat@minimax" -> ("openai_compat", "minimax").

    The part after "@" names one service in the provider's catalog, which has
    settings of its own — see config_manager._upgrade_ids. An id without one is
    a provider that has no catalog, and its entry is itself."""
    base, _, entry = (provider_id or "").partition("@")
    return base, entry or base


def catalog_entry(provider_id: str) -> dict:
    """The catalog row a service id names, or {} for a provider without one."""
    base, entry = split_id(provider_id)
    decl = get_declaration(base) or {}
    return next((e for e in decl.get("catalog") or () if e.get("id") == entry), {})


def get_declaration(provider_id: str) -> Optional[dict]:
    provider_id = split_id(provider_id)[0]
    if provider_id in _declarations:
        return _declarations[provider_id]
    for group in _MODULES.values():
        for n in group:
            d = _load(n)
            if d and d["id"] == provider_id:
                return d
    return None


def failures() -> dict[str, str]:
    """Modules that would not load, so the panel can say so rather than showing
    a shorter list with no explanation."""
    return dict(_failed)


# ─────────────────────────────────────────────────────────────────────────────
#  Building one
# ─────────────────────────────────────────────────────────────────────────────
def _fingerprint(provider_id: str, cfg: dict) -> str:
    # "log" is a callable handed in by whoever built this, not a setting. It
    # differs between the panel and the session and would make every provider
    # look newly configured, defeating the cache that exists so a 300 MB speech
    # model is loaded once.
    #
    # Hash the configuration rather than embedding it in the in-memory cache
    # key. Provider settings include API keys and access tokens; raw credentials
    # have no reason to be retained in dictionary keys or exposed by a debug
    # inspection of the registry.
    items = sorted((str(k), str(v)) for k, v in cfg.items() if k != "log")
    payload = json.dumps([provider_id, items], ensure_ascii=False,
                         separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return provider_id + "|" + digest


def build(provider_id: str, cfg: dict):
    """Build one provider instance per config without duplicate model loads.

    A Whisper/Piper factory may download or load hundreds of megabytes. Only
    cache bookkeeping happens under the global lock; the expensive factory runs
    outside it so APPLY/reset never waits for a model to finish loading.

    Catalog entries marked disabled are blocked here as well as in the UI. The
    UI is not a security boundary: a stale or manually edited config must not
    route an Anthropic/Bedrock/OAuth selection through the generic adapter.
    """
    decl = get_declaration(provider_id)
    if decl is None:
        raise LookupError(f"no provider called {provider_id!r}")

    # Keep the legacy unscoped provider id usable for old configurations, but
    # require every explicit "<provider>@<service>" selection to resolve to a
    # real, enabled catalog row before consulting the instance cache/factory.
    _base, separator, service_id = (provider_id or "").partition("@")
    if separator:
        catalog = decl.get("catalog") or ()
        entry = next((row for row in catalog
                      if row.get("id") == service_id), None)
        if entry is None:
            raise LookupError(
                f"no service {service_id!r} in provider {decl.get('id')!r}")
        if entry.get("enabled") is False:
            note = str(entry.get("note") or "").strip()
            reason = f": {note}" if note else ""
            raise RuntimeError(
                f"{entry.get('label') or service_id} is not available yet{reason}")

    key = _fingerprint(provider_id, cfg)

    while True:
        with _instances_lock:
            cached = _instances.get(key)
            if cached is not None:
                return cached
            pending = _building.get(key)
            if pending is None:
                pending = threading.Event()
                _building[key] = pending
                generation = _registry_generation
                owner = True
            else:
                owner = False

        if not owner:
            # Another worker is constructing this exact provider configuration.
            # Wait without holding the registry lock; a reset remains immediate.
            pending.wait()
            continue

        try:
            decl = get_declaration(provider_id)
            if decl is None:
                raise LookupError(f"no provider called {provider_id!r}")
            if not decl.get("_available", True):
                missing = ", ".join(decl.get("requires", ()))
                raise RuntimeError(
                    f"{decl['label']} needs {missing}, which is not installed")

            instance = decl["factory"](cfg)
            if not hasattr(instance, "caps"):
                instance.caps = caps_of(decl)
        except BaseException:
            with _instances_lock:
                if _building.get(key) is pending:
                    _building.pop(key, None)
                pending.set()
            raise

        with _instances_lock:
            # If settings were applied while this provider was loading, return
            # the instance to its original caller but do not repopulate the
            # cache that reset just cleared.
            if generation == _registry_generation:
                _instances[key] = instance
            if _building.get(key) is pending:
                _building.pop(key, None)
            pending.set()
        return instance


def reset() -> None:
    """Invalidate cached providers immediately after an explicit settings change.

    A model loading in another thread is not joined or cancelled. Its result
    will be returned to that existing caller but will not be reinserted into
    the cache after this generation changes.
    """
    global _registry_generation
    with _instances_lock:
        _registry_generation += 1
        _instances.clear()


# ─────────────────────────────────────────────────────────────────────────────
#  Defaults for a provider's stored settings
# ─────────────────────────────────────────────────────────────────────────────
def defaults(provider_id: str) -> dict:
    """What a provider's config looks like before anyone has filled it in,
    derived from its own `needs` so the two can never drift apart."""
    decl = get_declaration(provider_id)
    if decl is None:
        return {}
    return {f.key: f.default for f in decl.get("needs", ()) if isinstance(f, Field)}


def missing_fields(provider_id: str, cfg: dict) -> list[str]:
    """Required fields with nothing in them — what the panel shows in red, and
    what stops a half-configured provider from being tried at runtime."""
    decl = get_declaration(provider_id)
    if decl is None:
        return []
    out = [f.label for f in decl.get("needs", ())
           if isinstance(f, Field) and f.required
           and not str(cfg.get(f.key, "")).strip()]
    # The key is optional for the provider — local servers take none — and is
    # not optional for a hosted service, which refuses every request without
    # one. Reporting it here keeps a keyless MiniMax off the ladder instead of
    # spending a round trip on a 401 each time.
    if (catalog_entry(provider_id).get("local") is False
            and not str(cfg.get("api_key", "")).strip()):
        # Some services deliberately share an account credential across their
        # LLM and TTS adapters. Honour that declared fallback here as well as
        # in the provider factory; otherwise startup rejects a configuration
        # that the selected provider itself knows how to use.
        shared_from = str(decl.get("shared_api_key_from") or "").strip()
        shared_key = ""
        if shared_from:
            try:
                from memory.config_manager import get_provider_config
                shared_key = str(
                    get_provider_config(shared_from).get("api_key") or ""
                ).strip()
            except Exception:
                shared_key = ""
        if not shared_key:
            out.append("API key")
    return out
