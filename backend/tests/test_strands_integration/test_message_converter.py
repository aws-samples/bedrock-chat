import os
import sys

os.environ["BEDROCK_REGION"] = "us-east-1"
sys.path.append(".")

import unittest

from app.repositories.models.conversation import (
    ReasoningContentModel,
    SimpleMessageModel,
    TextContentModel,
    TextToolResultModel,
    ToolResultContentModel,
    ToolResultContentModelBody,
    ToolUseContentModel,
    ToolUseContentModelBody,
)
from app.strands_integration.converters.message_converter import (
    simple_message_models_to_strands_messages,
)


class TestDropTurnsEmptiedByReasoningFilter(unittest.TestCase):
    """Unsigned reasoning blocks are dropped for Ergo, DeepSeek R1 and GPT-OSS,
    which can leave an assistant turn with no content. Converse rejects such a
    message, so the emptied turn and the user turn before it are removed. A
    user turn holding toolResult blocks is kept and merged with the following
    user turn instead, so toolUse/toolResult pairs stay intact."""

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

    def _tool_history(self):
        """A tool exchange as replayed from an agent trace (``trace_to_root``),
        where the assistant turn after the tool result reasons only"""
        return [
            SimpleMessageModel(
                role="user",
                content=[TextContentModel(content_type="text", body="Hi")],
            ),
            SimpleMessageModel(
                role="assistant",
                content=[
                    self._unsigned_reasoning(),
                    ToolUseContentModel(
                        content_type="toolUse",
                        body=ToolUseContentModelBody(
                            tool_use_id="tool-1",
                            name="get_weather",
                            input={"city": "Tokyo"},
                        ),
                    ),
                ],
            ),
            SimpleMessageModel(
                role="user",
                content=[
                    ToolResultContentModel(
                        content_type="toolResult",
                        body=ToolResultContentModelBody(
                            tool_use_id="tool-1",
                            content=[TextToolResultModel(text="Sunny")],
                            status="success",
                        ),
                    )
                ],
            ),
            SimpleMessageModel(role="assistant", content=[self._unsigned_reasoning()]),
            SimpleMessageModel(
                role="user",
                content=[TextContentModel(content_type="text", body="And?")],
            ),
        ]

    def _assert_tool_result_pairs(self, messages):
        """Roles alternate, and every toolUse id has its toolResult in the next
        user turn."""
        self.assertTrue(messages)
        self.assertEqual(messages[0]["role"], "user")
        self.assertEqual(messages[-1]["role"], "user")
        for previous, message in zip(messages, messages[1:]):
            self.assertNotEqual(previous["role"], message["role"])
        for message, following in zip(messages, messages[1:]):
            tool_use_ids = [
                block["toolUse"]["toolUseId"]
                for block in message["content"]
                if "toolUse" in block
            ]
            if not tool_use_ids:
                continue
            self.assertEqual(message["role"], "assistant")
            self.assertEqual(following["role"], "user")
            tool_result_ids = {
                block["toolResult"]["toolUseId"]
                for block in following["content"]
                if "toolResult" in block
            }
            self.assertTrue(set(tool_use_ids) <= tool_result_ids)

    def test_tool_result_turn_kept_when_following_assistant_turn_is_emptied(self):
        """The toolResult turn survives the pruning (merged with the final user
        turn) so its toolUse block is never orphaned"""
        for model in ["amazon-ergo-1.0", "deepseek-r1", "gpt-oss-120b"]:
            with self.subTest(model=model):
                messages = simple_message_models_to_strands_messages(
                    simple_messages=self._tool_history(),
                    model=model,
                    prompt_caching_enabled=False,
                )
                self.assertEqual(
                    messages,
                    [
                        {"role": "user", "content": [{"text": "Hi"}]},
                        {
                            "role": "assistant",
                            "content": [
                                {
                                    "toolUse": {
                                        "toolUseId": "tool-1",
                                        "name": "get_weather",
                                        "input": {"city": "Tokyo"},
                                    },
                                }
                            ],
                        },
                        {
                            "role": "user",
                            "content": [
                                {
                                    "toolResult": {
                                        "toolUseId": "tool-1",
                                        "status": "success",
                                        "content": [{"text": "Sunny"}],
                                    },
                                },
                                {"text": "And?"},
                            ],
                        },
                    ],
                )
                self._assert_tool_result_pairs(messages)


if __name__ == "__main__":
    unittest.main()
