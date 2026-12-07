"""
The second way to hold the conversation: speech in, a model, speech out.

WHAT IT IS
    Gemini Live is one socket carrying audio in, audio out, transcripts and tool
    calls together, with the turn boundary decided by the server. This is the
    same conversation assembled from three separate pieces — an STT, an LLM and
    a TTS — behind an object that emits the events main.py already reads.

    Everything upstream of `receive()` is unchanged: the avatar, the lip-sync,
    the self-echo guard, push-to-talk, the wake word, undo, the confirmation
    gate, memory, and every action and plugin. They cannot tell which engine is
    running, and that is the whole design.

WHAT IT HONESTLY COSTS
    Live answers in roughly 0.3-0.6s because there is no separate recognition
    step, no separate synthesis step and no round trip to find the end of a
    turn. Here there are all three, in series. On ordinary hardware expect
    1.5-4s, and a turn that calls a tool costs TWO model round trips rather than
    one, because a stateless chat API has to be asked again with the result.

    So this is not a faster assistant. It is the assistant continuing to work
    when the quota is gone, the network is down, or the microphone is not
    allowed to leave the building.

THE DEADLOCK THIS FILE IS SHAPED AROUND
    main.py calls `send_tool_response()` from INSIDE its `async for` over
    `receive()` — see the tool_call branch of `_receive_audio`. If that call
    waited for the generation it triggers, it would be waiting for events that
    only the loop it is blocking can consume. The whole turn would stop, once,
    on the first tool call, and look exactly like a model that hung.

    So every send method here does the same thing: record what happened, kick
    off work as a task, return. Nothing that main.py awaits ever waits for the
    model.

NO LANGUAGE LOGIC ANYWHERE IN THIS FILE
    Not a keyword, not a greeting, not a locale check. What language the
    assistant speaks is decided by the system prompt and the model, exactly as
    it is on Gemini. The STT is asked to detect rather than told what to expect,
    and the transcript is passed through without being inspected.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from typing import Any, AsyncIterator, Optional

from . import schema
from .base import DEFAULT_CAPS, FunctionCall, Msg

# How much conversation to carry. Gemini Live compresses its own context with a
# sliding window server-side; a stateless chat API has no such thing, so the
# window is kept here.
#
# Counted in characters rather than tokens on purpose: a real tokenizer would
# mean a dependency and a model-specific vocabulary, and the number it produces
# would still be an estimate for every model but one. Four characters per token
# is close enough for a budget whose only job is to stay well inside a context
# window.
_DEFAULT_HISTORY_CHARS = 24_000
_MAX_RESTORED_HISTORY_MESSAGES = 16
_MAX_RESTORED_HISTORY_CHARS = 6_000

# ── Finding the end of a turn ────────────────────────────────────────────────
# Gemini Live decides this on the server: it hears the user stop and closes the
# turn. Nothing here does that for us, so it is decided from the audio.
#
# Deliberately energy and silence, not a model. A neural voice-activity detector
# would be better at it and would also mean a second download, a second thing to
# warm up and a second thing that behaves differently per platform. Push-to-talk
# remains the exact answer for anybody who wants one; this is what makes the
# engine usable without it.
#
# The threshold is not a constant. A fixed one is wrong in both directions — it
# never triggers in a noisy room and never stops in a silent one — so the noise
# floor is measured continuously from the quietest recent frames and speech is
# whatever stands well above it.
_VAD_SILENCE_MS = 700      # quiet for this long after speech = the turn ended
_VAD_MIN_SPEECH_MS = 250   # shorter than this is a cough, a click, a door
_VAD_MAX_TURN_S = 30.0     # a runaway stream is flushed rather than kept for ever
_PTT_MAX_TURN_S = 120.0  # cap an accidentally held microphone buffer at two minutes
_VAD_FLOOR_MARGIN = 3.5    # speech is this many times the measured noise floor
_VAD_ABSOLUTE_MIN = 0.006  # ...and never below this, so a silent room's own
                           # floor of near-zero cannot make hiss into speech

# ── Stopping a model that will not stop ──────────────────────────────────────
# Gemini Live ends a turn itself. A chat API does not: every tool result is a
# fresh request, and if the model answers it with the same tool call again, the
# loop has no floor.
#
# It happened on the first real attempt. "open whatsapp" opened WhatsApp four
# times — the tool worked, returned "Opened WhatsApp", and a small model asked
# for it again rather than replying. Every repeat launched the application
# again, on top of the copy already running.
#
# Two limits, because they catch different faults. A REPEATED call is a model
# that did not understand the result it got, and re-running the tool is
# actively harmful — so it is answered from what the tool already returned and
# never reaches the app twice. A long chain of DIFFERENT calls is a model
# wandering, which is not harmful but is not converging either, so it is capped
# and told to answer with what it has.
_MAX_TOOL_ROUNDS = 4


async def _raise_warmup_error(exc: BaseException):
    raise exc


class PipelineEngine:
    """STT -> LLM -> TTS, wearing the Live session's interface."""

    def __init__(self, llm, stt=None, tts=None, *, config=None,
                 log=None, history_chars: int = _DEFAULT_HISTORY_CHARS):
        self._llm = llm
        self._stt = stt
        self._tts = tts
        self._log = log or (lambda m: None)
        self._history_chars = history_chars

        self.caps = dict(DEFAULT_CAPS)
        llm_caps = getattr(llm, "caps", {}) or {}
        self.caps.update({
            "tools": bool(llm_caps.get("tools")),
            "tool_format": llm_caps.get("tool_format"),
            "max_tools": llm_caps.get("max_tools"),
            "max_tool_chars": llm_caps.get("max_tool_chars"),
            "vision": bool(llm_caps.get("vision")),
            "audio_in": stt is not None,
            "audio_out": tts is not None,
            # Manual UI/keyboard interruption cancels local generation and
            # playback, but incoming microphone speech is not detected
            # automatically while speaking. Do not claim automatic barge-in.
            "barge_in": False,
            "non_blocking": False,
            "resumption": False,
        })

        # The system prompt and the tool declarations come from the config
        # main.py already built for the Live session — same prompt, same tools,
        # same identity, same memory. Nothing is composed twice.
        self._system = ""
        self._tools: Optional[list] = None
        self._declarations: list = []
        if config is not None:
            self._read_config(config)

        self._history: list[dict] = []
        self._queue: asyncio.Queue = asyncio.Queue()
        self._gen: Optional[asyncio.Task] = None
        self._closed = False
        # The UI can call interrupt() from the Qt/hotkey thread. Keep the
        # owning loop so task cancellation and event delivery are marshalled
        # back onto the asyncio loop that created this engine.
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        # Tool calls handed out and not yet answered. A model that emits two
        # calls in one turn must have BOTH answered before the next generation,
        # or the second result arrives with no call to attach to and several
        # servers reject the whole request for it.
        self._awaiting: dict[str, str] = {}
        # Tool calls already dispatched when the user interrupted. Their
        # eventual results are recorded, but must not restart the interrupted
        # assistant answer after the user has taken the floor.
        self._interrupted_tool_ids: set[str] = set()
        # What has already been run this turn: signature -> the result the tool
        # gave. Cleared when the user speaks again.
        self._done_calls: dict[str, str] = {}
        self._pending_sigs: dict[str, str] = {}
        self._rounds = 0
        # Something arrived while a generation was running and still needs an
        # answer once that one is finished.
        self._followup = False
        # Serialize incoming turns so one answer cannot be preceded by a later
        # user message in the provider's ordered conversation history.
        self._turn_idle = asyncio.Event()
        self._turn_idle.set()
        # A shared event alone is not a mutex: several waiting submissions can
        # wake in the same loop iteration and all believe they own the next turn.
        # This lock preserves arrival order and lets exactly one submitter claim it.
        self._turn_submit_lock = asyncio.Lock()
        self._active_turn_start: Optional[int] = None
        self._send_tasks: set[asyncio.Task] = set()
        self._mic: list[bytes] = []
        self._mic_bytes = 0
        self._mic_limit_reported = False
        # Turn detection state. `auto_turn` is off unless something switches it
        # on, so push-to-talk keeps behaving exactly as it does today.
        self.auto_turn = False
        self._on_turn_end = None          # set by main.py: what to do on a flush
        self._vad_floor = _VAD_ABSOLUTE_MIN
        self._vad_speech_ms = 0.0
        self._vad_quiet_ms = 0.0
        self._vad_started = False
        # Per-turn stage timings, printed to the console when the turn ends.
        self._timing: dict = {}
        # If the selected TTS fails, keep the written answer and show one clear
        # notice for this user turn. Tool-result follow-ups belong to the same
        # turn, so the warning must not repeat after every model round-trip.
        self._tts_failed_this_turn = False

    # ── configuration ────────────────────────────────────────────────────────
    def _read_config(self, config) -> None:
        si = getattr(config, "system_instruction", None)
        if si:
            self._system = si if isinstance(si, str) else str(si)

        decls: list = []
        for group in (getattr(config, "tools", None) or []):
            fd = (group.get("function_declarations") if isinstance(group, dict)
                  else getattr(group, "function_declarations", None))
            if fd:
                decls.extend(fd)

        self._declarations = schema.budget(
            decls,
            max_tools=self.caps.get("max_tools"),
            max_chars=self.caps.get("max_tool_chars"),
        )
        fmt = self.caps.get("tool_format")
        if not self.caps.get("tools") or not self._declarations:
            self._tools = None
        elif fmt == "prompt":
            # No native tool calling: the declarations become part of the
            # instructions and the reply is parsed. Less reliable than a real
            # tool API, and the engine says so through caps rather than
            # pretending the difference is not there.
            self._system = (self._system + "\n\n"
                            + schema.to_prompt(self._declarations)).strip()
            self._tools = None
        else:
            self._tools = schema.convert(self._declarations, fmt)

        kept, total = len(self._declarations), len(decls)
        if kept < total:
            self._log(f"SYS: {kept} of {total} tools declared "
                      f"({schema.payload_size(self._declarations):,} chars) — "
                      f"this model's budget.")

    def update_config(self, config) -> None:
        """Refresh prompt and tool declarations without replacing conversation history.

        This must be called on the asyncio loop that owns this engine. The
        generation already in flight keeps the tool schema it started with;
        subsequent requests use the new declarations. This lets enabling or
        disabling a skill take effect immediately in the local pipeline without
        throwing away the conversation.
        """
        self._bind_loop()
        self._read_config(config)

    def tool_names(self) -> list[str]:
        """What the model was actually offered. main.py uses this to decide what
        the assistant should be told it cannot do."""
        out = []
        for d in self._declarations:
            n = d.get("name") if isinstance(d, dict) else getattr(d, "name", "")
            if n:
                out.append(n)
        return out

    # ── history ──────────────────────────────────────────────────────────────
    def restore_history(self, messages) -> int:
        """Restore a small, text-only tail from this process after a reconnect.

        Tool-call payloads, tool results, images and incomplete trailing user
        turns are deliberately not replayed. Replaying an interrupted tool call
        could repeat a desktop side effect; a short completed text exchange is
        safer and still gives the model useful conversational context.
        """
        if self._history or self._gen is not None:
            raise RuntimeError("history can only be restored into a fresh pipeline")

        restored: list[dict[str, str]] = []
        for item in messages or ():
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip().lower()
            content = item.get("content")
            if role not in {"user", "assistant"} or not isinstance(content, str):
                continue
            content = content.strip()
            if not content:
                continue
            restored.append({"role": role, "content": content})

        # Keep only unambiguous user/assistant pairs. Older runtimes could
        # record two requests before one answer arrived; we cannot know which
        # request that answer belongs to, so discard the whole ambiguous cluster.
        completed: list[dict[str, str]] = []
        pending_user = None
        ambiguous = False
        for item in restored:
            if item["role"] == "user":
                if pending_user is None and not ambiguous:
                    pending_user = item
                else:
                    pending_user = None
                    ambiguous = True
            elif item["role"] == "assistant":
                if pending_user is not None:
                    completed.extend((pending_user, item))
                pending_user = None
                ambiguous = False
        restored = completed[-_MAX_RESTORED_HISTORY_MESSAGES:]

        total = sum(len(item["content"]) for item in restored)
        while restored and total > _MAX_RESTORED_HISTORY_CHARS:
            removed = restored.pop(0)
            total -= len(removed["content"])
            while restored and restored[0]["role"] != "user":
                removed = restored.pop(0)
                total -= len(removed["content"])

        self._history = restored
        return len(restored)

    def _messages(self) -> list[dict]:
        msgs = [{"role": "system", "content": self._system}] if self._system else []
        return msgs + self._trimmed()

    def _trimmed(self) -> list[dict]:
        """The tail of the conversation that fits the budget.

        Trimmed from the front, and never through the middle of an exchange: a
        tool result whose call has been trimmed away is an orphan that several
        servers reject outright, and a model that keeps the result without the
        request reads it as something the user said.
        """
        total, cut = 0, 0
        for i in range(len(self._history) - 1, -1, -1):
            total += len(json.dumps(self._history[i], ensure_ascii=False))
            if total > self._history_chars:
                cut = i + 1
                break
        if cut < len(self._history) and self._history[cut].get("role") == "tool":
            # The cut can land in the middle of a multi-tool response. If its
            # assistant request is immediately before the tool-result group,
            # move the boundary BACK to that request; otherwise discard the
            # orphaned results. Moving forward unconditionally would preserve
            # the assistant tool_calls while deleting the results it requested.
            group_start = cut
            while (group_start > 0
                   and self._history[group_start - 1].get("role") == "tool"):
                group_start -= 1
            preceding = group_start - 1
            if (preceding >= 0
                    and self._history[preceding].get("role") == "assistant"
                    and self._history[preceding].get("tool_calls")):
                cut = preceding
            else:
                while (cut < len(self._history)
                       and self._history[cut].get("role") == "tool"):
                    cut += 1

        if cut >= len(self._history) and self._history:
            # The newest message is the one the model must answer. If that
            # single message is larger than the entire budget, the old logic
            # trimmed it too and sent an empty conversation to the provider.
            # Keep the newest entry and trim only its oldest content, retaining
            # structural fields such as tool_call_id and name.
            start = len(self._history) - 1
            if self._history[start].get("role") == "tool":
                # A tool result without the assistant's matching tool-call
                # request is invalid chat history. Retain the whole latest
                # tool exchange as one unit when the result alone exceeds the
                # budget.
                while start >= 0 and self._history[start].get("role") == "tool":
                    start -= 1
                if start >= 0 and self._history[start].get("tool_calls"):
                    pass
                else:
                    start = len(self._history) - 1

            latest_messages = [dict(item) for item in self._history[start:]]
            latest = latest_messages[-1]
            content = latest.get("content")
            if isinstance(content, str):
                try:
                    budget = max(1, int(self._history_chars))
                except (TypeError, ValueError, OverflowError):
                    budget = _DEFAULT_HISTORY_CHARS
                empty = dict(latest)
                empty["content"] = ""
                overhead = sum(
                    len(json.dumps(item, ensure_ascii=False))
                    for item in latest_messages[:-1]
                ) + len(json.dumps(empty, ensure_ascii=False))
                marker = "[Earlier content truncated to fit the model context budget.]\n"
                available = max(1, budget - overhead - len(marker))
                if len(content) > available:
                    latest["content"] = marker + content[-available:]
            return latest_messages

        return self._history[cut:]

    # ── the four methods main.py calls ───────────────────────────────────────
    async def send_realtime_input(self, *, audio) -> None:
        """Microphone PCM. Buffered until the turn ends; recognised then.

        Nothing is sent anywhere while the user is still speaking. With no STT
        configured the bytes are dropped rather than accumulated, so text-only
        operation does not grow a buffer nobody will ever read.
        """
        if self._stt is None or self._closed:
            return
        data = _pcm_of(audio)
        if not data:
            return
        if not self.auto_turn:
            # PTT normally ends the buffer on key release. A stuck key or a
            # missed release must not let one session retain unbounded PCM.
            from . import audio as _a
            max_bytes = int(_a.MIC_RATE * _PTT_MAX_TURN_S) * _a.SAMPLE_WIDTH
            if self._mic_bytes + len(data) > max_bytes:
                if not self._mic_limit_reported:
                    self._mic_limit_reported = True
                    try:
                        self._log(
                            "SYS: Push-to-talk audio reached its "
                            f"{_PTT_MAX_TURN_S:g}-second buffer limit. "
                            "Release PTT to transcribe the captured audio; "
                            "later microphone frames are not being buffered."
                        )
                    except Exception:
                        pass
                return

        self._mic.append(data)
        self._mic_bytes += len(data)
        if self.auto_turn:
            await self._watch_for_turn_end(data)

    async def _watch_for_turn_end(self, frame: bytes) -> None:
        """Decide from the audio whether the user has finished speaking."""
        from . import audio as _a

        samples = _a.to_float32(frame)
        if samples.size == 0:
            return
        import numpy as np

        rms = float(np.sqrt(np.mean(samples * samples)))
        ms = samples.size / _a.MIC_RATE * 1000.0
        max_bytes = int(_a.MIC_RATE * _VAD_MAX_TURN_S) * _a.SAMPLE_WIDTH
        if self._mic_bytes >= max_bytes:
            # Check before the speech/quiet branches: continuous speech used to
            # return early forever and bypass the old maximum-turn check.
            self._reset_vad()
            await self.flush_microphone()
            return

        # The floor tracks downward quickly and upward slowly: a room that goes
        # quiet should be recognised at once, while one loud moment must not
        # raise the bar so far that the next sentence is inaudible to it.
        if rms < self._vad_floor:
            self._vad_floor = rms
        else:
            self._vad_floor += (rms - self._vad_floor) * 0.002

        threshold = max(self._vad_floor * _VAD_FLOOR_MARGIN, _VAD_ABSOLUTE_MIN)

        if rms >= threshold:
            self._vad_speech_ms += ms
            self._vad_quiet_ms = 0.0
            if self._vad_speech_ms >= _VAD_MIN_SPEECH_MS:
                self._vad_started = True
            return

        if not self._vad_started:
            # Nothing said yet. Do not let a long quiet stretch accumulate into
            # a buffer that will be transcribed as silence — keep only enough to
            # carry the leading consonant of whatever comes next.
            keep = int(_a.MIC_RATE * 0.3) * _a.SAMPLE_WIDTH
            while self._mic_bytes > keep and len(self._mic) > 1:
                self._mic_bytes -= len(self._mic.pop(0))
            self._vad_speech_ms = 0.0
            return

        self._vad_quiet_ms += ms
        if self._vad_quiet_ms >= _VAD_SILENCE_MS:
            self._reset_vad()
            await self.flush_microphone()

    def _reset_vad(self) -> None:
        self._vad_speech_ms = 0.0
        self._vad_quiet_ms = 0.0
        self._vad_started = False

    async def send_client_content(
        self, *, turns, turn_complete: bool = True,
        heard_text: Optional[str] = None,
    ) -> None:
        """Queue a turn without interleaving it with an active assistant answer.

        Chat APIs require an ordered message list. A second user message must
        not enter history before the first answer and any tool round-trips end.
        """
        if self._closed:
            raise RuntimeError("conversation session closed before the turn could start")
        parts = (turns or {}).get("parts") if isinstance(turns, dict) else None
        content = self._to_content(parts or [])
        if content in ("", []):
            return

        # Serialise all submitters, not just their event wait. An Event wakes
        # every waiter at once; without this lock they can all append a user
        # message before the first generation gets a chance to claim the turn.
        async with self._turn_submit_lock:
            await self._turn_idle.wait()
            if self._closed:
                raise RuntimeError("conversation session closed before the queued turn could start")
            self._turn_idle.clear()
            self._active_turn_start = len(self._history)
            self._history.append({"role": "user", "content": content})
            if heard_text:
                # Only actual microphone or typed input is surfaced as "You:".
                # System alerts, screenshots and proactive messages remain internal.
                await self._emit(Msg.heard(str(heard_text)))

            self._tts_failed_this_turn = False
            self._done_calls.clear()
            self._rounds = 0
            self._queue_generation()

    async def send_text(self, text: str) -> None:
        """Submit typed text through the same ordered transcript path as speech."""
        message = str(text or "").strip()
        if not message:
            return
        await self.send_client_content(
            turns={"role": "user", "parts": [{"text": message}]},
            heard_text=message,
        )

    def _schedule_client_content(self, *, turns, heard_text: Optional[str] = None) -> None:
        """Schedule recognised speech without blocking the microphone pump."""
        task = asyncio.create_task(
            self.send_client_content(turns=turns, heard_text=heard_text)
        )
        self._send_tasks.add(task)

        def finished(done):
            self._send_tasks.discard(done)
            if done.cancelled():
                return
            try:
                done.result()
            except Exception as exc:
                self._report("queued conversation input", self._llm, exc)

        task.add_done_callback(finished)

    async def send_tool_response(self, *, function_responses) -> None:
        """Tool results. Returns immediately — see the module docstring."""
        if self._closed:
            return
        self._bind_loop()
        accepted_names: list[str] = []
        accepted = 0
        for fr in function_responses or []:
            call_id = str(getattr(fr, "id", "") or "").strip()
            supplied_name = str(getattr(fr, "name", "") or "").strip()
            payload = getattr(fr, "response", None)
            if isinstance(payload, dict) and "result" in payload:
                payload = payload["result"]

            if not call_id:
                self._log(
                    "SYS: Ignored a tool result without its call ID; "
                    "it cannot be matched safely to an active request."
                )
                continue

            if call_id in self._interrupted_tool_ids:
                self._interrupted_tool_ids.discard(call_id)
                self._pending_sigs.pop(call_id, None)
                self._log(
                    f"SYS: {supplied_name or 'A tool'} finished after its turn was "
                    "interrupted; the late result was not attached to a later "
                    "conversation turn."
                )
                continue

            # Only accept a result for a call this engine actually issued and
            # is still waiting for. Unknown, duplicate and stale IDs must not
            # become orphan tool messages or wake a fresh model generation.
            name = self._awaiting.get(call_id)
            if name is None:
                self._log(
                    f"SYS: Ignored an untracked or duplicate tool result "
                    f"({call_id[:48]}); no active call is waiting for it."
                )
                continue

            if supplied_name and supplied_name != name:
                self._log(
                    f"SYS: Tool result name mismatch for {call_id[:48]}; "
                    f"kept the original call name '{name}'."
                )

            sig = self._pending_sigs.pop(call_id, "")
            if sig:
                self._done_calls[sig] = _stringify(payload)
            self._history.append({
                "role": "tool",
                "tool_call_id": call_id,
                "name": name,
                "content": _stringify(payload),
            })
            self._awaiting.pop(call_id, None)
            accepted += 1
            accepted_names.append(name)

        if accepted:
            started = self._timing.get("tool_at")
            if started:
                self._tick("tools", time.monotonic() - started)
                self._timing["tool_names"] = ", ".join(sorted(set(accepted_names)))

        # Continue only when this batch actually completed one or more calls
        # owned by the current turn, and every call in that turn has a result.
        # Late, unknown, missing-ID and duplicate responses are inert.
        if accepted and not self._awaiting:
            self._start_generation()

    async def receive(self) -> AsyncIterator[Msg]:
        self._bind_loop()
        while True:
            msg = await self._queue.get()
            if msg is None:
                return
            yield msg

    def _bind_loop(self) -> asyncio.AbstractEventLoop:
        """Remember the loop that owns this engine's tasks and queue."""
        loop = asyncio.get_running_loop()
        self._loop = loop
        return loop

    async def close(self) -> None:
        """Stop the current generation and release the receive iterator."""
        self._bind_loop()
        self._closed = True
        self._turn_idle.set()
        for task in tuple(self._send_tasks):
            task.cancel()
        if self._gen and not self._gen.done():
            self._gen.cancel()
        await self._queue.put(None)

    async def warmup(self) -> None:
        """Prepare HEARING and SPEAKING before the first conversation turn.

        Providers are warmed concurrently because speech recognition and speech
        synthesis do not depend on each other. Explicit failure removes only the
        affected runtime capability; typed conversation and the other audio part
        remain available.
        """
        parts = (
            ("stt", "HEARING", self._stt),
            ("tts", "SPEAKING", self._tts),
        )

        async def prepare_one(slot: str, label: str, part):
            warm = getattr(part, "warmup", None) if part is not None else None
            if not callable(warm):
                return None
            try:
                return await warm(self._log)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return exc

        results = await asyncio.gather(
            *(prepare_one(slot, label, part) for slot, label, part in parts),
            return_exceptions=True,
        )
        for (slot, label, part), result in zip(parts, results):
            if part is None or not callable(getattr(part, "warmup", None)):
                continue

            if isinstance(result, asyncio.CancelledError):
                raise result
            failure = isinstance(result, BaseException) or result is False
            if not failure:
                continue

            if slot == "stt":
                self.caps["audio_in"] = False
                # Do not later transcribe audio buffered while the recogniser
                # was still loading or after its warm-up failed.
                self._mic.clear()
                self._mic_bytes = 0
                self._mic_limit_reported = False
                self._reset_vad()
            else:
                self.caps["audio_out"] = False

            if isinstance(result, BaseException):
                self._report(f"{label} warm-up", part, result)

            detail = (
                "Typed requests still work; microphone capture is disabled. "
                "Check HEARING and run TEST."
                if slot == "stt"
                else "Written replies remain available. Check SPEAKING and run TEST."
            )
            reason = (
                f" ({type(result).__name__}: {str(result)[:120]})"
                if isinstance(result, BaseException) else ""
            )
            self._log(f"ERR: {label} is not ready{reason}. {detail}")

    # ── interruption ─────────────────────────────────────────────────────────
    def interrupt(self) -> None:
        """Stop generation safely from the Qt thread or the asyncio loop.

        main.py can invoke this from a UI/hotkey callback. Task.cancel() is not
        thread-safe, so state changes are marshalled to the loop that owns the
        task. A terminal event is queued too, allowing main.py to clear its
        interrupted-turn flag and resume listening.
        """
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop is loop:
            self._interrupt_on_loop()
        else:
            try:
                loop.call_soon_threadsafe(self._interrupt_on_loop)
            except RuntimeError:
                # The owning loop may have started shutting down.
                return

    def _finish_interrupted_turn(self) -> None:
        """Close an interrupted request before allowing the next one to start."""
        if self._active_turn_start is not None and not self._closed:
            note = "The previous assistant turn was interrupted before it completed."
            self._history.append({"role": "assistant", "content": note})
            self._active_turn_start = None
        self._turn_idle.set()

    def _interrupt_on_loop(self) -> None:
        """Cancel provider work and close the current UI turn on its loop."""
        if self._closed:
            return
        active = bool(self._gen and not self._gen.done())
        if active:
            self._gen.cancel()
        # Tools already dispatched are not force-killed. Their late results are
        # logged but excluded from a later turn's chat history.
        self._interrupted_tool_ids.update(self._awaiting)
        self._awaiting.clear()
        self._followup = False
        if not active:
            self._finish_interrupted_turn()
        self._queue.put_nowait(Msg.turn_end())

    # ── generation ───────────────────────────────────────────────────────────
    def _queue_generation(self) -> None:
        """Start the next request after the preceding task has fully yielded."""
        self._bind_loop()
        self._turn_idle.clear()
        self._start_generation()

    def _start_generation(self) -> None:
        """Continue after tool results without cancelling the call-emitting task."""
        self._bind_loop()
        previous = self._gen
        current = asyncio.current_task()
        self._turn_idle.clear()

        if previous and not previous.done() and previous is not current:
            # A fast tool can return before the task that emitted Msg.calls has
            # quite returned. Wait for that task to finish naturally; cancelling
            # it here would look exactly like a user interrupt and poison the
            # conversation with an interruption marker.
            self._gen = asyncio.create_task(self._generate_after(previous))
        else:
            self._gen = asyncio.create_task(self._generate())

    async def _generate_after(self, previous: asyncio.Task) -> None:
        """Wait for the previous task to yield, then run the queued generation."""
        try:
            await previous
        except asyncio.CancelledError:
            current = asyncio.current_task()
            # Cancellation of the previous turn (for example, the user pressing
            # stop) is a boundary the queued request may safely follow. A cancel
            # directed at this waiting task means the queued request itself was
            # interrupted and must not be run.
            if current is not None and current.cancelling():
                if not self._closed:
                    self._finish_interrupted_turn()
                else:
                    self._turn_idle.set()
                raise
        if not self._closed:
            await self._generate()

    async def _generate(self) -> None:
        said: list[str] = []
        calls: list[FunctionCall] = []
        t0 = time.monotonic()
        first_word = None
        thinking = _ReasoningFilter()
        pending = ""            # visible text not yet a whole sentence
        try:
            async for ev in self._llm.chat(self._messages(), self._tools):
                if ev.get("text"):
                    visible = thinking.feed(ev["text"])
                    if visible and first_word is None:
                        first_word = time.monotonic() - t0
                    pending += visible
                    # Emit and speak a SENTENCE at a time — never a fragment.
                    #
                    # main.py joins transcript pieces with a space, because
                    # Gemini Live sends whole phrases. A chat API sends tokens,
                    # so emitting them as they arrive produced
                    # "Hel lo ! How c an I assis t y ou today?" in the activity
                    # log. Sentences join back together correctly, and they are
                    # also the unit the voice synthesises, so speech now starts
                    # at the first full stop instead of at the end of the reply.
                    ready, pending = _take_sentences(pending)
                    for sentence in ready:
                        said.append(sentence)
                        await self._emit(Msg.said(sentence))
                        await self._speak(sentence)
                if ev.get("tool_calls"):
                    calls.extend(ev["tool_calls"])

            pending += thinking.flush()
            if pending.strip():
                said.append(pending.strip())
                if first_word is None:
                    first_word = time.monotonic() - t0
                await self._emit(Msg.said(pending.strip()))
                await self._speak(pending.strip())
            if thinking.hid:
                self._timing["thought"] = thinking.hid

            text = "".join(said)

            # A prompt-mode model answers with JSON instead of a tool-call field.
            if not calls and self.caps.get("tool_format") == "prompt":
                parsed = _parse_prompt_call(text, set(self.tool_names()))
                if parsed:
                    calls, text = [parsed], ""

            if calls:
                self._rounds += 1

                # A call this turn has already made is answered from what it
                # returned the first time. It never reaches main.py, so the
                # application is never launched twice — which is the difference
                # between a wasted round trip and four copies of WhatsApp.
                fresh, repeats = [], []
                for c in calls:
                    if _signature(c) in self._done_calls:
                        repeats.append(c)
                    else:
                        fresh.append(c)

                if repeats:
                    names = ", ".join(sorted({c.name for c in repeats}))
                    self._log(f"SYS: {names} was already done this turn - "
                              f"reusing the result instead of running it again.")
                    for c in repeats:
                        self._history.append({
                            "role": "assistant", "content": None,
                            "tool_calls": [{"id": c.id, "type": "function",
                                            "function": {"name": c.name,
                                                         "arguments": json.dumps(c.args)}}]})
                        self._history.append({
                            "role": "tool", "tool_call_id": c.id, "name": c.name,
                            "content": self._done_calls[_signature(c)]})

                if self._rounds > _MAX_TOOL_ROUNDS:
                    # Wandering rather than converging. Stop asking for tools
                    # and make it answer with what it has.
                    self._log(f"SYS: stopping after {_MAX_TOOL_ROUNDS} tool "
                              f"rounds - answering with what it has.")
                    self._history.append({
                        "role": "user",
                        "content": ("Do not call any more tools. Answer now, "
                                    "briefly, using what the tools already "
                                    "returned.")})
                    fresh = []

                if not fresh:
                    # Everything was a repeat, or the cap was reached: go
                    # straight back to the model rather than emitting nothing
                    # and leaving the turn open for ever.
                    self._start_generation()
                    return

                calls = fresh
                for c in calls:
                    self._done_calls.setdefault(_signature(c), "")

                entry: dict[str, Any] = {"role": "assistant", "content": text or None,
                                         "tool_calls": [
                                             {"id": c.id, "type": "function",
                                              "function": {"name": c.name,
                                                           "arguments": json.dumps(c.args)}}
                                             for c in calls]}
                self._history.append(entry)
                self._awaiting = {c.id: c.name for c in calls}
                self._pending_sigs = {c.id: _signature(c) for c in calls}
                # Say the acknowledgement before running the tool.
                #
                # A model that is about to use a tool usually says something
                # first — "one moment", "opening it now" — and this used to
                # return without speaking it. The words reached the log and the
                # avatar's mouth and never reached the speakers, so the
                # assistant appeared to mouth a sentence in silence and then go
                # quiet for however long the tool took. That short reply is the
                # whole point of the instant-acknowledgement behaviour; it is
                # worth more here than anywhere else, because a tool call is
                # exactly when the wait is long enough to need one.
                self._tick("llm", time.monotonic() - t0, first_word, text)
                # Already spoken, sentence by sentence, as it arrived.
                self._timing["tool_at"] = time.monotonic()
                await self._emit(Msg.calls(calls))
                # No turn_end here: the turn continues once the results arrive.
                # Emitting one would make main.py log a half-finished answer as
                # if it were the whole reply.
                return

            if not text:
                text = "I couldn't produce a response for that request. Please try again."
                await self._emit(Msg.said(text))
                await self._speak(text)

            self._tick("llm", time.monotonic() - t0, first_word, text)
            self._history.append({"role": "assistant", "content": text})
            self._active_turn_start = None

            self._log(f"SYS: replied in {time.monotonic() - t0:.1f}s")
            self._print_timing()
            await self._emit(Msg.turn_end())
            if self._followup:
                # Something was injected while this answer was being produced.
                self._followup = False
                self._gen = asyncio.create_task(self._generate())
            else:
                self._turn_idle.set()

        except asyncio.CancelledError:
            if not self._closed:
                self._finish_interrupted_turn()
            else:
                self._turn_idle.set()
            raise
        except Exception as e:
            # A failed generation must still end the turn. Without this the UI
            # sits in THINKING for ever and the stall watchdog reconnects an
            # engine whose only problem was one bad request.
            self._report("the language model", self._llm, e)
            failure = _failure_line("the language model", e)
            if self._active_turn_start is not None:
                self._history.append({"role": "assistant", "content": failure})
                self._active_turn_start = None
            await self._emit(Msg.said(failure))
            await self._emit(Msg.turn_end())
            self._turn_idle.set()

    async def _speak(self, text: str) -> None:
        if (
            self._tts is None
            or self._tts_failed_this_turn
            or not self.caps.get("audio_out", False)
        ):
            return
        text = _speakable(text)
        if not text.strip():
            return
        from . import audio as _a

        t0 = time.monotonic()
        first = None
        total = 0
        produced_audio = False
        # The language the user was heard speaking, handed to a voice that has
        # one per language. A voice that does not take the argument never sees
        # it — this is the only place that knows both halves.
        kwargs = {}
        language = getattr(self._stt, "detected_language", "")
        if language and _accepts_language(self._tts):
            kwargs["language"] = language
        try:
            async for pcm in self._tts.speak(text, **kwargs):
                if pcm:
                    produced_audio = True
                    if first is None:
                        first = time.monotonic() - t0
                    total += len(pcm)
                    await self._emit(Msg.audio(pcm))
            if not produced_audio:
                raise RuntimeError(
                    "the selected speech provider returned no audio for this reply"
                )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # Speech failing is NOT the model failing, and saying so was wrong
            # in a way that cost real time: with a broken voice the assistant
            # reported "I could not reach the model", which sent the search to
            # the language model — the one part that was working.
            self._tts_failed_this_turn = True
            self._report("the voice", self._tts, e)
            # Keep the assistant's actual answer intact. A diagnostic sentence
            # in Msg.said used to be concatenated onto that answer, producing
            # output such as "Hello.I couldn't speak this reply..." and making
            # the model appear confused. The provider error and repair hint
            # belong in the status log, not in the conversation transcript.
            self._log(
                "SYS: SPEAKING failed; the written reply is still available. "
                "Check ENGINE & PROVIDERS under SPEAKING and run TEST."
            )
            return

        # Accumulated rather than assigned: a turn that calls a tool speaks
        # twice, and the report should show what the voice cost for the whole
        # turn rather than for whichever half finished last.
        t = self._timing
        t["tts"] = t.get("tts", 0.0) + (time.monotonic() - t0)
        if t.get("tts_first") is None:
            t["tts_first"] = first
        # Seconds of sound produced, from the byte count: 16-bit mono at the
        # speaker's rate. Worth printing next to the time it took, because
        # "1.5s to make 2.1s of speech" and "1.5s to make 0.2s" are opposite
        # situations that a duration on its own cannot tell apart.
        t["spoke_s"] = t.get("spoke_s", 0.0) + (
            total / float(_a.SPEAKER_RATE * _a.SAMPLE_WIDTH))

    # ── where the seconds went ───────────────────────────────────────────────
    # A local pipeline is three services in series, and when a turn takes
    # nineteen seconds the only useful question is which of them took them. From
    # the outside all three look identical: silence.
    #
    # Printed to the console, never to the activity log — it is diagnostic
    # output, and the log is something the user reads. Set MARK_NO_TIMING=1 to
    # silence it.
    def _tick(self, key: str, value, first=None, text: str = "") -> None:
        t = self._timing
        t[key] = t.get(key, 0.0) + float(value or 0.0)
        if first is not None and t.get(f"{key}_first") is None:
            t[f"{key}_first"] = first
        if text:
            t["chars"] = t.get("chars", 0) + len(text)

    def _print_timing(self) -> None:
        import os

        if os.environ.get("MARK_NO_TIMING"):
            self._timing = {}
            return
        t, self._timing = self._timing, {}
        if not t:
            return

        def row(label: str, secs, detail: str) -> str:
            bar = "#" * min(30, int((secs or 0) * 2))
            return f"[Pipeline]   {label:<7}{(secs or 0):>7.2f}s  {bar:<30}  {detail}"

        lines = ["[Pipeline] -- turn " + "-" * 52]
        total = 0.0
        if "stt" in t:
            total += t["stt"]
            lines.append(row("hear", t["stt"],
                             f"{t.get('heard_s', 0):.1f}s of speech"
                             f"  |  {_name_of(self._stt)}"))
        if "llm" in t:
            total += t["llm"]
            first = t.get("llm_first")
            detail = (f"first word {first:.2f}s  |  " if first else "")
            hidden = t.get("thought", 0)
            lines.append(row("think", t["llm"],
                             f"{detail}{t.get('chars', 0)} chars"
                             + (f"  |  {hidden} thought (hidden)" if hidden else "")
                             + f"  |  {_name_of(self._llm)}"))
        if "tools" in t:
            total += t["tools"]
            lines.append(row("tools", t["tools"], t.get("tool_names", "")))
        if "tts" in t:
            total += t["tts"]
            first = t.get("tts_first")
            detail = (f"first sound {first:.2f}s  |  " if first else "")
            lines.append(row("speak", t["tts"],
                             f"{detail}{t.get('spoke_s', 0):.1f}s of audio"
                             f"  |  {_name_of(self._tts)}"))
        lines.append("[Pipeline]   " + "-" * 68)
        lines.append(f"[Pipeline]   {'total':<7}{total:>7.2f}s")
        _console("\n".join(lines))

    # ── saying what actually broke ───────────────────────────────────────────
    def _report(self, what: str, provider, exc: Exception) -> None:
        """Name the part, name the address, and put the traceback on the console.

        Two faults are being fixed here at once, both found by trying to debug a
        real failure from the activity log alone:

        THE LOG DID NOT SAY WHICH PART. Three services can fail in a local
        pipeline — recognition, the model, the voice — and every one of them
        produced the same "ConnectError: All connection attempts failed". That
        sentence names no host, so it cannot be acted on: it is equally
        consistent with Ollama being down and with ElevenLabs being unreachable.

        THE CONSOLE SAID NOTHING AT ALL. Everything here went to the activity
        log and nowhere else, so the terminal — where a person debugging this
        actually looks, and where main.py prints every other failure with a
        traceback — stayed empty.
        """
        import traceback

        where = _target_of(provider)
        detail = " ".join(str(exc).split())[:160] or exc.__class__.__name__
        self._log(f"SYS: {what} failed{f' ({where})' if where else ''} - "
                  f"{type(exc).__name__}: {detail}")
        _console(f"[Pipeline] {what} failed"
                 f"{f' at {where}' if where else ''}: "
                 f"{type(exc).__name__}: {detail}")
        traceback.print_exception(type(exc), exc, exc.__traceback__)

    async def _emit(self, msg: Msg) -> None:
        if not self._closed:
            await self._queue.put(msg)

    # ── conversion ───────────────────────────────────────────────────────────
    def _to_content(self, parts: list) -> Any:
        from .llm_openai import parts_to_openai
        content = parts_to_openai(parts)
        if isinstance(content, list) and not self.caps.get("vision"):
            # The model cannot see. Keep the words rather than sending an image
            # the endpoint will reject, and say what was dropped — silently
            # losing a screenshot makes the assistant look like it ignored the
            # question.
            kept = [p["text"] for p in content if p.get("type") == "text"]
            dropped = len(content) - len(kept)
            if dropped:
                kept.append(f"[an image was attached; this model cannot see "
                            f"images, so it was not included]")
            return "\n".join(kept)
        return content

    # ── speech recognition, at the end of a turn ─────────────────────────────
    async def flush_microphone(self, sample_rate: int = 16000) -> str:
        """Recognise what has been buffered and start a turn with it.

        Called by whatever decides a turn has ended — push-to-talk releasing,
        or voice activity detection. Kept separate from `send_realtime_input`
        because those two decisions belong to different parts of the app, and
        the engine should not be the thing guessing when someone stopped
        talking.
        """
        if (
            self._stt is None
            or not self.caps.get("audio_in", False)
            or not self._mic
        ):
            return ""
        pcm, self._mic, self._mic_bytes = b"".join(self._mic), [], 0
        self._mic_limit_reported = False
        from . import audio as _a

        self._timing = {"heard_s": _a.duration_s(pcm, sample_rate)}
        t0 = time.monotonic()
        try:
            text = (await self._stt.transcribe(pcm, sample_rate)).strip()
        except Exception as e:
            self._report("speech recognition", self._stt, e)
            return ""
        self._timing["stt"] = time.monotonic() - t0
        if text:
            # Keep the microphone pump responsive while this input waits behind
            # an active answer. Its transcript is emitted when the turn starts.
            self._schedule_client_content(
                turns={"role": "user", "parts": [{"text": text}]},
                heard_text=text,
            )
        elif self._timing.get("heard_s", 0.0) >= 0.25:
            # A long enough recording reached recognition but produced no words.
            # Silence is not a user request, so do not ask the LLM to guess. Give
            # the person a concrete diagnostic instead of leaving the HUD silent.
            try:
                self._log(
                    "SYS: I couldn't recognise any words in that recording. "
                    "Check the microphone level/device, speak closer, or try "
                    "holding push-to-talk until you finish."
                )
            except Exception:
                pass
        return text


# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────
class _ReasoningFilter:
    """Removes a reasoning model's private thinking from what gets said.

    WHY THIS IS NOT OPTIONAL FOR LOCAL MODELS
        The models people actually run at home — qwen3, deepseek-r1, and every
        distill of them — think out loud before answering, inside
        `<think>...</think>`. Several servers pass that straight through as
        ordinary content.

        Without this the assistant reads its own reasoning aloud: half a minute
        of "the user is greeting me, I should respond warmly, let me consider..."
        spoken in full, before the greeting. It also lands in the activity log,
        the session summary and the avatar's mouth, and it is stored in the
        conversation history where it costs context on every later turn.

    WHY IT IS A FILTER AND NOT A REGEX
        The text arrives in stream chunks, and a tag is regularly split across
        two of them — "<thi" then "nk>". A pattern applied per chunk sees
        neither. So the tail of each chunk is held back until it is long enough
        to be sure it is not the beginning of a tag.
    """

    _OPEN = ("<think>", "<thinking>", "<reasoning>")
    _CLOSE = ("</think>", "</thinking>", "</reasoning>")
    _HOLD = max(len(t) for t in _OPEN + _CLOSE)

    def __init__(self) -> None:
        self._buf = ""
        self._inside = False
        self.hid = 0            # characters removed, for the timing report

    def feed(self, chunk: str) -> str:
        """Whatever of `chunk` is safe to say out loud."""
        self._buf += chunk
        out = []
        while True:
            if self._inside:
                idx, tag = _first_of(self._buf, self._CLOSE)
                if idx < 0:
                    break
                self.hid += idx + len(tag)
                self._buf = self._buf[idx + len(tag):]
                self._inside = False
                continue
            idx, tag = _first_of(self._buf, self._OPEN)
            if idx < 0:
                break
            out.append(self._buf[:idx])
            self._buf = self._buf[idx + len(tag):]
            self._inside = True

        # Hold back enough characters to recognise a tag that is still arriving,
        # WHETHER OR NOT we are inside a block.
        #
        # The first version cleared the buffer outright while inside, on the
        # reasoning that all of it was hidden anyway. It is — but the tail of it
        # may be the first half of the CLOSING tag, and dropping that means the
        # block never ends and the entire rest of the answer is swallowed.
        # Measured against a stream split character by character, the whole reply
        # disappeared.
        keep = self._HOLD - 1
        if self._inside:
            if len(self._buf) > keep:
                self.hid += len(self._buf) - keep
                self._buf = self._buf[-keep:]
            return "".join(out)

        if len(self._buf) > keep:
            out.append(self._buf[:-keep])
            self._buf = self._buf[-keep:]
        return "".join(out)

    def flush(self) -> str:
        """The tail, once the stream has ended."""
        if self._inside:
            # An unterminated block. Dropping it is right: it is reasoning that
            # never reached a conclusion, and saying it is worse than silence.
            self.hid += len(self._buf)
            self._buf = ""
            return ""
        tail, self._buf = self._buf, ""
        return tail


