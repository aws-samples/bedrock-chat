import os
import sys

sys.path.insert(0, ".")
os.environ.setdefault("BEDROCK_REGION", "us-east-1")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

import unittest
from unittest.mock import MagicMock, patch

from app.repositories.models.custom_bot import BotModel
from app.repositories.models.custom_bot_kb import (
    BedrockKnowledgeBaseModel,
    OpenSearchParamsModel,
    SearchParamsModel,
)
from embedding_statemachine.bedrock_knowledge_base import (
    finalize_custom_bot_build as finalize,
)

USER_ID = "user1"
BOT_ID = "bot1"
BASE_OUTPUTS = {"OwnerUserId": USER_ID, "BotId": BOT_ID}


def _event(
    added: list[str] | None = None,
    unchanged: list[str] | None = None,
    deleted: list[str] | None = None,
    data_sources: list[dict] | None = None,
) -> dict:
    event: dict = {"OwnerUserId": USER_ID, "BotId": BOT_ID}
    if added or unchanged or deleted:
        event["FilesDiff"] = {
            "Added": added or [],
            "Unchanged": unchanged or [],
            "Deleted": deleted or [],
        }
    if data_sources is not None:
        event["DataSources"] = data_sources
    return event


def _bot(
    type: str | None,
    knowledge_base_id: str | None,
    data_source_ids: list[str] | None,
) -> BotModel:
    bot = MagicMock(spec=BotModel)
    bot.bedrock_knowledge_base = BedrockKnowledgeBaseModel(
        type=type,  # type: ignore[arg-type]
        embeddings_model="titan_v2",
        open_search=OpenSearchParamsModel(analyzer=None),
        chunking_configuration=None,
        search_params=SearchParamsModel(max_results=20, search_type="hybrid"),
        knowledge_base_id=knowledge_base_id,
        data_source_ids=data_source_ids,
    )
    return bot


