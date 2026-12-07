"""Thread-safe delivery of typed and app-generated text to the active session.

The desktop UI, confirmation worker and clipboard/file helpers may all submit
text from outside asyncio's session loop. Keep that boundary in one place so a
missing session or a failed send is never mistaken for a delivered command.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import Future
from typing import Callable


def _report(on_error: Callable[[str], None] | None, message: str) -> None:
    if on_error is None:
        return
    try:
        on_error(message)
    except Exception:
        # Reporting a failed send must never take down the UI or action worker.
        pass


def submit_text(
    loop: asyncio.AbstractEventLoop | None,
    session,
    text: str,
    *,
    on_error: Callable[[str], None] | None = None,
    user_input: bool = False,
) -> bool:
    """Queue one text turn on the active Live or PipelineEngine session.

    True means the coroutine was accepted by the running loop, not that the
    model has answered. Any later send failure is delivered through on_error.
    False means no turn was queued and the caller should retain the user's text.
    """
    message = str(text or "").strip()
    if not message:
        return False
    if loop is None or loop.is_closed() or not loop.is_running():
        _report(on_error, "MINDER is not connected. Your message was not sent.")
        return False
    if session is None or bool(getattr(session, "_closed", False)):
        _report(on_error, "The conversation session is unavailable. Your message was not sent.")
        return False

    coroutine = None
    try:
        text_sender = getattr(session, "send_text", None)
        if user_input and callable(text_sender):
            # Only genuine user input is transcribed into the activity log.
            # App-generated confirmations and alerts remain internal messages.
            coroutine = text_sender(message)
        else:
            coroutine = session.send_client_content(
                turns={"role": "user", "parts": [{"text": message}]},
                turn_complete=True,
            )
        future: Future = asyncio.run_coroutine_threadsafe(coroutine, loop)
    except Exception as exc:
        if coroutine is not None:
            try:
                coroutine.close()
            except Exception:
                pass
        _report(
            on_error,
            f"MINDER could not queue your message ({type(exc).__name__}). "
            "Your message was not sent.",
        )
        return False

    def completed(result_future: Future) -> None:
        try:
            result_future.result()
        except Exception as exc:
            _report(
                on_error,
                f"MINDER could not send your message ({type(exc).__name__}). "
                "Please try again.",
            )

    future.add_done_callback(completed)
    return True