def _first_of(text: str, tags) -> tuple:
    """The earliest of several tags in `text`, as (index, tag)."""
    best, found = -1, ""
    for tag in tags:
        i = text.find(tag)
        if i >= 0 and (best < 0 or i < best):
            best, found = i, tag
    return best, found


# The same two rules the voice uses to split — a space is required after `.!?`
# so version numbers survive, and not after the CJK, Arabic and Devanagari
# stops, which are not written with one.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|(?<=[。！？؟۔।])\s*")


# Characters that belong in writing but not in speech.
#
# A model ends a friendly sentence with an emoji, and espeak — which is what
# Piper and every system voice phonemise with — has a NAME for each one. So
# "How can I help? 😊" is read out as "How can I help? smiling face with
# smiling eyes", which is both absurd and, at three seconds, longer than the
# sentence it decorates.
#
# Removed on the way to the voice ONLY. The emoji stays in the activity log and
# in the conversation history, because the model did write it and the person
# reading the log should see what was written.
#
# Ranges, not a list: a list of emoji is out of date the year it is written, and
# this has to work for whatever the model reaches for.
# EVERY RANGE HERE IS NARROW ON PURPOSE, AND THAT IS THE WHOLE LESSON.
#
# The first version ended with the range U+24C2-U+1F251, which is what most
# "strip emoji" snippets use. It spans a hundred and twenty thousand code
# points - including all of CJK. Tested with one Japanese sentence, it removed
# the sentence:
#
#     '日本語も大丈夫です。'  ->  ''
#
# An assistant that falls silent in Japanese, Chinese and Korean, in the name of
# not reading an emoji aloud. Nothing but a multilingual test would have caught
# it, and a range copied without checking is exactly how a project written in
# one language quietly breaks in every other.
_UNSPEAKABLE = re.compile(
    "["
    "🀀-🫿"     # emoji, pictographs, flags, skin tones
    "☀-➿"     # misc symbols and dingbats
    "←-⇿"     # arrows
    "⬀-⯿"     # shapes and more arrows
    "︀-️"     # variation selectors
    "‍"                 # zero-width joiner, which welds them together
    "™ℹ⁉‼"   # tm, info, !?, !!
    "]+", flags=re.UNICODE)


