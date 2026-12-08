"""
core/confirm.py — a confirmation the model cannot forge.

THE PROBLEM WITH THE OLD GATE
    computer_settings guarded shutdown and restart like this:

        confirmed = str(params.get("confirmed", "")).lower()
        if confirmed not in ("yes", "true", "1", "confirm"):
            return "Please confirm by calling again with confirmed=yes."

    `confirmed` is a tool parameter, which means the *model* writes it. Nothing
    stops it from sending confirmed=yes on the first call, and nothing checks
    that a human was ever involved. It is a convention, not a gate — and its
    coverage was two actions, so deleting files and switching off the WiFi the
    assistant is talking over went through with no gate at all.

THE DESIGN HERE
    The confirmation token is issued by the *interface*, never by the model:

      1. An action calls `request(...)` with a callable that does the real work.
      2. This module hands the UI a banner with CONFIRM / CANCEL and returns
         IMMEDIATELY with a sentence for the model to say out loud.
      3. If — and only if — the user presses CONFIRM, the UI calls `resolve()`,
         which runs the stored callable off the Qt thread.

    Nothing blocks. The model keeps talking while the banner is up, so this
    costs no latency at all; in fact it is cheaper than the old gate, which
    burned two tool round trips (reject, then re-call) on every shutdown.

WHAT BELONGS HERE AND WHAT DOES NOT
    Only genuinely irreversible things. Anything that can be reversed should be
    done at once and pushed onto core/undo.py instead — undo is faster than a
    question, and an assistant that asks before every action is one nobody uses.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

# A pending confirmation is abandoned after this long. Chosen to outlast a
# normal "hang on, let me look at the screen" pause without leaving a live
# shutdown button sitting on the HUD for the rest of the day.
TIMEOUT_SECONDS = 90.0

# Maximum visible confirmation detail. Oversized requests fail closed.
MAX_DETAIL_CHARS = 12_000


@dataclass
class _Pending:
    key:     str
    title:   str
    detail:  str
    run:     Callable[[], str]
    at:      float


_pending: Optional[_Pending] = None
# Keep the confirmation gate occupied until an approved operation has actually
# finished and its result has been sent back to the active conversation.
_executing_title: Optional[str] = None
_lock = threading.Lock()

# Set once at startup by main.py. Signature: (title, detail) -> None for show,
# and () -> None for hide. Both are marshalled onto the Qt thread by the UI.
_show_cb: Optional[Callable[[str, str], None]] = None
_hide_cb: Optional[Callable[[], None]] = None
_log_cb:  Optional[Callable[[str], None]] = None
_result_cb: Optional[Callable[[str, str, str], None]] = None


def bind(show, hide, log=None, on_result=None) -> None:
    """Wire the HUD and the conversation's completion channel.

    on_result(title, status, detail) is called after the human decision and
    after the deferred operation has actually finished. It must not perform
    UI work directly; main.py uses it to queue a message on the session loop.
    """
    global _show_cb, _hide_cb, _log_cb, _result_cb
    _show_cb, _hide_cb, _log_cb, _result_cb = show, hide, log, on_result


def _log(msg: str) -> None:
    if _log_cb:
        try:
            _log_cb(msg)
        except Exception:
            pass


def _notify_result(p: _Pending, status: str, detail: str) -> None:
    """Return the human decision and real operation outcome to the conversation."""
    callback = _result_cb
    if callback is None:
        return
    try:
        callback(p.title, status, str(detail or ""))
    except Exception as exc:
        _log(f"ERR: Could not return confirmation result to the conversation — {type(exc).__name__}")


def request(key: str, title: str, detail: str, run: Callable[[], str]) -> str:
    """Park an irreversible action behind the on-screen gate.

    Returns the sentence the tool should hand back to the model — phrased as an
    instruction so the assistant asks the user out loud in their own language,
    rather than reading an English string verbatim."""
    global _pending

    # Validate the review payload before placing anything on the HUD. The
    # documented size limit is a safety boundary, not merely a UI preference:
    # a truncated preview must never authorize a larger hidden operation.
    if not isinstance(key, str) or not key.strip():
        return "Could not ask for confirmation: invalid operation key. Nothing was done."
    if not isinstance(title, str) or not title.strip():
        return "Could not ask for confirmation: invalid operation title. Nothing was done."
    if not isinstance(detail, str):
        return "Could not ask for confirmation: review details are invalid. Nothing was done."
    if len(detail) > MAX_DETAIL_CHARS:
        return (f"Could not ask for confirmation: review details exceed "
                f"{MAX_DETAIL_CHARS:,} characters. Nothing was done.")
    if not callable(run):
        return "Could not ask for confirmation: operation is not executable. Nothing was done."

    if _show_cb is None:
        # No interface bound (headless, or a very early call). Refuse rather
        # than silently performing something irreversible.
        return (f"I cannot confirm '{title}' right now because the interface is "
                f"not available, so I have not done it.")

    pending = _Pending(key=key, title=title, detail=detail,
                        run=run, at=time.monotonic())
    with _lock:
        # Only one consequential operation may occupy the confirmation lane:
        # either waiting for the human decision or executing after approval.
        # Clearing _pending on CONFIRM must not let a second operation overlap
        # the first one's external side effects.
        if _executing_title:
            return (
                f"[CONFIRMATION_BLOCKED] An approved operation is still running "
                f"('{_executing_title}'). No new operation was queued or executed."
            )
        if (_pending is not None
                and time.monotonic() - _pending.at <= TIMEOUT_SECONDS):
            return (
                f"[CONFIRMATION_BLOCKED] Another operation is already awaiting "
                f"human confirmation for '{_pending.title}'. No new operation "
                f"was queued or executed."
            )
        _pending = pending

    try:
        _show_cb(title, detail)
    except Exception as e:
        with _lock:
            # Clear only the request whose HUD callback failed. A concurrent
            # resolve/new request must never be erased by this older failure.
            if _pending is pending:
                _pending = None
        return f"Could not ask for confirmation: {e}. Nothing was done."

    _log(f"SYS: Awaiting confirmation — {title}")
    return (
        f"[CONFIRMATION_PENDING] I have put a confirmation on screen for: {title}. "
        f"Say ONE short sentence in the user's own language telling them you need "
        f"them to confirm it on the HUD before you do it. Do not claim it is done."
    )


def resolve(accepted: bool) -> None:
    """Resolve the one visible human decision and report its final outcome.

    The operation still runs off the Qt thread. Its result is then sent back
    through on_result so the same assistant that requested approval can explain
    what happened in the user's language.
    """
    global _pending, _executing_title

    with _lock:
        p, _pending = _pending, None
        expired = bool(p is not None
                       and time.monotonic() - p.at > TIMEOUT_SECONDS)
        if p is not None and accepted and not expired:
            _executing_title = p.title

    if _hide_cb:
        try:
            _hide_cb()
        except Exception:
            pass

    if p is None:
        return

    if expired:
        detail = "The confirmation expired before the operation was approved. Nothing was executed."
        _log(f"SYS: Confirmation expired — {p.title}")
        _notify_result(p, "expired", detail)
        return

    if not accepted:
        detail = "The user cancelled the operation. Nothing was executed."
        _log(f"SYS: Cancelled — {p.title}")
        _notify_result(p, "cancelled", detail)
        return

    def _worker():
        global _executing_title
        try:
            try:
                result = p.run()
                detail = str(result) if result is not None else "The operation returned without a result."
                _log(f"SYS: Confirmed — {p.title}. {detail}")
                _notify_result(p, "completed", detail)
            except Exception as exc:
                detail = f"{type(exc).__name__}: {exc}"
                _log(f"ERR: {p.title} failed — {detail}")
                _notify_result(p, "failed", detail)
        finally:
            with _lock:
                if _executing_title == p.title:
                    _executing_title = None

    worker = threading.Thread(target=_worker, daemon=True,
                              name=f"confirm-{p.key}")
    try:
        worker.start()
    except Exception as exc:
        with _lock:
            if _executing_title == p.title:
                _executing_title = None
        detail = f"Could not start the approved operation ({type(exc).__name__}). Nothing was executed."
        _log(f"ERR: {p.title} failed — {detail}")
        _notify_result(p, "failed", detail)


def pending_title() -> str:
    """'' when nothing is waiting. Lets an action avoid stacking two banners."""
    with _lock:
        if _pending is None:
            return ""
        if time.monotonic() - _pending.at > TIMEOUT_SECONDS:
            return ""
        return _pending.title
