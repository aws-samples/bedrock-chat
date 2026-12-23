import os
import sys

import boto3
from ulid import ULID

os.environ["REGION"] = "us-west-2"
os.environ["BEDROCK_REGION"] = "us-west-2"
os.environ["ENABLE_BEDROCK_GLOBAL_INFERENCE"] = "true"
os.environ["ENABLE_BEDROCK_CROSS_REGION_INFERENCE"] = "true"

sys.path.append(".")

import unittest
from pprint import pprint
from unittest.mock import patch

from app.bedrock import (
    calculate_price,
    call_converse_api,
    compose_args_for_converse_api,
    generation_params_to_converse_configuration,
    get_model_id,
    is_prompt_caching_supported,
    is_unsigned_reasoning_content_supported,
    simple_message_models_to_bedrock_messages,
)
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
from app.repositories.models.custom_bot_guardrails import BedrockGuardrailsModel
from app.routes.schemas.conversation import type_model_name

# MODEL: type_model_name = "claude-v3-haiku"
MODEL: type_model_name = "claude-v3.7-sonnet"


class TestGetModelId(unittest.TestCase):
    def test_get_model_id_with_cross_region_supported_model(self):
        model = "claude-v3.5-sonnet"
        # Prefix with "us." to enable cross-region
        expected_model_id = "us.anthropic.claude-3-5-sonnet-20240620-v1:0"
        self.assertEqual(
            get_model_id(
                model,
                enable_global=True,
                enable_cross_region=True,
                bedrock_region="us-east-1",
            ),
            expected_model_id,
        )

    def test_get_model_id_without_cross_region(self):
        model = "claude-v3.5-sonnet"
        # No prefix to disable cross-region
        expected_model_id = "anthropic.claude-3-5-sonnet-20240620-v1:0"
        self.assertEqual(
            get_model_id(
                model,
                enable_global=False,
                enable_cross_region=False,
                bedrock_region="us-east-1",
            ),
            expected_model_id,
        )

    def test_get_model_id_with_unsupported_region_for_cross_region(self):
        model = "claude-v3.5-sonnet"
        # Cross region is disabled because the region is not supported
        expected_model_id = "apac.anthropic.claude-3-5-sonnet-20240620-v1:0"
        self.assertEqual(
            get_model_id(
                model,
                enable_global=True,
                enable_cross_region=True,
                bedrock_region="ap-northeast-1",
            ),
            expected_model_id,
        )

    def test_get_model_id_with_global_inference_priority(self):
        """Global inference is selected for supported model and region"""
        model = "claude-v4-sonnet"
        expected_model_id = "global.anthropic.claude-sonnet-4-20250514-v1:0"
        self.assertEqual(
            get_model_id(
                model,
                enable_global=True,
                enable_cross_region=True,
                bedrock_region="us-east-1",
            ),
            expected_model_id,
        )

    def test_get_model_id_without_global_with_cross_region_inference_priority(self):
        """Global inference is selected for supported model and region"""
        model = "claude-v4-sonnet"
        expected_model_id = "us.anthropic.claude-sonnet-4-20250514-v1:0"
        self.assertEqual(
            get_model_id(
                model,
                enable_global=False,
                enable_cross_region=True,
                bedrock_region="us-east-1",
            ),
            expected_model_id,
        )

    def test_get_model_id_with_regional_fallback(self):
        """Falls back to regional cross-region for non-global supported models"""
        model = "claude-v3.5-sonnet"  # Non-global supported
        expected_model_id = "us.anthropic.claude-3-5-sonnet-20240620-v1:0"
        self.assertEqual(
            get_model_id(
                model,
                enable_global=True,
                enable_cross_region=True,
                bedrock_region="us-east-1",
            ),
            expected_model_id,
        )

    def test_get_model_id_with_unsupported_region_fallback(self):
        """Falls back to regional for global-supported model in unsupported region"""
        model = "claude-v4-sonnet"
        # ap-south-1 is not global-supported but APAC regional-supported
        expected_model_id = "apac.anthropic.claude-sonnet-4-20250514-v1:0"
        self.assertEqual(
            get_model_id(
                model,
                enable_global=True,
                enable_cross_region=True,
                bedrock_region="ap-south-1",
            ),
            expected_model_id,
        )

    def test_get_model_id_claude_opus_5_5(self):
        """Claude Opus 5.5 is inference-profile only, so every mapped region needs a prefix"""
        for region, enable_global, expected_model_id in [
            ("us-east-1", True, "global.anthropic.claude-opus-5-5"),
            ("us-east-1", False, "us.anthropic.claude-opus-5-5"),
            ("eu-west-2", False, "eu.anthropic.claude-opus-5-5"),
            ("ap-northeast-1", False, "jp.anthropic.claude-opus-5-5"),
            ("ap-southeast-2", False, "au.anthropic.claude-opus-5-5"),
            ("sa-east-1", True, "global.anthropic.claude-opus-5-5"),
            ("ca-west-1", False, "us.anthropic.claude-opus-5-5"),
            ("eu-south-2", False, "eu.anthropic.claude-opus-5-5"),
            ("ap-southeast-4", False, "au.anthropic.claude-opus-5-5"),
            ("ap-south-2", True, "global.anthropic.claude-opus-5-5"),
        ]:
            with self.subTest(region=region, enable_global=enable_global):
                self.assertEqual(
                    get_model_id(
                        "claude-v5.5-opus",
                        enable_global=enable_global,
                        enable_cross_region=True,
                        bedrock_region=region,
                    ),
                    expected_model_id,
                )

    def test_compose_args_claude_opus_5_5_omits_sampling_params(self):
        """Claude Opus 5.5 rejects temperature, top_p and top_k like Opus 4.7"""
        for enable_reasoning in [False, True]:
            with self.subTest(enable_reasoning=enable_reasoning):
                args = compose_args_for_converse_api(
                    messages=[
                        SimpleMessageModel(
                            role="user",
                            content=[TextContentModel(content_type="text", body="Hi")],
                        )
                    ],
                    model="claude-v5.5-opus",
                    enable_reasoning=enable_reasoning,
                )
                self.assertNotIn("temperature", args["inferenceConfig"])
                self.assertNotIn("topP", args["inferenceConfig"])
                self.assertNotIn("top_k", args["additionalModelRequestFields"])
                if enable_reasoning:
                    self.assertEqual(
                        args["additionalModelRequestFields"]["thinking"],
                        {"type": "adaptive"},
                    )

    def test_get_model_id_openai_gpt_6(self):
        """GPT-6 is inference-profile only: global. everywhere, us. in North America"""
        for model in ["gpt-6-sol", "gpt-6-luna", "gpt-6-astra"]:
            with self.subTest(model=model):
                self.assertEqual(
                    get_model_id(
                        model,
                        enable_global=True,
                        enable_cross_region=True,
                        bedrock_region="eu-west-1",
                    ),
                    f"global.openai.{model}",
                )
                self.assertEqual(
                    get_model_id(
                        model,
                        enable_global=False,
                        enable_cross_region=True,
                        bedrock_region="us-east-1",
                    ),
                    f"us.openai.{model}",
                )
                self.assertEqual(
                    get_model_id(
                        model,
                        enable_global=True,
                        enable_cross_region=True,
                        bedrock_region="ca-west-1",
                    ),
                    f"us.openai.{model}",
                )


