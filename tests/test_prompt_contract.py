"""Guard the user-facing language and action contract in the core prompt."""

from pathlib import Path
import unittest


PROMPT = " ".join(
    (Path(__file__).resolve().parents[1] / "core" / "prompt.txt")
    .read_text(encoding="utf-8").split()
)


class CorePromptContractTests(unittest.TestCase):
    def test_understands_everyday_spanish_without_command_syntax(self):
        self.assertIn("People may use Spanish, English, slang, shorthand", PROMPT)
        self.assertIn(
            "For Spanish, English and mixed everyday speech, understand meaning",
            PROMPT,
        )
        self.assertIn("Do not make the person learn tool names.", PROMPT)

    def test_typed_and_spoken_requests_share_the_same_action_path(self):
        self.assertIn(
            "Typed messages and spoken messages are equally real user requests.",
            PROMPT,
        )
        self.assertIn(
            "Text and voice must follow this exact same intent, capability, "
            "permission and result path.",
            PROMPT,
        )

    def test_reply_language_tracks_the_latest_user_message(self):
        self.assertIn(
            "The language of your reply is the language of the user's MOST "
            "RECENT message.",
            PROMPT,
        )
        self.assertIn("Do not mix two languages in one reply.", PROMPT)

    def test_follow_up_references_use_recent_context_without_guessing(self):
        self.assertIn("Treat each new message as part of the same conversation", PROMPT)
        self.assertIn('"the second"', PROMPT)
        self.assertIn('"hazlo también"', PROMPT)
        self.assertIn("Carry forward relevant details already supplied", PROMPT)
        self.assertIn("Never treat your own earlier promise as proof", PROMPT)

    def test_continue_resumes_unfinished_work_and_respects_action_state(self):
        self.assertIn(
            "resume the most recent unfinished task from its actual recorded state",
            PROMPT,
        )
        self.assertIn("A new subject or explicit correction", PROMPT)

    def test_memory_requires_explicit_user_consent_and_supports_user_control(self):
        self.assertIn("Long-term memory is opt-in.", PROMPT)
        self.assertIn("ONLY when the user explicitly asks", PROMPT)
        self.assertIn("use recall_memory", PROMPT)
        self.assertIn("use forget_memory", PROMPT)
        self.assertIn("Never store passwords, API keys, access tokens", PROMPT)

    def test_previous_project_context_uses_recent_session_recall_without_auto_saving(self):
        self.assertIn("search recall_memory with the", PROMPT)
        self.assertIn("Session summaries are a separate short rolling context layer", PROMPT)
        self.assertIn("never convert a summary detail into long-term memory", PROMPT)

    def test_actions_must_be_executed_and_reported_truthfully(self):
        self.assertIn("SAYING IT IS NOT DOING IT.", PROMPT)
        self.assertIn(
            "Afterward, report only what the tool actually returned.",
            PROMPT,
        )
        self.assertIn("never pretend to have acted.", PROMPT)


if __name__ == "__main__":
    unittest.main()
