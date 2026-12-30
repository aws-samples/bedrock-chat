import os
import sys

sys.path.insert(0, ".")
os.environ.setdefault("BEDROCK_REGION", "us-east-1")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

import unittest
from unittest.mock import MagicMock, patch

from app.repositories.common import RecordNotFoundError
from app.repositories.models.custom_bot_kb import (
    BedrockKnowledgeBaseModel,
    FixedSizeParamsModel,
    OpenSearchParamsModel,
    SearchParamsModel,
    WebCrawlingFiltersModel,
    calc_knowledge_base_hash,
)
from embedding_statemachine.bedrock_knowledge_base import (
    finalize_shared_knowledge_bases_build as finalize,
)


def _kb(
    search_type: str = "hybrid",
    max_results: int = 20,
    embeddings_model: str = "titan_v2",
    knowledge_base_id: str | None = None,
) -> BedrockKnowledgeBaseModel:
    return BedrockKnowledgeBaseModel(
        type="shared",
        embeddings_model=embeddings_model,  # type: ignore[arg-type]
        open_search=OpenSearchParamsModel(analyzer=None),
        chunking_configuration=FixedSizeParamsModel(
            max_tokens=300, overlap_percentage=20
        ),
        search_params=SearchParamsModel(
            max_results=max_results,
            search_type=search_type,  # type: ignore[arg-type]
        ),
        knowledge_base_id=knowledge_base_id,
    )


def _bot(bot_id: str, knowledge_base: BedrockKnowledgeBaseModel) -> MagicMock:
    bot = MagicMock()
    bot.id = bot_id
    bot.owner_user_id = f"user-{bot_id}"
    bot.bedrock_knowledge_base = knowledge_base
    return bot


class TestCalcKnowledgeBaseHash(unittest.TestCase):
    def test_search_params_do_not_change_hash(self):
        base = calc_knowledge_base_hash(_kb(search_type="semantic", max_results=5))
        self.assertEqual(
            base, calc_knowledge_base_hash(_kb(search_type="hybrid", max_results=5))
        )
        self.assertEqual(
            base,
            calc_knowledge_base_hash(_kb(search_type="semantic", max_results=50)),
        )

    def test_infrastructure_settings_change_hash(self):
        self.assertNotEqual(
            calc_knowledge_base_hash(_kb(embeddings_model="titan_v2")),
            calc_knowledge_base_hash(_kb(embeddings_model="cohere_multilingual_v3")),
        )

    def test_web_crawling_settings_do_not_change_hash(self):
        # Shared Knowledge Bases have no web crawler data source.
        base = calc_knowledge_base_hash(_kb())
        self.assertEqual(
            base,
            calc_knowledge_base_hash(
                _kb().model_copy(
                    update={
                        "web_crawling_scope": "HOST_ONLY",
                        "web_crawling_filters": WebCrawlingFiltersModel(
                            exclude_patterns=[".*\\.pdf"], include_patterns=[]
                        ),
                    }
                )
            ),
        )

    def test_ids_do_not_change_hash(self):
        self.assertEqual(
            calc_knowledge_base_hash(_kb()),
            calc_knowledge_base_hash(_kb(knowledge_base_id="kb-1")),
        )


