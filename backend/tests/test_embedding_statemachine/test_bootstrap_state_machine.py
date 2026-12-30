import os
import sys

sys.path.insert(0, ".")
os.environ.setdefault("BEDROCK_REGION", "us-east-1")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

import unittest
from unittest.mock import MagicMock, patch

from app.repositories.models.custom_bot_kb import (
    BedrockKnowledgeBaseModel,
    OpenSearchParamsModel,
    SearchParamsModel,
    calc_knowledge_base_hash,
)
from embedding_statemachine.bedrock_knowledge_base import (
    bootstrap_state_machine as bootstrap,
)


def _kb(
    search_type: str = "hybrid", embeddings_model: str = "titan_v2"
) -> BedrockKnowledgeBaseModel:
    return BedrockKnowledgeBaseModel(
        type="shared",
        embeddings_model=embeddings_model,  # type: ignore[arg-type]
        open_search=OpenSearchParamsModel(analyzer=None),
        chunking_configuration=None,
        search_params=SearchParamsModel(
            max_results=5, search_type=search_type  # type: ignore[arg-type]
        ),
    )


def _bot(knowledge_base: BedrockKnowledgeBaseModel | None) -> MagicMock:
    bot = MagicMock()
    bot.bedrock_knowledge_base = knowledge_base
    return bot


class TestFindSharedKnowledgeBases(unittest.TestCase):
    def _run(self, bots: list) -> list:
        with patch.object(
            bootstrap, "find_shared_knowledge_base_bots", return_value=bots
        ):
            return bootstrap.find_shared_knowledge_bases()

    def test_one_knowledge_base_per_hash(self):
        # Bots that differ only in search settings share a Knowledge Base.
        result = self._run(
            [
                _bot(_kb(search_type="semantic")),
                _bot(_kb(search_type="hybrid")),
                _bot(_kb(embeddings_model="cohere_multilingual_v3")),
            ]
        )
        self.assertCountEqual(
            [knowledge_base["knowledge_base_hash"] for knowledge_base in result],
            [
                calc_knowledge_base_hash(_kb()),
                calc_knowledge_base_hash(
                    _kb(embeddings_model="cohere_multilingual_v3")
                ),
            ],
        )

    def test_bot_without_knowledge_base_is_skipped(self):
        self.assertEqual(self._run([_bot(None)]), [])


if __name__ == "__main__":
    unittest.main()
