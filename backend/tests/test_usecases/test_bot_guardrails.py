import sys

sys.path.insert(0, ".")
import unittest
from unittest.mock import patch

from app.repositories.models.custom_bot import BotModel
from app.repositories.models.custom_bot_guardrails import BedrockGuardrailsModel
from app.routes.schemas.bot_guardrails import BedrockGuardrailsInput
from app.usecases import bot as bot_usecase
from app.user import User
from tests.test_usecases.test_bot_knowledge_base import (
    BOT_ID,
    _bot_input,
    _existing_bot,
    _kb_input,
    _modify_input,
)

STORED_ARN = "arn:aws:bedrock:us-east-1:123456789012:guardrail/stored"


def _guardrails_input(
    is_guardrail_enabled: bool = True, **ids: str
) -> BedrockGuardrailsInput:
    return BedrockGuardrailsInput(
        is_guardrail_enabled=is_guardrail_enabled,
        hate_threshold=1,
        insults_threshold=0,
        sexual_threshold=0,
        violence_threshold=0,
        misconduct_threshold=0,
        grounding_threshold=0,
        relevance_threshold=0,
        **ids,  # type: ignore[arg-type]
    )


def _existing_bot_with_guardrail() -> BotModel:
    return _existing_bot().model_copy(
        update={
            "bedrock_guardrails": BedrockGuardrailsModel(
                is_guardrail_enabled=True,
                hate_threshold=0,
                insults_threshold=0,
                sexual_threshold=0,
                violence_threshold=0,
                misconduct_threshold=0,
                grounding_threshold=0,
                relevance_threshold=0,
                guardrail_arn=STORED_ARN,
                guardrail_version="1",
            )
        }
    )


USER = User(
    id="user-1",
    name="user-1",
    email="user-1@example.com",
    groups=["CreatingBotAllowed"],
)


@patch.object(bot_usecase, "exists_bot_by_id", return_value=False)
@patch.object(bot_usecase, "start_embedding_state_machine")
@patch.object(bot_usecase, "delete_files_with_prefix_from_s3")
@patch.object(bot_usecase, "_update_s3_documents_by_diff")
@patch.object(bot_usecase, "store_bot")
class TestCreateNewBotGuardrails(unittest.TestCase):
    def test_client_supplied_guardrail_is_ignored(self, store_bot, *_):
        bot_input = _bot_input(_kb_input()).model_copy(
            update={
                "bedrock_guardrails": _guardrails_input(
                    guardrail_arn="arn:aws:bedrock:us-east-1:123456789012:guardrail/other",
                    guardrail_version="DRAFT",
                )
            }
        )
        bot_usecase.create_new_bot(USER, bot_input)

        stored: BotModel = store_bot.call_args.args[0]
        assert stored.bedrock_guardrails is not None
        self.assertTrue(stored.bedrock_guardrails.is_guardrail_enabled)
        self.assertEqual(stored.bedrock_guardrails.guardrail_arn, "")
        self.assertEqual(stored.bedrock_guardrails.guardrail_version, "")


@patch.object(bot_usecase, "start_embedding_state_machine")
@patch.object(bot_usecase, "update_bot")
@patch.object(bot_usecase, "find_bot_by_id")
class TestModifyOwnedBotGuardrails(unittest.TestCase):
    def _modify(self, guardrails_input: BedrockGuardrailsInput):
        return bot_usecase.modify_owned_bot(
            USER,
            BOT_ID,
            _modify_input(_kb_input()).model_copy(
                update={"bedrock_guardrails": guardrails_input}
            ),
        )

    def test_client_supplied_guardrail_is_ignored(self, find_bot_by_id, update_bot, _):
        find_bot_by_id.return_value = _existing_bot_with_guardrail()
        output = self._modify(
            _guardrails_input(
                guardrail_arn="arn:aws:bedrock:us-east-1:123456789012:guardrail/other",
                guardrail_version="DRAFT",
            )
        )

        updated: BedrockGuardrailsModel = update_bot.call_args.kwargs[
            "bedrock_guardrails"
        ]
        self.assertEqual(updated.hate_threshold, 1)
        self.assertEqual(updated.guardrail_arn, STORED_ARN)
        self.assertEqual(updated.guardrail_version, "1")
        assert output.bedrock_guardrails is not None
        self.assertEqual(output.bedrock_guardrails.guardrail_arn, STORED_ARN)

    def test_guardrail_ids_can_be_omitted(self, find_bot_by_id, update_bot, _):
        find_bot_by_id.return_value = _existing_bot_with_guardrail()
        self._modify(_guardrails_input())

        updated: BedrockGuardrailsModel = update_bot.call_args.kwargs[
            "bedrock_guardrails"
        ]
        self.assertEqual(updated.guardrail_arn, STORED_ARN)

    def test_disabled_guardrail_has_no_ids(self, find_bot_by_id, update_bot, _):
        find_bot_by_id.return_value = _existing_bot_with_guardrail()
        output = self._modify(
            _guardrails_input(is_guardrail_enabled=False, guardrail_arn=STORED_ARN)
        )

        updated: BedrockGuardrailsModel = update_bot.call_args.kwargs[
            "bedrock_guardrails"
        ]
        self.assertEqual(updated.guardrail_arn, "")
        self.assertEqual(updated.guardrail_version, "")
        assert output.bedrock_guardrails is not None
        self.assertEqual(output.bedrock_guardrails.guardrail_arn, "")

    def test_new_guardrail_has_no_ids(self, find_bot_by_id, update_bot, _):
        # The Guardrail is created by the embedding state machine.
        find_bot_by_id.return_value = _existing_bot()
        self._modify(_guardrails_input(guardrail_arn=STORED_ARN, guardrail_version="1"))

        updated: BedrockGuardrailsModel = update_bot.call_args.kwargs[
            "bedrock_guardrails"
        ]
        self.assertEqual(updated.guardrail_arn, "")
        self.assertEqual(updated.guardrail_version, "")


if __name__ == "__main__":
    unittest.main()