def _signature(call) -> str:
    """What makes two tool calls the same request.

    Name plus arguments, with the arguments sorted so key order cannot make an
    identical call look new. The call id is deliberately NOT part of it — the
    model issues a fresh id every time it repeats itself, which is exactly the
    case this exists to catch."""
    try:
        args = json.dumps(call.args or {}, sort_keys=True, ensure_ascii=False)
    except Exception:
        args = str(getattr(call, "args", ""))
    return f"{call.name}({args})"


def _speakable(text: str) -> str:
    """What is left of a reply once the parts a voice cannot say are gone."""
    cleaned = _UNSPEAKABLE.sub(" ", text or "")
    # Collapse the gaps the removal leaves, without touching line structure.
    return re.sub(r"[ 	]{2,}", " ", cleaned).strip()


def _take_sentences(buf: str) -> tuple:
    """(complete sentences, whatever is left over).

    Only complete ones are returned, so a sentence is never emitted twice and a
    half-formed one is never spoken. A buffer that has grown long without any
    punctuation at all — which happens, in several languages — is released at
    the last space rather than held for ever."""
    out = []
    while True:
        m = _SENTENCE_END.search(buf)
        if not m:
            break
        piece = buf[:m.end()].strip()
        if piece:
            out.append(piece)
        buf = buf[m.end():]
    if len(buf) > 320:
        cut = buf.rfind(" ", 0, 320)
        if cut > 0:
            out.append(buf[:cut].strip())
            buf = buf[cut:].lstrip()
    return out, buf


