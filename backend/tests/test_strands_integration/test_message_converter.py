import os
import sys

os.environ["BEDROCK_REGION"] = "us-east-1"
sys.path.append(".")

import unittest

from app.repositories.models.conversation import (
    ReasoningContentModel,
    SimpleMessageModel,
    TextContentModel,
)
from app.strands_integration.converters.message_converter import (
    simple_message_models_to_strands_messages,
)


class TestDropTurnsEmptiedByReasoningFilter(unittest.TestCase):
    """Unsigned reasoning blocks are dropped for Ergo, DeepSeek R1 and GPT-OSS,
    which can leave an assistant turn with no content. Converse rejects such a
    message, so the emptied turn and the user turn before it are removed."""

    def _history(self, assistant_content):
        return [
            SimpleMessageModel(
                role="user",
                content=[TextContentModel(content_type="text", body="Hi")],
            ),
            SimpleMessageModel(role="assistant", content=assistant_content),
            SimpleMessageModel(
                role="user",
                content=[TextContentModel(content_type="text", body="And?")],
            ),
        ]

    def _unsigned_reasoning(self):
        return ReasoningContentModel(
            content_type="reasoning",
            text="thinking...",
            signature="",
            redacted_content=b"",
        )

    def test_reasoning_only_assistant_turn_dropped_with_preceding_user(self):
        """A user/assistant(reasoning only)/user history collapses to the final
        user turn instead of leaving an empty assistant message behind"""
        for model in ["amazon-ergo-1.0", "deepseek-r1", "gpt-oss-120b"]:
            with self.subTest(model=model):
                messages = simple_message_models_to_strands_messages(
                    simple_messages=self._history([self._unsigned_reasoning()]),
                    model=model,
                    prompt_caching_enabled=False,
                )
                self.assertEqual(
                    messages,
                    [{"role": "user", "content": [{"text": "And?"}]}],
                )
                self.assertTrue(all(message["content"] for message in messages))

    def test_reasoning_with_text_keeps_all_turns(self):
        """An assistant turn that still has text survives with the reasoning
        block removed"""
        messages = simple_message_models_to_strands_messages(
            simple_messages=self._history(
                [
                    self._unsigned_reasoning(),
                    TextContentModel(content_type="text", body="Answer!"),
                ]
            ),
            model="amazon-ergo-1.0",
            prompt_caching_enabled=False,
        )
        self.assertEqual(
            [message["role"] for message in messages], ["user", "assistant", "user"]
        )
        self.assertEqual(messages[0]["content"], [{"text": "Hi"}])
        self.assertEqual(messages[1]["content"], [{"text": "Answer!"}])
        self.assertEqual(messages[2]["content"], [{"text": "And?"}])


if __name__ == "__main__":
    unittest.main()
