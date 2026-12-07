"""Regression tests for bounded conversation history in the local pipeline."""
import asyncio
import unittest

from providers.engine_pipeline import PipelineEngine


class HistoryLLM:
    caps = {"tools": False, "vision": False, "tool_format": None}


class PipelineHistoryTests(unittest.TestCase):
    def test_restore_history_keeps_only_completed_text_turns(self):
        engine = PipelineEngine(HistoryLLM())
        count = engine.restore_history([
            {"role": "assistant", "content": "orphaned assistant preface"},
            {"role": "user", "content": "Hola, abre el calendario."},
            {"role": "assistant", "content": "Claro, aquí está el calendario."},
            {"role": "tool", "name": "open_app", "content": "must not be restored"},
            {"role": "user", "content": "Esta solicitud quedó incompleta."},
        ])

        self.assertEqual(count, 2)
        self.assertEqual(
            engine._history,
            [
                {"role": "user", "content": "Hola, abre el calendario."},
                {"role": "assistant", "content": "Claro, aquí está el calendario."},
            ],
        )

    def test_restore_history_is_bounded_and_keeps_the_recent_exchange(self):
        engine = PipelineEngine(HistoryLLM())
        turns = []
        for index in range(20):
            turns.extend([
                {"role": "user", "content": f"Pregunta {index}: " + "x" * 500},
                {"role": "assistant", "content": f"Respuesta {index}: " + "y" * 500},
            ])

        count = engine.restore_history(turns)

        self.assertLessEqual(count, 16)
        self.assertLessEqual(
            sum(len(item["content"]) for item in engine._history), 6_000
        )
        self.assertIn("Pregunta 19", engine._history[-2]["content"])
        self.assertEqual(engine._history[-1]["role"], "assistant")

    def test_restore_history_discards_ambiguous_overlapping_requests(self):
        engine = PipelineEngine(HistoryLLM())
        count = engine.restore_history([
            {"role": "user", "content": "Older request."},
            {"role": "user", "content": "A second request arrived too early."},
            {"role": "assistant", "content": "This answer cannot be attributed safely."},
            {"role": "assistant", "content": "Orphaned assistant output."},
            {"role": "user", "content": "A later clean request."},
            {"role": "assistant", "content": "A later clean answer."},
            {"role": "user", "content": "This last request is still pending."},
        ])

        self.assertEqual(count, 2)
        self.assertEqual(
            engine._history,
            [
                {"role": "user", "content": "A later clean request."},
                {"role": "assistant", "content": "A later clean answer."},
            ],
        )

    def test_restore_history_requires_a_fresh_engine(self):
        engine = PipelineEngine(HistoryLLM())
        engine._history.append({"role": "user", "content": "already started"})
        with self.assertRaisesRegex(RuntimeError, "fresh pipeline"):
            engine.restore_history([
                {"role": "user", "content": "cannot overwrite active context"},
            ])

    def test_oversized_latest_user_message_is_not_trimmed_away(self):
        engine = PipelineEngine(HistoryLLM(), history_chars=120)
        request = "older context " * 80 + "FINAL USER REQUEST"
        engine._history = [
            {"role": "user", "content": request},
        ]

        messages = engine._trimmed()

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["role"], "user")
        self.assertIn("FINAL USER REQUEST", messages[0]["content"])
        self.assertIn("truncated", messages[0]["content"].lower())
        self.assertLessEqual(len(messages[0]["content"]), 120)

    def test_oversized_latest_tool_result_keeps_its_assistant_tool_call(self):
        engine = PipelineEngine(HistoryLLM(), history_chars=180)
        engine._history = [
            {"role": "user", "content": "Run the operation."},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call-1", "type": "function",
                 "function": {"name": "read_file", "arguments": "{}"}}
            ]},
            {"role": "tool", "tool_call_id": "call-1",
             "name": "read_file", "content": "file output " * 80},
        ]

        messages = engine._trimmed()

        self.assertEqual(len(messages), 2)
        self.assertTrue(messages[0].get("tool_calls"))
        self.assertEqual(messages[0]["tool_calls"][0]["id"], "call-1")
        self.assertEqual(messages[1]["tool_call_id"], "call-1")
        self.assertIn("truncated", messages[1]["content"].lower())

    def test_recent_exchange_is_preserved_when_older_history_exceeds_budget(self):
        engine = PipelineEngine(HistoryLLM(), history_chars=100)
        engine._history = [
            {"role": "user", "content": "old context " * 30},
            {"role": "assistant", "content": "old answer " * 30},
            {"role": "user", "content": "What is the current project status?"},
        ]

        messages = engine._trimmed()

        self.assertEqual(messages, [engine._history[-1]])

    def test_cut_at_first_tool_result_keeps_the_whole_tool_exchange(self):
        engine = PipelineEngine(HistoryLLM(), history_chars=220)
        call = { "id": "call-a", "type": "function",
                 "function": {"name": "search", "arguments": "{}"} }
        engine._history = [
            {"role": "user", "content": "old " * 80},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "call-a", "name": "search",
             "content": "result A"},
            {"role": "assistant", "content": "The result is A."},
        ]

        messages = engine._trimmed()

        self.assertEqual(messages[0].get("tool_calls", [])[0]["id"], "call-a")
        self.assertEqual(messages[1]["tool_call_id"], "call-a")
        self.assertEqual(messages[-1]["role"], "assistant")

    def test_cut_inside_multi_tool_results_keeps_all_results_for_the_call(self):
        engine = PipelineEngine(HistoryLLM(), history_chars=280)
        calls = [
            {"id": "call-a", "type": "function",
             "function": {"name": "first", "arguments": "{}"}},
            {"id": "call-b", "type": "function",
             "function": {"name": "second", "arguments": "{}"}},
        ]
        engine._history = [
            {"role": "user", "content": "old " * 100},
            {"role": "assistant", "content": None, "tool_calls": calls},
            {"role": "tool", "tool_call_id": "call-a", "name": "first",
             "content": "A"},
            {"role": "tool", "tool_call_id": "call-b", "name": "second",
             "content": "B"},
            {"role": "assistant", "content": "Both complete."},
        ]

        messages = engine._trimmed()

        self.assertEqual(messages[0]["role"], "assistant")
        self.assertEqual([m.get("tool_call_id") for m in messages[1:3]],
                         ["call-a", "call-b"])
        self.assertEqual(messages[-1]["content"], "Both complete.")