def _accepts_language(tts) -> bool:
    """Whether this voice can be told what language to speak.

    Asked rather than assumed, because the three voices differ and all three are
    valid: ElevenLabs detects it from the text itself, the system voice cannot
    change language at all, and Piper has one model per language and needs to be
    told. Introspection keeps that a property of each provider rather than a
    list kept here that goes stale."""
    import inspect
    try:
        return "language" in inspect.signature(tts.speak).parameters
    except Exception:
        return False


def _console(text: str) -> None:
    """Print, on a console that may not be able to spell.

    THIS PROJECT HAS ALREADY BEEN KILLED BY THIS ONCE. A status line carrying an
    emoji raised UnicodeEncodeError on a non-UTF-8 console - cp1254 on a Turkish
    Windows, cp1251 on a Russian one, cp932 on a Japanese one - and because the
    print sat outside the tool's own try/except it escaped into the receive loop
    and took the session down. Mark LV fixed that occurrence.

    The first version of the timing report brought it straight back, with
    box-drawing characters, and made it worse: this print sits INSIDE
    `_generate`'s try, so the failure was caught and reported as "the language
    model failed". A diagnostic that blames the wrong component is worse than no
    diagnostic, and it was the tests that noticed rather than a user.

    So the report is ASCII, and this is the second line of defence - an
    exception's own text can contain any character at all.
    """
    try:
        print(text)
    except Exception:
        try:
            enc = getattr(sys.stdout, "encoding", None) or "ascii"
            print(text.encode(enc, "replace").decode(enc, "replace"))
        except Exception:
            pass                # a message is never worth an exception