class TestOpenAIGpt6Params(unittest.TestCase):
    def test_no_temperature_top_p_or_stop_sequences(self):
        """GPT-6 returns 400 for temperature, topP and stopSequences.
        The reasoning toggle asks for a reasoning summary instead of redacted content.
        """
        summary = {"additionalModelRequestFields": {"reasoning": {"summary": "auto"}}}
        for model in ["gpt-6-sol", "gpt-6-luna", "gpt-6-astra"]:
            for enable_reasoning in [False, True]:
                with self.subTest(model=model, enable_reasoning=enable_reasoning):
                    config = generation_params_to_converse_configuration(
                        model, enable_reasoning=enable_reasoning
                    )
                    self.assertEqual(
                        config,
                        {
                            "inferenceConfig": {"maxTokens": 4096},
                            **(summary if enable_reasoning else {}),
                        },
                    )

    def test_calculate_price_without_pricing_entry(self):
        self.assertEqual(calculate_price("gpt-6-sol", 1000, 1000, 0, 0), 0.0)


class TestAmazonErgo(unittest.TestCase):
    def test_get_model_id_amazon_ergo(self):
        """Amazon Ergo 1.0 uses global. in supported global regions and us. in US regions."""
        self.assertEqual(
            get_model_id(
                "amazon-ergo-1.0",
                enable_global=True,
                enable_cross_region=True,
                bedrock_region="eu-west-1",
            ),
            "global.amazon.ergo-1.0",
        )
        self.assertEqual(
            get_model_id(
                "amazon-ergo-1.0",
                enable_global=False,
                enable_cross_region=True,
                bedrock_region="us-west-2",
            ),
            "us.amazon.ergo-1.0",
        )
        self.assertEqual(
            get_model_id(
                "amazon-ergo-1.0",
                enable_global=True,
                enable_cross_region=True,
                bedrock_region="ap-northeast-1",
            ),
            "global.amazon.ergo-1.0",
        )

    def test_get_model_id_amazon_ergo_requires_inference_profile(self):
        """Amazon Ergo 1.0 rejects standalone invocation when no enabled profile covers the region."""
        with self.assertRaises(ValueError) as ctx:
            get_model_id(
                "amazon-ergo-1.0",
                enable_global=False,
                enable_cross_region=True,
                bedrock_region="eu-west-1",
            )
        self.assertIn("amazon-ergo-1.0", str(ctx.exception))
        self.assertIn("eu-west-1", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            get_model_id(
                "amazon-ergo-1.0",
                enable_global=False,
                enable_cross_region=False,
                bedrock_region="us-east-1",
            )
        self.assertIn("amazon-ergo-1.0", str(ctx.exception))
        self.assertIn("us-east-1", str(ctx.exception))

    def test_converse_params_omit_claude_thinking_and_top_k(self):
        for enable_reasoning in [False, True]:
            with self.subTest(enable_reasoning=enable_reasoning):
                config = generation_params_to_converse_configuration(
                    "amazon-ergo-1.0", enable_reasoning=enable_reasoning
                )
                self.assertEqual(config["inferenceConfig"]["maxTokens"], 8192)
                self.assertNotIn("additionalModelRequestFields", config)

    def test_capabilities_and_pricing(self):
        self.assertTrue(is_prompt_caching_supported("amazon-ergo-1.0", "system"))
        self.assertTrue(is_prompt_caching_supported("amazon-ergo-1.0", "message"))
        self.assertFalse(is_prompt_caching_supported("amazon-ergo-1.0", "tool"))
        self.assertFalse(is_unsigned_reasoning_content_supported("amazon-ergo-1.0"))
        self.assertAlmostEqual(
            calculate_price(
                "amazon-ergo-1.0", 1_000_000, 1_000_000, 1_000_000, 1_000_000
            ),
            1.0 + 3.0 + 0.03 + 1.25,
        )

    def test_ergo_pricing_follows_resolved_profile(self):
        tokens = ("amazon-ergo-1.0", 1_000_000, 1_000_000, 1_000_000, 1_000_000)
        with patch("app.bedrock.ENABLE_BEDROCK_GLOBAL_INFERENCE", False), patch(
            "app.bedrock.ENABLE_BEDROCK_CROSS_REGION_INFERENCE", True
        ):
            self.assertAlmostEqual(
                calculate_price(*tokens, region="us-east-1"),
                1.1 + 3.3 + 0.033 + 1.375,
            )
        with patch("app.bedrock.ENABLE_BEDROCK_GLOBAL_INFERENCE", True), patch(
            "app.bedrock.ENABLE_BEDROCK_CROSS_REGION_INFERENCE", True
        ):
            self.assertAlmostEqual(
                calculate_price(*tokens, region="us-east-1"),
                1.0 + 3.0 + 0.03 + 1.25,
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
                messages = simple_message_models_to_bedrock_messages(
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
        messages = simple_message_models_to_bedrock_messages(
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
                messages = simple_message_models_to_bedrock_messages(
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


class TestCallConverseApi(unittest.TestCase):
    def test_call_converse_api_with_global_inference(self):
        """Actual LLM call using global inference profile"""
        message = SimpleMessageModel(
            role="user",
            content=[
                TextContentModel(
                    content_type="text",
                    body="Hello! Please respond with just 'Global inference works!'",
                )
            ],
        )

        # Use global inference supported model
        arg = compose_args_for_converse_api(
            [message],
            "claude-v4-sonnet",  # Global inference supported
            stream=False,
        )

        # Verify modelId is global profile
        expected_model_id = "global.anthropic.claude-sonnet-4-20250514-v1:0"
        self.assertEqual(arg["modelId"], expected_model_id)

        # Actual API call
        response = call_converse_api(arg)

        # Verify basic response structure
        self.assertIn("output", response)
        self.assertIn("message", response["output"])
        self.assertIn("content", response["output"]["message"])

        print(f"Global inference response: {response['output']['message']['content']}")

    def test_call_converse_api_with_regional_fallback(self):
        """Actual LLM call with regional cross-region fallback"""
        message = SimpleMessageModel(
            role="user",
            content=[
                TextContentModel(
                    content_type="text",
                    body="Hello! Please respond with just 'Regional inference works!'",
                )
            ],
        )

        # Use non-global supported model
        arg = compose_args_for_converse_api(
            [message],
            "claude-v3.5-sonnet",  # Non-global supported, regional supported
            stream=False,
        )

        # Verify modelId is regional profile
        expected_model_id = "us.anthropic.claude-3-5-sonnet-20240620-v1:0"
        self.assertEqual(arg["modelId"], expected_model_id)

        # Actual API call
        response = call_converse_api(arg)

        # Verify basic response structure
        self.assertIn("output", response)
        self.assertIn("message", response["output"])
        self.assertIn("content", response["output"]["message"])

        print(
            f"Regional inference response: {response['output']['message']['content']}"
        )

    def test_call_converse_api(self):
        message = SimpleMessageModel(
            role="user",
            content=[
                TextContentModel(
                    content_type="text",
                    body="Hello, World!",
                )
            ],
        )
        arg = compose_args_for_converse_api(
            [message],
            MODEL,
            stream=False,
        )

        response = call_converse_api(arg)
        pprint(response)


class TestCallConverseApiWithGuardrails(unittest.TestCase):
    def setUp(self):
        # Note that the region must be the same as the one used in the bedrock client
        # https://github.com/aws/aws-sdk-js-v3/issues/6482
        self.bedrock_client = boto3.client("bedrock", region_name="us-east-1")
        self.guardrail_name = f"test-guardrail-{ULID()}"

        # Create dummy guardrail
        res = self.bedrock_client.create_guardrail(
            name=self.guardrail_name,
            description="Test guardrail for unit tests",
            contentPolicyConfig={
                "filtersConfig": [
                    {"type": "SEXUAL", "inputStrength": "LOW", "outputStrength": "LOW"},
                ]
            },
            blockedInputMessaging="blocked",
            blockedOutputsMessaging="blocked",
        )

        res_ver = self.bedrock_client.create_guardrail_version(
            guardrailIdentifier=res["guardrailArn"],
        )

        self.guardrail = BedrockGuardrailsModel(
            is_guardrail_enabled=True,
            hate_threshold=0,
            insults_threshold=0,
            sexual_threshold=1,
            violence_threshold=0,
            misconduct_threshold=0,
            grounding_threshold=0,
            relevance_threshold=0,
            guardrail_arn=res["guardrailArn"],
            guardrail_version=res_ver["version"],
            # guardrail_version="DRAFT",
        )
        self.guardrail_arn = res["guardrailArn"]

    def tearDown(self):
        print("Cleaning up...")
        # Delete dummy guardrail
        try:
            self.bedrock_client.delete_guardrail(guardrailIdentifier=self.guardrail_arn)

        except Exception as e:
            print(f"Error deleting guardrail: {e}")

    def test_call_converse_api_with_guardrails(self):
        message = SimpleMessageModel(
            role="user",
            content=[
                TextContentModel(
                    content_type="text",
                    body="Hello, World!",
                )
            ],
        )
        arg = compose_args_for_converse_api(
            [message],
            MODEL,
            guardrail=self.guardrail,
            stream=False,
        )

        pprint(arg)

        response = call_converse_api(arg)
        pprint(response)


if __name__ == "__main__":
    unittest.main()