class SerialQueueLLM:
    caps = {"tools": False, "vision": False, "tool_format": None}

    def __init__(self):
        self.calls = []
        self.first_started = asyncio.Event()
        self.release_first = asyncio.Event()
        self.second_started = asyncio.Event()
        self.third_started = asyncio.Event()

    async def chat(self, messages, tools):
        index = len(self.calls)
        self.calls.append([dict(item) for item in messages])
        if index == 0:
            self.first_started.set()
            await self.release_first.wait()
        elif index == 1:
            self.second_started.set()
        elif index == 2:
            self.third_started.set()
        yield {"text": f"Reply {index + 1}."}


class PipelineQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_second_request_waits_until_first_answer_is_complete(self):
        llm = SerialQueueLLM()
        engine = PipelineEngine(llm)
        try:
            await engine.send_text("First request")
            await asyncio.wait_for(llm.first_started.wait(), timeout=1.0)

            second = asyncio.create_task(engine.send_text("Second request"))
            await asyncio.sleep(0.02)
            self.assertFalse(second.done())
            self.assertEqual(
                [item["role"] for item in engine._history],
                ["user"],
            )

            llm.release_first.set()
            await asyncio.wait_for(second, timeout=1.0)
            await asyncio.wait_for(llm.second_started.wait(), timeout=1.0)
            await asyncio.wait_for(engine._turn_idle.wait(), timeout=1.0)

            self.assertEqual(
                llm.calls[1],
                [
                    {"role": "user", "content": "First request"},
                    {"role": "assistant", "content": "Reply 1."},
                    {"role": "user", "content": "Second request"},
                ],
            )

            events = []
            while not engine._queue.empty():
                events.append(engine._queue.get_nowait())
            transcripts = [
                event.server_content.input_transcription.text
                for event in events
                if event.server_content and event.server_content.input_transcription
            ]
            self.assertEqual(transcripts, ["First request", "Second request"])
        finally:
            await engine.close()

    async def test_simultaneous_waiters_keep_fifo_history_order(self):
        llm = SerialQueueLLM()
        engine = PipelineEngine(llm)
        try:
            await engine.send_text("First request")
            await asyncio.wait_for(llm.first_started.wait(), timeout=1.0)

            second = asyncio.create_task(engine.send_text("Second request"))
            third = asyncio.create_task(engine.send_text("Third request"))
            await asyncio.sleep(0.02)

            self.assertFalse(second.done())
            self.assertFalse(third.done())
            self.assertEqual(
                [item["content"] for item in engine._history if item["role"] == "user"],
                ["First request"],
            )

            llm.release_first.set()
            await asyncio.wait_for(asyncio.gather(second, third), timeout=2.0)
            await asyncio.wait_for(llm.third_started.wait(), timeout=1.0)
            await asyncio.wait_for(engine._turn_idle.wait(), timeout=1.0)

            self.assertEqual(
                llm.calls[1],
                [
                    {"role": "user", "content": "First request"},
                    {"role": "assistant", "content": "Reply 1."},
                    {"role": "user", "content": "Second request"},
                ],
            )
            self.assertEqual(
                llm.calls[2],
                [
                    {"role": "user", "content": "First request"},
                    {"role": "assistant", "content": "Reply 1."},
                    {"role": "user", "content": "Second request"},
                    {"role": "assistant", "content": "Reply 2."},
                    {"role": "user", "content": "Third request"},
                ],
            )
        finally:
            await engine.close()

    async def test_closing_engine_reports_a_waiting_turn_as_unsent(self):
        llm = SerialQueueLLM()
        engine = PipelineEngine(llm)
        await engine.send_text("Active request")
        await asyncio.wait_for(llm.first_started.wait(), timeout=1.0)
        queued = asyncio.create_task(engine.send_text("Queued request"))
        await asyncio.sleep(0.02)

        await engine.close()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            await asyncio.wait_for(queued, timeout=1.0)


if __name__ == "__main__":
    unittest.main()