def _name_of(provider) -> str:
    """What to call a provider in a timing line — the model or voice actually in
    use, because "think 16.2s" is only actionable once you know which model."""
    if provider is None:
        return "none"
    # `last_voice` first: a language-following voice picks per turn, and the
    # report has to name what actually spoke rather than what was configured.
    for attr in ("last_voice", "model", "model_name", "voice"):
        value = getattr(provider, attr, "")
        if value:
            extra = ""
            if getattr(provider, "device", ""):
                extra = f"/{provider.device}"
            return f"{value}{extra}"
    engine = getattr(provider, "_engine", "")
    return str(engine) if engine else provider.__class__.__name__


def _target_of(provider) -> str:
    """Where a provider was pointed, for an error message that can be acted on.

    "All connection attempts failed" is httpx's wording and it names no host, so
    on its own it cannot tell anybody whether their local server is down or a
    hosted one is unreachable. The provider knows; it just was not being asked.
    """
    for attr in ("base", "base_url", "endpoint"):
        value = getattr(provider, attr, "")
        if value:
            return str(value)
    for attr in ("voice_id", "model", "model_name"):
        value = getattr(provider, attr, "")
        if value:
            return str(value)
    return provider.__class__.__name__ if provider is not None else ""


def _failure_line(what: str, exc: Exception) -> str:
    """What the assistant SAYS when a part of itself is broken.

    Spoken out loud, so it is a sentence rather than a stack trace — but it says
    which part, because "please try again" on a server that is not running is
    advice that cannot work and wastes the listener's time."""
    name = type(exc).__name__.lower()
    if "connect" in name or "timeout" in name:
        return (f"I could not reach {what}. It looks like the server is not "
                f"running or the address is wrong — the details are in the log.")
    return f"Something went wrong with {what}. The details are in the log."