class TestFinalizeCustomBotBuild(unittest.TestCase):
    def _run(
        self, event: dict, outputs: dict[str, str], bot: BotModel | None = None
    ) -> dict:
        response = {
            "Stacks": [
                {
                    "Outputs": [
                        {"OutputKey": key, "OutputValue": value}
                        for key, value in {**BASE_OUTPUTS, **outputs}.items()
                    ]
                }
            ]
        }
        with patch.object(
            finalize.cfn, "describe_stacks", return_value=response
        ) as self.describe_stacks, patch.object(
            finalize, "update_knowledge_base_id"
        ) as self.update_knowledge_base_id, patch.object(
            finalize, "update_guardrails_params"
        ) as self.update_guardrails_params, patch.object(
            finalize, "find_bot_by_id", return_value=bot
        ) as self.find_bot_by_id:
            return finalize.handler(event, None)

    @staticmethod
    def _targets(result: dict) -> list[tuple[str, str]]:
        return [
            (data_source["KnowledgeBaseId"], data_source["DataSourceId"])
            for data_source in result["DataSources"]
        ]

    def test_reads_outputs_of_per_bot_stack(self):
        self._run(_event(), {})
        self.describe_stacks.assert_called_once_with(StackName=f"BrChatKbStack{BOT_ID}")

    def test_no_outputs_fails(self):
        with patch.object(
            finalize.cfn, "describe_stacks", return_value={"Stacks": [{}]}
        ), self.assertRaises(ValueError):
            finalize.handler(_event(), None)

    def test_data_sources_from_event_are_used_with_files_diff(self):
        result = self._run(
            _event(
                added=["a.pdf"],
                data_sources=[
                    {"KnowledgeBaseId": "SHARED_KB", "DataSourceId": "SHARED_DS"}
                ],
            ),
            {},
        )
        self.assertEqual(self._targets(result), [("SHARED_KB", "SHARED_DS")])
        self.assertEqual(
            result["DataSources"][0]["FilesDiffs"],
            [
                {
                    "OwnerUserId": USER_ID,
                    "BotId": BOT_ID,
                    "Added": ["a.pdf"],
                    "Unchanged": [],
                    "Deleted": [],
                }
            ],
        )
        self.update_knowledge_base_id.assert_not_called()
        self.find_bot_by_id.assert_not_called()

    def test_dedicated_knowledge_base_from_stack_outputs(self):
        result = self._run(
            _event(added=["a.pdf"]),
            {
                "KnowledgeBaseId": "DEDICATED_KB",
                "DataSource0": "DEDICATED_DS0",
                "DataSourceIdWebCrawler": "DEDICATED_DS_WEB",
            },
        )
        self.assertCountEqual(
            self._targets(result),
            [("DEDICATED_KB", "DEDICATED_DS0"), ("DEDICATED_KB", "DEDICATED_DS_WEB")],
        )
        self.update_knowledge_base_id.assert_called_once()
        args = self.update_knowledge_base_id.call_args.args
        self.assertEqual(args[:3], (USER_ID, BOT_ID, "DEDICATED_KB"))
        self.assertCountEqual(args[3], ["DEDICATED_DS0", "DEDICATED_DS_WEB"])

    def test_dedicated_bot_without_knowledge_base_in_stack_ingests_nothing(self):
        # When all files and URLs are deleted, `BrChatKbStack{botId}` no longer has a
        # Knowledge Base, while the bot record still points to the deleted one.
        result = self._run(
            _event(deleted=["a.pdf"]),
            {},
            _bot("dedicated", "DELETED_KB", ["DELETED_DS"]),
        )
        self.assertEqual(result["DataSources"], [])
        self.update_knowledge_base_id.assert_not_called()

    def test_existing_knowledge_base_is_recorded_without_data_sources(self):
        # Documents are never ingested into a Knowledge Base outside this application.
        # The bot record may still return the previous shared Knowledge Base.
        result = self._run(
            _event(unchanged=["a.pdf"]),
            {"KnowledgeBaseId": "EXISTING_KB"},
            _bot("shared", "SHARED_KB", ["SHARED_DS"]),
        )
        self.assertEqual(result["DataSources"], [])
        self.update_knowledge_base_id.assert_called_once_with(
            USER_ID, BOT_ID, "EXISTING_KB", []
        )
        self.find_bot_by_id.assert_not_called()

    def test_shared_bot_with_files_diff_falls_back_to_record(self):
        # Without a shared Knowledge Base synchronization, the event has no
        # `DataSources`, and `BrChatKbStack{botId}` has no Knowledge Base.
        result = self._run(
            _event(added=["a.pdf"], deleted=["b.pdf"]),
            {},
            _bot("shared", "SHARED_KB", ["SHARED_DS"]),
        )
        self.assertEqual(self._targets(result), [("SHARED_KB", "SHARED_DS")])
        files_diff = result["DataSources"][0]["FilesDiffs"][0]
        self.assertEqual(files_diff["Added"], ["a.pdf"])
        self.assertEqual(files_diff["Deleted"], ["b.pdf"])
        self.update_knowledge_base_id.assert_not_called()

    def test_shared_bot_without_recorded_knowledge_base_fails(self):
        with self.assertRaises(ValueError):
            self._run(_event(added=["a.pdf"]), {}, _bot("shared", None, None))

    def test_guardrail_from_stack_outputs(self):
        self._run(
            _event(),
            {"GuardrailArn": "GUARDRAIL_ARN", "GuardrailVersion": "1"},
        )
        self.update_guardrails_params.assert_called_once_with(
            USER_ID, BOT_ID, "GUARDRAIL_ARN", "1"
        )

    def test_lock_is_passed_through(self):
        event = {**_event(), "Lock": {"LockId": "LOCK"}}
        result = self._run(event, {})
        self.assertEqual(result["Lock"], {"LockId": "LOCK"})


if __name__ == "__main__":
    unittest.main()