class TestFinalizeSharedKnowledgeBasesBuild(unittest.TestCase):
    def setUp(self):
        self.hash = calc_knowledge_base_hash(_kb())
        self.stack_outputs = {
            "Stacks": [
                {
                    "Outputs": [
                        {
                            "OutputKey": f"KnowledgeBaseId{self.hash}",
                            "OutputValue": "kb-new",
                        },
                        {
                            "OutputKey": f"DataSource{self.hash}0",
                            "OutputValue": "ds-new",
                        },
                    ]
                }
            ]
        }
        cfn_patcher = patch.object(finalize, "cfn")
        self.cfn = cfn_patcher.start()
        self.cfn.describe_stacks.return_value = self.stack_outputs
        self.addCleanup(cfn_patcher.stop)

        update_patcher = patch.object(finalize, "update_knowledge_base_id")
        self.update_knowledge_base_id = update_patcher.start()
        self.addCleanup(update_patcher.stop)

    def _run(self, bots: list, queued_bots: list[dict]) -> dict:
        with patch.object(
            finalize, "find_shared_knowledge_base_bots", return_value=bots
        ):
            return finalize.handler(
                {
                    "QueuedBots": queued_bots,
                    "SharedKnowledgeBases": [{"KnowledgeBaseHash": self.hash}],
                },
                None,
            )

    def test_uses_stack_of_environment(self):
        with patch.dict(
            "os.environ",
            {"SHARED_KNOWLEDGE_BASES_STACK_NAME": "dev-BrChatSharedKbStack"},
        ):
            self._run([], queued_bots=[])
        self.cfn.describe_stacks.assert_called_once_with(
            StackName="dev-BrChatSharedKbStack"
        )

    def test_stale_bot_is_repointed_and_knowledge_base_fully_synced(self):
        # A bot still pointing at a KB that was replaced (old hash formula).
        stale = _bot("stale", _kb(search_type="semantic", knowledge_base_id="kb-old"))

        result = self._run([stale], queued_bots=[])

        self.update_knowledge_base_id.assert_called_once_with(
            user_id="user-stale",
            bot_id="stale",
            knowledge_base_id="kb-new",
            data_source_ids=["ds-new"],
        )
        self.assertEqual(
            result["DataSources"],
            [{"KnowledgeBaseId": "kb-new", "DataSourceId": "ds-new", "FilesDiffs": []}],
        )

    def test_stale_bot_with_queued_bot_triggers_entire_sync(self):
        stale = _bot("stale", _kb(knowledge_base_id=None))
        queued = _bot("queued", _kb(knowledge_base_id="kb-old"))
        queued_bots = [
            {
                "OwnerUserId": "user-queued",
                "BotId": "queued",
                "KnowledgeBaseHash": self.hash,
                "FilesDiff": {"Added": ["a.txt"], "Unchanged": [], "Deleted": []},
            }
        ]

        result = self._run([stale, queued], queued_bots=queued_bots)

        # The queued bot is updated by the existing queued-bot flow, the stale bot by the repoint.
        updated_bot_ids = sorted(
            call.kwargs["bot_id"]
            for call in self.update_knowledge_base_id.call_args_list
        )
        self.assertEqual(updated_bot_ids, ["queued", "stale"])
        self.assertEqual(
            result["DataSources"],
            [{"KnowledgeBaseId": "kb-new", "DataSourceId": "ds-new", "FilesDiffs": []}],
        )

    def test_up_to_date_bot_is_left_alone(self):
        current = _bot("current", _kb(knowledge_base_id="kb-new"))
        queued_bots = [
            {
                "OwnerUserId": "user-queued",
                "BotId": "queued",
                "KnowledgeBaseHash": self.hash,
                "FilesDiff": {"Added": ["a.txt"], "Unchanged": [], "Deleted": []},
            }
        ]

        result = self._run([current], queued_bots=queued_bots)

        # Only the queued bot is updated; no entire sync is needed.
        self.update_knowledge_base_id.assert_called_once()
        self.assertEqual(
            self.update_knowledge_base_id.call_args.kwargs["bot_id"], "queued"
        )
        self.assertEqual(result["DataSources"], [])

    def test_bot_without_built_knowledge_base_is_skipped(self):
        other = _bot("other", _kb(embeddings_model="cohere_multilingual_v3"))

        result = self._run([other], queued_bots=[])

        self.update_knowledge_base_id.assert_not_called()
        # With no queued bots, every built KB is synced as before.
        self.assertEqual(len(result["DataSources"]), 1)

    def test_deleted_bot_is_skipped(self):
        stale = _bot("stale", _kb(knowledge_base_id="kb-old"))
        self.update_knowledge_base_id.side_effect = RecordNotFoundError("gone")

        queued_bots = [
            {
                "OwnerUserId": "user-queued",
                "BotId": "queued",
                "KnowledgeBaseHash": "OTHER",
                "FilesDiff": {"Added": [], "Unchanged": [], "Deleted": []},
            }
        ]
        result = self._run([stale], queued_bots=queued_bots)

        self.assertEqual(result["DataSources"], [])


if __name__ == "__main__":
    unittest.main()