def _pcm_of(audio: Any) -> bytes:
    """The raw samples out of whatever `send_realtime_input` was handed.

    THIS IS WHERE THE ENGINE FIRST MET THE REAL CALLER AND LOST.
        main.py sends `audio=types.Blob(data=..., mime_type=...)` — an SDK
        object, because that is what the Live API wants. Every test here had
        passed a plain dict, so the engine read a dict, got a Blob, took `len()`
        of it, and raised.

        That exception is not survivable where it happens: `_send_realtime` is a
        member of the session's TaskGroup, so one TypeError cancels the receive
        loop, the microphone, playback and every monitor with it, and the connect
        loop starts over. The symptom is an assistant that reconnects every few
        seconds, reloads its speech model each time, and comes back asleep — with
        nothing in the log to say why.

        The lesson is not "handle Blob". It is that a contract written against
        the caller has to be tested against the caller.
    """
    if audio is None:
        return b""
    if isinstance(audio, (bytes, bytearray, memoryview)):
        return bytes(audio)
    if isinstance(audio, dict):
        return bytes(audio.get("data") or b"")
    data = getattr(audio, "data", None)          # types.Blob and anything like it
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    if isinstance(data, str):
        # Some SDK paths carry base64 rather than raw bytes.
        import base64
        try:
            return base64.b64decode(data)
        except Exception:
            return b""
    return b""


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content
                         if isinstance(p, dict) and p.get("type") == "text").strip()
    return ""


