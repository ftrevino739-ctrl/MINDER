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

    def test_actions_must_be_executed_and_reported_truthfully(self):
        self.assertIn("SAYING IT IS NOT DOING IT.", PROMPT)
        self.assertIn(
            "Afterward, report only what the tool actually returned.",
            PROMPT,
        )
        self.assertIn("never pretend to have acted.", PROMPT)


if __name__ == "__main__":
    unittest.main()
