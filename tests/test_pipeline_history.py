"""Regression tests for bounded conversation history in the local pipeline."""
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


if __name__ == "__main__":
    unittest.main()
