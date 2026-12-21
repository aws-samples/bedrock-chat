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
from typing import get_args
from unittest.mock import patch

from app.bedrock import (
    calculate_price,
    call_converse_api,
    compose_args_for_converse_api,
    generation_params_to_converse_configuration,
    get_model_id,
)
from app.repositories.models.conversation import SimpleMessageModel, TextContentModel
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


class TestCalculatePrice(unittest.TestCase):
    def assertPrice(self, model, region, tokens, expected):
        self.assertAlmostEqual(
            calculate_price(model, *tokens, region=region), expected, places=9
        )

    def test_gpt_oss_on_demand_price(self):
        # AWS Price List, us-west-2: $0.00015 / $0.0006 (120b), $0.00007 / $0.0003 (20b)
        self.assertPrice("gpt-oss-120b", "us-west-2", (1000, 1000, 0, 0), 0.00075)
        self.assertPrice("gpt-oss-20b", "us-west-2", (1000, 1000, 0, 0), 0.00037)

    def test_mistral_large_2_output_price(self):
        # AWS Price List, us-west-2: $0.002 input, $0.006 output per 1K tokens
        self.assertPrice("mistral-large-2", "us-west-2", (1000, 1000, 0, 0), 0.008)

    def test_claude_3_5_haiku_price(self):
        self.assertPrice("claude-v3.5-haiku", "us-east-1", (1000, 1000, 0, 0), 0.0048)
        self.assertPrice("claude-v3.5-haiku", "us-east-1", (0, 0, 1000, 1000), 0.00108)

    def test_claude_cache_prices(self):
        self.assertPrice(
            "claude-v4.6-sonnet", "us-east-1", (1000, 1000, 1000, 1000), 0.02205
        )
        self.assertPrice(
            "claude-v5.5-opus", "ap-northeast-1", (1000, 1000, 1000, 1000), 0.0292
        )

    def test_claude_inference_profile_rates(self):
        # AWS AmazonBedrockFoundationModels, us-east-1, USD per 1M tokens.
        # Standard input, output, cache reads and default five-minute writes.
        for enable_global, rates in [
            (True, (3.00, 15.00, 0.30, 3.75)),
            (False, (3.30, 16.50, 0.33, 4.125)),
        ]:
            model_id = get_model_id(
                "claude-v4.6-sonnet",
                enable_global=enable_global,
                enable_cross_region=True,
                bedrock_region="us-east-1",
            )
            with patch("app.bedrock.get_model_id", return_value=model_id):
                for index, rate in enumerate(rates):
                    with self.subTest(model_id=model_id, token_kind=index):
                        tokens = [0] * 4
                        tokens[index] = 1_000_000
                        self.assertPrice(
                            "claude-v4.6-sonnet", "us-east-1", tokens, rate
                        )

    def test_unlisted_profile_uses_bedrock_base_rate(self):
        # Nova Pro's EU alias has no dedicated catalog row.
        with patch("app.bedrock.get_model_id", return_value="eu.amazon.nova-pro-v1:0"):
            self.assertPrice("amazon-nova-pro", "eu-west-1", (1000, 1000, 0, 0), 0.004)

    def test_legacy_opus_price(self):
        self.assertPrice(
            "claude-v4-opus", "us-east-1", (1000, 1000, 1000, 1000), 0.11025
        )

    def test_cache_write_defaults_to_input_price(self):
        self.assertPrice("amazon-nova-pro", "us-east-1", (0, 0, 1000, 1000), 0.001)

    def test_region_override(self):
        self.assertPrice(
            "llama3-2-1b-instruct", "eu-west-1", (1000, 1000, 0, 0), 0.00026
        )
        self.assertPrice(
            "llama3-2-1b-instruct", "us-east-1", (1000, 1000, 0, 0), 0.0002
        )

    def test_every_model_with_on_demand_price_is_priced(self):
        no_on_demand_price = {"gpt-6-sol", "gpt-6-luna", "gpt-6-astra"}
        for model in get_args(type_model_name):
            if model in no_on_demand_price:
                continue
            with self.subTest(model=model):
                self.assertGreater(calculate_price(model, 1000, 1000, 0, 0), 0.0)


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
