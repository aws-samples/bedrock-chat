import sys

sys.path.insert(0, ".")

import unittest
from unittest.mock import patch

from app import knowledge_base_access
from app.config import DEFAULT_GENERATION_CONFIG
from app.knowledge_base_access import ExistingKnowledgeBaseNotAllowedError
from app.repositories.models.custom_bot import BotModel, KnowledgeModel
from app.repositories.models.custom_bot_kb import (
    BedrockKnowledgeBaseModel,
    OpenSearchParamsModel,
    SearchParamsModel,
)
from app.routes.schemas.bot import BotInput, BotModifyInput, Knowledge
from app.routes.schemas.bot_kb import (
    BedrockKnowledgeBaseInput,
    DefaultParams,
    OpenSearchParams,
    SearchParams,
    WebCrawlingFilters,
)
from app.usecases import bot as bot_usecase
from tests.test_repositories.utils.bot_factory import create_test_private_bot
from app.user import User

BOT_ID = "01MB7F4AE6EM3KG3F713RRZGA3"
ALLOWED_KB_ID = "ALLOWED001"
SHARED_KB_ID = "SHARED0001"
MANAGED_KB_ID = "MANAGED001"
DEDICATED_KB_ID = "DEDICATED1"


def _kb_input(
    knowledge_base_id: str | None = None,
    exist_knowledge_base_id: str | None = None,
) -> BedrockKnowledgeBaseInput:
    return BedrockKnowledgeBaseInput(
        type="dedicated",
        embeddings_model="titan_v2",
        open_search=OpenSearchParams(analyzer=None),
        chunking_configuration=DefaultParams(),
        search_params=SearchParams(max_results=5, search_type="hybrid"),
        knowledge_base_id=knowledge_base_id,
        exist_knowledge_base_id=exist_knowledge_base_id,
    )


def _bot_input(kb_input: BedrockKnowledgeBaseInput) -> BotInput:
    return BotInput(
        id=BOT_ID,
        title="Test Bot",
        instruction="",
        description="",
        generation_params=None,
        knowledge=Knowledge(
            source_urls=[], sitemap_urls=[], filenames=["test.txt"], s3_urls=[]
        ),
        display_retrieved_chunks=True,
        conversation_quick_starters=[],
        bedrock_knowledge_base=kb_input,
        active_models={field: True for field in DEFAULT_GENERATION_CONFIG},  # type: ignore
    )


def _modify_input(kb_input: BedrockKnowledgeBaseInput) -> BotModifyInput:
    return BotModifyInput(
        title="Test Bot",
        instruction="",
        description="",
        generation_params=None,
        agent=None,
        knowledge=None,
        display_retrieved_chunks=True,
        prompt_caching_enabled=True,
        conversation_quick_starters=[],
        bedrock_knowledge_base=kb_input,
        active_models={field: True for field in DEFAULT_GENERATION_CONFIG},  # type: ignore
    )


def _existing_bot(
    knowledge_base_id: str | None = None,
    exist_knowledge_base_id: str | None = None,
) -> BotModel:
    return create_test_private_bot(
        id=BOT_ID,
        is_starred=False,
        owner_user_id="user-1",
        sync_status="SUCCEEDED",
        knowledge=KnowledgeModel(
            source_urls=[], sitemap_urls=[], filenames=["test.txt"], s3_urls=[]
        ),
        bedrock_knowledge_base=BedrockKnowledgeBaseModel(
            type="dedicated",
            embeddings_model="titan_v2",
            open_search=OpenSearchParamsModel(analyzer=None),
            chunking_configuration=None,
            search_params=SearchParamsModel(max_results=5, search_type="hybrid"),
            knowledge_base_id=knowledge_base_id,
            exist_knowledge_base_id=exist_knowledge_base_id,
        ),
    )