def _stringify(value: Any) -> str:
    """A tool's result, as the string a chat API expects."""
    if isinstance(value, str):
        return value
    if value is None:
        return "ok"
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        return str(value)


def _parse_prompt_call(text: str, known: set[str]) -> Optional[FunctionCall]:
    """A tool call out of a prompt-mode model's reply.

    The model was asked for {"tool": ..., "args": {...}} and nothing else, and
    it will often wrap it in a code fence or a sentence anyway. The name is
    checked against the tools actually declared: a model that invents one is
    answering, not calling, and the reply should reach the user as words.
    """
    if not text or "{" not in text:
        return None
    chunk = text[text.find("{"):text.rfind("}") + 1]
    try:
        obj = json.loads(chunk)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    name = str(obj.get("tool") or obj.get("name") or "").strip()
    if name not in known:
        return None
    args = obj.get("args") if isinstance(obj.get("args"), dict) else {}
    return FunctionCall(id=f"call_{name}", name=name, args=args)


def _make(cfg: dict) -> PipelineEngine:
    """Built from the ids stored in the panel, resolved through the registry."""
    from memory.config_manager import get_provider_config
    from . import registry

    def part(slot: str):
        pid = str(cfg.get(slot) or "").strip()
        return registry.build(pid, get_provider_config(pid)) if pid else None

    llm = part("llm")
    if llm is None:
        raise RuntimeError("the pipeline engine needs a language model")
    return PipelineEngine(llm, part("stt"), part("tts"),
                          config=cfg.get("live_config"), log=cfg.get("log"))


PROVIDER = {
    "id": "pipeline",
    "kind": "engine",
    "label": "Local pipeline",
    "hint": "Speech recognition, a language model and speech synthesis, assembled",
    "requires": (),
    "needs": (),        # its parts are chosen in the panel, not typed in
    "caps": {},         # taken from whatever fills its slots
    "factory": _make,
}
