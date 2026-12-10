"""Regression tests for microphone flush lifecycle."""
from __future__ import annotations

import asyncio
import unittest

from providers.engine_pipeline import PipelineEngine


class IdleLLM:
    caps = {"tools": False, "vision": False, "tool_format": None}

    async def chat(self, messages, tools=None, *, stream=True):
        if False:
            yield {}


class CountingSTT:
    def __init__(self):
        self.calls = 0

    async def transcribe(self, pcm, sample_rate):
        self.calls += 1
        return "late transcript"


class PipelineSTTFlushTests(unittest.IsolatedAsyncioTestCase):
    async def test_flush_after_close_does_not_run_stt_or_emit(self):
        stt = CountingSTT()
        engine = PipelineEngine(IdleLLM(), stt=stt)
        engine._mic = [b"\x00\x00" * 16000]
        engine._mic_bytes = len(engine._mic[0])

        await engine.close()
        result = await engine.flush_microphone()

        self.assertEqual(result, "")
        self.assertEqual(stt.calls, 0)
        self.assertEqual(len(engine._mic), 1)

    async def test_interrupt_discards_stt_result_that_finishes_late(self):
        class BlockingSTT:
            def __init__(self):
                self.started = asyncio.Event()
                self.release = asyncio.Event()
                self.calls = 0

            async def transcribe(self, pcm, sample_rate):
                self.calls += 1
                self.started.set()
                await self.release.wait()
                return "this transcript belongs to the interrupted turn"

        stt = BlockingSTT()
        engine = PipelineEngine(IdleLLM(), stt=stt)
        engine._bind_loop()
        engine._mic = [b"\x00\x00" * 8000]
        engine._mic_bytes = len(engine._mic[0])

        flush = asyncio.create_task(engine.flush_microphone())
        await asyncio.wait_for(stt.started.wait(), timeout=1.0)

        engine.interrupt()
        stt.release.set()
        result = await asyncio.wait_for(flush, timeout=1.0)

        self.assertEqual(result, "")
        self.assertEqual(stt.calls, 1)
        self.assertEqual(engine._history, [])
        self.assertIsNone(engine._gen)
        self.assertTrue(engine._mic == [])
        terminal = engine._queue.get_nowait()
        self.assertTrue(terminal.server_content.turn_complete)
        self.assertTrue(engine._queue.empty())

        await engine.close()


    async def test_transient_stt_failure_retries_once_and_preserves_transcript(self):
        class RecoveringSTT:
            def __init__(self):
                self.calls = 0
                self.audio = []

            async def transcribe(self, pcm, sample_rate):
                self.calls += 1
                self.audio.append(pcm)
                if self.calls == 1:
                    raise ConnectionError("temporary network disconnect")
                return "open the browser"

        stt = RecoveringSTT()
        logs = []
        engine = PipelineEngine(IdleLLM(), stt=stt, log=logs.append)
        engine._mic = [b"\x00\x00" * 8000]
        engine._mic_bytes = len(engine._mic[0])

        result = await asyncio.wait_for(engine.flush_microphone(), timeout=2.0)

        self.assertEqual(result, "open the browser")
        self.assertEqual(stt.calls, 2)
        self.assertEqual(stt.audio[0], stt.audio[1])
        self.assertEqual(engine._history[0], {
            "role": "user", "content": "open the browser"
        })
        self.assertTrue(any("retrying this utterance once" in line for line in logs))

        await engine.close()

    async def test_non_transient_stt_failure_is_not_retried(self):
        class BrokenSTT:
            def __init__(self):
                self.calls = 0

            async def transcribe(self, pcm, sample_rate):
                self.calls += 1
                raise RuntimeError("401 invalid API key")

        stt = BrokenSTT()
        engine = PipelineEngine(IdleLLM(), stt=stt)
        reports = []
        engine._report = lambda *args: reports.append(args)
        engine._mic = [b"\x00\x00" * 8000]
        engine._mic_bytes = len(engine._mic[0])

        result = await engine.flush_microphone()

        self.assertEqual(result, "")
        self.assertEqual(stt.calls, 1)
        self.assertEqual(len(reports), 1)
        self.assertEqual(engine._history, [])

        await engine.close()


if __name__ == "__main__":
    unittest.main()
