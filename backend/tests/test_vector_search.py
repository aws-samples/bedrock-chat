import sys

sys.path.insert(0, ".")

import unittest
from unittest.mock import MagicMock, patch

from app import knowledge_base_access, vector_search
from app.knowledge_base_access import ExistingKnowledgeBaseNotAllowedError
from app.repositories.models.custom_bot import KnowledgeModel
from app.repositories.models.custom_bot_kb import (
    BedrockKnowledgeBaseModel,
    BedrockAgentGetKnowledgeBaseResponse,
    KnowledgeBase,
    KnowledgeBaseConfiguration,
    OpenSearchParamsModel,
    SearchParamsModel,
)
from tests.test_repositories.utils.bot_factory import create_test_private_bot

ALLOWED_KB_ID = "ALLOWED001"
SHARED_KB_ID = "SHARED0001"
MANAGED_KB_ID = "MANAGED001"
DEDICATED_KB_ID = "DEDICATED1"


def _bot(
    type=None,
    knowledge_base_id=None,
    exist_knowledge_base_id=None,
):
    return create_test_private_bot(
        id="bot-1",
        is_starred=False,
        owner_user_id="user-1",
        knowledge=KnowledgeModel(
            source_urls=[],
            sitemap_urls=[],
            filenames=["test.txt"],
            s3_urls=[],
        ),
        bedrock_knowledge_base=BedrockKnowledgeBaseModel(
            type=type,
            embeddings_model="titan_v2",
            open_search=OpenSearchParamsModel(analyzer=None),
            chunking_configuration=None,
            search_params=SearchParamsModel(max_results=5, search_type="hybrid"),
            knowledge_base_id=knowledge_base_id,
            exist_knowledge_base_id=exist_knowledge_base_id,
        ),
    )


@patch.object(
    knowledge_base_access,
    "get_allowed_existing_knowledge_base_ids",
    return_value=frozenset([ALLOWED_KB_ID, SHARED_KB_ID, MANAGED_KB_ID]),
)
@patch.object(
    knowledge_base_access,
    "get_shared_knowledge_base_ids",
    return_value=frozenset([SHARED_KB_ID]),
)
@patch.object(
    knowledge_base_access,
    "is_managed_knowledge_base",
    side_effect=lambda kb_id: kb_id == MANAGED_KB_ID,
)
@patch.object(
    vector_search,
    "get_knowledge_base_info",
    return_value=BedrockAgentGetKnowledgeBaseResponse(
        knowledge_base=KnowledgeBase(
            knowledge_base_configuration=KnowledgeBaseConfiguration(type="VECTOR")
        )
    ),
)
@patch.object(vector_search, "agent_client")
class TestBedrockKnowledgeBaseSearch(unittest.TestCase):
    def _retrieve_parameter(self, agent_client: MagicMock) -> dict:
        agent_client.retrieve.assert_called_once()
        return agent_client.retrieve.call_args.kwargs

    def _filter(self, agent_client: MagicMock):
        return self._retrieve_parameter(agent_client)["retrievalConfiguration"][
            "vectorSearchConfiguration"
        ].get("filter")

    def test_shared_bot_is_filtered_by_tenant(self, agent_client, *_):
        agent_client.retrieve.return_value = {"retrievalResults": []}
        bot = _bot(type="shared", knowledge_base_id=SHARED_KB_ID)

        vector_search.search_related_docs(bot, "query")

        self.assertEqual(
            self._filter(agent_client),
            {"listContains": {"key": "tenants", "value": "BOT#bot-1"}},
        )

    def test_dedicated_bot_is_not_filtered(self, agent_client, *_):
        agent_client.retrieve.return_value = {"retrievalResults": []}
        bot = _bot(type="dedicated", knowledge_base_id=DEDICATED_KB_ID)

        vector_search.search_related_docs(bot, "query")

        self.assertEqual(
            self._retrieve_parameter(agent_client)["knowledgeBaseId"],
            DEDICATED_KB_ID,
        )
        self.assertIsNone(self._filter(agent_client))

    def test_shared_knowledge_base_is_filtered_regardless_of_bot_type(
        self, agent_client, *_
    ):
        # e.g. A bot saved with a client-supplied `knowledge_base_id` before the fix.
        agent_client.retrieve.return_value = {"retrievalResults": []}
        bot = _bot(type="dedicated", knowledge_base_id=SHARED_KB_ID)

        vector_search.search_related_docs(bot, "query")

        self.assertEqual(
            self._filter(agent_client),
            {"listContains": {"key": "tenants", "value": "BOT#bot-1"}},
        )

    def test_allowed_existing_knowledge_base(self, agent_client, *_):
        agent_client.retrieve.return_value = {"retrievalResults": []}
        bot = _bot(exist_knowledge_base_id=ALLOWED_KB_ID)

        vector_search.search_related_docs(bot, "query")

        self.assertEqual(
            self._retrieve_parameter(agent_client)["knowledgeBaseId"], ALLOWED_KB_ID
        )
        self.assertIsNone(self._filter(agent_client))

    def test_unlisted_existing_knowledge_base_is_rejected(self, agent_client, *_):
        bot = _bot(exist_knowledge_base_id="UNLISTED01")

        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            vector_search.search_related_docs(bot, "query")
        agent_client.retrieve.assert_not_called()

    def test_managed_knowledge_base_as_existing_is_rejected(self, agent_client, *_):
        # A dedicated Knowledge Base created by Bedrock Chat is rejected even if it is listed by mistake.
        bot = _bot(exist_knowledge_base_id=MANAGED_KB_ID)

        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            vector_search.search_related_docs(bot, "query")
        agent_client.retrieve.assert_not_called()

    def test_shared_knowledge_base_as_existing_is_rejected(self, agent_client, *_):
        # The shared Knowledge Base is rejected even if it is listed by mistake.
        bot = _bot(exist_knowledge_base_id=SHARED_KB_ID)

        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            vector_search.search_related_docs(bot, "query")
        agent_client.retrieve.assert_not_called()

    def test_fails_closed_if_shared_knowledge_bases_are_unknown(
        self, agent_client, _get_kb_info, _is_managed, get_shared_ids, _allowed
    ):
        get_shared_ids.side_effect = RuntimeError("DescribeStacks failed")
        bot = _bot(type="dedicated", knowledge_base_id=DEDICATED_KB_ID)

        with self.assertRaises(RuntimeError):
            vector_search.search_related_docs(bot, "query")
        agent_client.retrieve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