@patch.object(bot_usecase, "exists_bot_by_id", return_value=False)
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
@patch.object(bot_usecase, "start_embedding_state_machine")
@patch.object(bot_usecase, "delete_files_with_prefix_from_s3")
@patch.object(bot_usecase, "_update_s3_documents_by_diff")
@patch.object(bot_usecase, "store_bot")
class TestCreateNewBot(unittest.TestCase):
    def setUp(self):
        self.user = User(
            id="user-1",
            name="user-1",
            email="user-1@example.com",
            groups=["CreatingBotAllowed"],
        )

    def test_allowed_existing_knowledge_base(self, store_bot, *_):
        bot_usecase.create_new_bot(
            self.user, _bot_input(_kb_input(exist_knowledge_base_id=ALLOWED_KB_ID))
        )

        stored: BotModel = store_bot.call_args.args[0]
        assert stored.bedrock_knowledge_base is not None
        self.assertEqual(
            stored.bedrock_knowledge_base.exist_knowledge_base_id, ALLOWED_KB_ID
        )

    def test_unlisted_existing_knowledge_base_is_rejected(
        self, store_bot, update_s3, *_
    ):
        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            bot_usecase.create_new_bot(
                self.user,
                _bot_input(_kb_input(exist_knowledge_base_id="UNLISTED01")),
            )

        # Rejected before any side effects.
        update_s3.assert_not_called()
        store_bot.assert_not_called()

    def test_managed_knowledge_base_as_existing_is_rejected(self, store_bot, *_):
        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            bot_usecase.create_new_bot(
                self.user,
                _bot_input(_kb_input(exist_knowledge_base_id=MANAGED_KB_ID)),
            )

        store_bot.assert_not_called()

    def test_shared_knowledge_base_as_existing_is_rejected(self, store_bot, *_):
        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            bot_usecase.create_new_bot(
                self.user,
                _bot_input(_kb_input(exist_knowledge_base_id=SHARED_KB_ID)),
            )

        store_bot.assert_not_called()

    def test_client_supplied_knowledge_base_id_is_ignored(self, store_bot, *_):
        bot_usecase.create_new_bot(
            self.user, _bot_input(_kb_input(knowledge_base_id=SHARED_KB_ID))
        )

        stored: BotModel = store_bot.call_args.args[0]
        assert stored.bedrock_knowledge_base is not None
        self.assertIsNone(stored.bedrock_knowledge_base.knowledge_base_id)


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
@patch.object(bot_usecase, "start_embedding_state_machine")
@patch.object(bot_usecase, "update_bot")
@patch.object(bot_usecase, "find_bot_by_id")
class TestModifyOwnedBot(unittest.TestCase):
    def setUp(self):
        self.user = User(
            id="user-1",
            name="user-1",
            email="user-1@example.com",
            groups=["CreatingBotAllowed"],
        )

    def test_unlisted_existing_knowledge_base_is_rejected(
        self, find_bot_by_id, update_bot, *_
    ):
        find_bot_by_id.return_value = _existing_bot(knowledge_base_id=DEDICATED_KB_ID)

        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            bot_usecase.modify_owned_bot(
                self.user,
                BOT_ID,
                _modify_input(_kb_input(exist_knowledge_base_id="UNLISTED01")),
            )

        update_bot.assert_not_called()

    def test_shared_knowledge_base_as_existing_is_rejected(
        self, find_bot_by_id, update_bot, *_
    ):
        find_bot_by_id.return_value = _existing_bot(knowledge_base_id=DEDICATED_KB_ID)

        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            bot_usecase.modify_owned_bot(
                self.user,
                BOT_ID,
                _modify_input(_kb_input(exist_knowledge_base_id=SHARED_KB_ID)),
            )

        update_bot.assert_not_called()

    def test_unchanged_existing_knowledge_base_can_be_saved(
        self, find_bot_by_id, update_bot, *_
    ):
        # The bot was saved before the restriction. It is rejected on retrieval instead.
        find_bot_by_id.return_value = _existing_bot(
            exist_knowledge_base_id="UNLISTED01"
        )

        bot_usecase.modify_owned_bot(
            self.user,
            BOT_ID,
            _modify_input(_kb_input(exist_knowledge_base_id="UNLISTED01")),
        )

        update_bot.assert_called_once()

    def test_client_supplied_knowledge_base_id_is_ignored(
        self, find_bot_by_id, update_bot, *_
    ):
        find_bot_by_id.return_value = _existing_bot(knowledge_base_id=DEDICATED_KB_ID)

        bot_usecase.modify_owned_bot(
            self.user,
            BOT_ID,
            _modify_input(_kb_input(knowledge_base_id=SHARED_KB_ID)),
        )

        updated_kb: BedrockKnowledgeBaseModel = update_bot.call_args.kwargs[
            "bedrock_knowledge_base"
        ]
        self.assertEqual(updated_kb.knowledge_base_id, DEDICATED_KB_ID)


class TestIsEmbeddingRequired(unittest.TestCase):
    """Settings excluded from the Knowledge Base hash must still be detected where they matter."""

    def _kb_input(self, **update) -> BedrockKnowledgeBaseInput:
        # Same settings as `_existing_bot()`.
        return _kb_input().model_copy(update={"chunking_configuration": None, **update})

    def test_unchanged_settings_do_not_require_embedding(self):
        self.assertFalse(
            _modify_input(self._kb_input()).is_embedding_required(_existing_bot())
        )

    def test_search_params_do_not_require_embedding(self):
        kb_input = self._kb_input(
            search_params=SearchParams(max_results=10, search_type="semantic")
        )
        self.assertFalse(_modify_input(kb_input).is_embedding_required(_existing_bot()))

    def test_web_crawling_scope_requires_embedding(self):
        kb_input = self._kb_input(web_crawling_scope="HOST_ONLY")
        self.assertTrue(_modify_input(kb_input).is_embedding_required(_existing_bot()))

    def test_web_crawling_filters_require_embedding(self):
        kb_input = self._kb_input(
            web_crawling_filters=WebCrawlingFilters(
                exclude_patterns=[".*\\.pdf"], include_patterns=[]
            )
        )
        self.assertTrue(_modify_input(kb_input).is_embedding_required(_existing_bot()))


if __name__ == "__main__":
    unittest.main()
