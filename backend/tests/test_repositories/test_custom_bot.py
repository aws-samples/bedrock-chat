import sys
import unittest

sys.path.insert(0, ".")

from app.repositories.common import RecordNotFoundError, ResourceConflictError
from app.repositories.custom_bot import (
    exists_bot_by_id,
    find_owner_user_ids_by_bot_id,
    alias_exists,
    delete_alias_by_id,
    delete_bot_by_id,
    delete_bot_publication,
    find_alias_by_bot_id,
    find_all_published_bots,
    find_bot_by_id,
    find_owned_bots_by_user_id,
    find_pinned_public_bots,
    find_recently_used_bots_by_user_id,
    find_starred_bots_by_user_id,
    remove_alias_last_used_time,
    remove_bot_last_used_time,
    store_alias,
    store_bot,
    update_alias_is_origin_accessible,
    update_alias_last_used_time,
    update_alias_star_status,
    update_bot,
    update_bot_last_used_time,
    update_bot_publication,
    update_bot_shared_status,
    update_bot_star_status,
    update_bot_stats,
    update_guardrails_params,
    update_knowledge_base_id,
)
from app.repositories.models.custom_bot import (
    ActiveModelsModel,
    AgentModel,
    BotAliasModel,
    ConversationQuickStarterModel,
    GenerationParamsModel,
    KnowledgeModel,
    PlainToolModel,
    ReasoningParamsModel,
)
from app.repositories.models.custom_bot_guardrails import BedrockGuardrailsModel
from app.repositories.models.custom_bot_kb import (
    AnalyzerParamsModel,
    BedrockKnowledgeBaseModel,
    FixedSizeParamsModel,
    OpenSearchParamsModel,
)
from app.repositories.models.custom_bot_kb import (
    SearchParamsModel as SearchParamsModelKB,
)
from app.usecases.bot import fetch_all_bots
from app.utils import get_current_time
from tests.test_repositories.utils.bot_factory import (
    _create_test_bot_model,
    create_test_partial_shared_bot,
    create_test_pinned_public_bot,
    create_test_private_bot,
    create_test_public_bot,
    create_test_published_bot,
)


class TestCustomBotRepository(unittest.TestCase):
    def tearDown(self) -> None:
        # The tests delete their bots at the end. If a test fails before that,
        # delete the bot here: `store_bot` does not overwrite an existing bot,
        # so the bot left would make the following tests fail.
        for bot_id in ["1", "kb-keep", "gr-keep", "kb-add", "kb-clear"]:
            try:
                delete_bot_by_id("user1", bot_id)
            except RecordNotFoundError:
                pass

    def test_store_and_find_bot(self):
        bot = _create_test_bot_model(
            id="1",
            title="Test Bot",
            description="Test Bot Description",
            instruction="Test Bot Prompt",
            shared_scope="all",
            shared_status="shared",
            is_starred=False,
            owner_user_id="user1",
            knowledge=KnowledgeModel(
                source_urls=["https://aws.amazon.com/"],
                sitemap_urls=["https://aws.amazon.sitemap.xml"],
                filenames=["test.txt"],
                s3_urls=["s3://test-user/test-bot/"],
            ),
            published_api_stack_name="TestApiStack",
            published_api_datetime=1627984879,
            published_api_codebuild_id="TestCodeBuildId",
            display_retrieved_chunks=True,
            prompt_caching_enabled=False,
            conversation_quick_starters=[
                ConversationQuickStarterModel(title="QS title", example="QS example")
            ],
            bedrock_knowledge_base=BedrockKnowledgeBaseModel(
                type="dedicated",
                embeddings_model="titan_v2",
                open_search=OpenSearchParamsModel(
                    analyzer=AnalyzerParamsModel(
                        character_filters=["icu_normalizer"],
                        tokenizer="kuromoji_tokenizer",
                        token_filters=["kuromoji_baseform"],
                    )
                ),
                search_params=SearchParamsModelKB(
                    max_results=20,
                    search_type="hybrid",
                ),
                chunking_configuration=FixedSizeParamsModel(
                    chunking_strategy="fixed_size",
                    max_tokens=2000,
                    overlap_percentage=0,
                ),
                parsing_model="anthropic.claude-3-5-sonnet-v1",
                web_crawling_scope="DEFAULT",
            ),
            bedrock_guardrails=BedrockGuardrailsModel(
                is_guardrail_enabled=True,
                hate_threshold=0,
                insults_threshold=0,
                sexual_threshold=0,
                violence_threshold=0,
                misconduct_threshold=0,
                grounding_threshold=0.0,
                relevance_threshold=0.0,
                guardrail_arn="arn:aws:guardrail",
                guardrail_version="v1",
            ),
        )
        store_bot(bot)

        # Assert bot is stored and reconstructed correctly
        bot = find_bot_by_id("1")
        self.assertEqual(bot.id, "1")
        self.assertEqual(bot.title, "Test Bot")
        self.assertEqual(bot.description, "Test Bot Description")
        self.assertEqual(bot.instruction, "Test Bot Prompt")
        self.assertEqual(bot.create_time, 1627984879.9)
        self.assertEqual(bot.last_used_time, 1627984879.9)
        self.assertEqual(bot.is_starred, False)

        self.assertEqual(bot.generation_params.max_tokens, 2000)
        self.assertEqual(bot.generation_params.top_k, 250)
        self.assertEqual(bot.generation_params.top_p, 0.999)
        self.assertEqual(bot.generation_params.temperature, 0.6)
        self.assertEqual(bot.generation_params.reasoning_params.budget_tokens, 1024)

        self.assertEqual(bot.owner_user_id, "user1")
        self.assertEqual(bot.shared_scope, "all")
        self.assertEqual(bot.shared_status, "shared")
        self.assertEqual(bot.allowed_cognito_users, [])
        self.assertEqual(bot.allowed_cognito_groups, [])

        self.assertEqual(bot.knowledge.source_urls, ["https://aws.amazon.com/"])
        self.assertEqual(bot.knowledge.sitemap_urls, ["https://aws.amazon.sitemap.xml"])
        self.assertEqual(bot.knowledge.filenames, ["test.txt"])
        self.assertEqual(bot.knowledge.s3_urls, ["s3://test-user/test-bot/"])
        self.assertEqual(bot.prompt_caching_enabled, False)
        self.assertEqual(bot.sync_status, "RUNNING")
        self.assertEqual(bot.sync_status_reason, "reason")
        self.assertEqual(bot.sync_last_exec_id, "")
        self.assertEqual(bot.published_api_stack_name, "TestApiStack")
        self.assertEqual(bot.published_api_datetime, 1627984879)
        self.assertEqual(len(bot.conversation_quick_starters), 1)
        self.assertEqual(bot.conversation_quick_starters[0].title, "QS title")
        self.assertEqual(bot.conversation_quick_starters[0].example, "QS example")
        self.assertEqual(bot.bedrock_knowledge_base.type, "dedicated")
        self.assertEqual(bot.bedrock_knowledge_base.embeddings_model, "titan_v2")
        self.assertEqual(
            bot.bedrock_knowledge_base.chunking_configuration.max_tokens, 2000
        )
        self.assertEqual(
            bot.bedrock_knowledge_base.chunking_configuration.overlap_percentage, 0
        )

        self.assertEqual(
            bot.bedrock_knowledge_base.open_search.analyzer.character_filters,
            ["icu_normalizer"],
        )
        self.assertEqual(
            bot.bedrock_knowledge_base.open_search.analyzer.tokenizer,
            "kuromoji_tokenizer",
        )
        self.assertEqual(
            bot.bedrock_knowledge_base.open_search.analyzer.token_filters,
            ["kuromoji_baseform"],
        )
        self.assertEqual(bot.bedrock_knowledge_base.search_params.max_results, 20)
        self.assertEqual(bot.bedrock_knowledge_base.search_params.search_type, "hybrid")
        self.assertEqual(bot.bedrock_guardrails.is_guardrail_enabled, True)
        self.assertEqual(bot.bedrock_guardrails.hate_threshold, 0)
        self.assertEqual(bot.bedrock_guardrails.insults_threshold, 0)
        self.assertEqual(bot.bedrock_guardrails.sexual_threshold, 0)
        self.assertEqual(bot.bedrock_guardrails.violence_threshold, 0)
        self.assertEqual(bot.bedrock_guardrails.misconduct_threshold, 0)
        self.assertEqual(bot.bedrock_guardrails.grounding_threshold, 0.0)
        self.assertEqual(bot.bedrock_guardrails.relevance_threshold, 0.0)
        self.assertEqual(bot.bedrock_guardrails.guardrail_arn, "arn:aws:guardrail")
        self.assertEqual(bot.bedrock_guardrails.guardrail_version, "v1")

        # Assert bot is stored in user1's bot list
        bot = find_owned_bots_by_user_id("user1")
        self.assertEqual(len(bot), 1)
        self.assertEqual(bot[0].id, "1")
        self.assertEqual(bot[0].title, "Test Bot")
        self.assertEqual(bot[0].create_time, 1627984879.9)
        self.assertEqual(bot[0].last_used_time, 1627984879.9)
        self.assertEqual(bot[0].is_starred, False)
        self.assertEqual(bot[0].is_starred, False)
        self.assertEqual(bot[0].description, "Test Bot Description")

        delete_bot_by_id("user1", "1")
        bot = find_owned_bots_by_user_id("user1")
        self.assertEqual(len(bot), 0)

    def test_update_bot_last_used_time(self):
        bot = create_test_private_bot("1", False, "user1")
        store_bot(bot)
        update_bot_last_used_time("user1", "1")

        bot = find_bot_by_id("1")
        self.assertIsNotNone(bot.last_used_time)
        self.assertNotEqual(bot.last_used_time, 1627984879.9)
        self.assertEqual(bot.display_retrieved_chunks, True)

        delete_bot_by_id("user1", "1")

    def test_update_bot_star_status(self):
        bot = create_test_private_bot("1", False, "user1")
        store_bot(bot)
        update_bot_star_status("user1", "1", True)

        bot = find_bot_by_id("1")
        self.assertEqual(bot.is_starred, True)

        update_bot_star_status("user1", "1", False)
        bot = find_bot_by_id("1")
        self.assertEqual(bot.is_starred, False)

        delete_bot_by_id("user1", "1")

    def test_update_alias_star_status(self):
        bot = create_test_private_bot("1", False, "user1")
        store_bot(bot)
        alias_for_1 = BotAliasModel.from_bot_for_initial_alias(bot)
        store_alias("user1", alias_for_1)
        update_alias_star_status("user1", alias_for_1.original_bot_id, True)

        bots = find_starred_bots_by_user_id("user1")
        self.assertEqual(len(bots), 1)

        found_bot = bots[0]
        self.assertEqual(found_bot.is_starred, True)

        delete_alias_by_id("user1", "1")
        delete_bot_by_id("user1", "1")

    def test_update_delete_bot_publication(self):
        bot = create_test_public_bot("1", False, "user1")
        store_bot(bot)
        update_bot_publication("user1", "1", "api1", "build1")

        bot = find_bot_by_id("1")
        # NOTE: Stack naming rule: ApiPublishmentStack{published_api_id}.
        # See bedrock-chat-stack.ts > `ApiPublishmentStack`
        self.assertEqual(bot.published_api_stack_name, "ApiPublishmentStackapi1")
        self.assertIsNotNone(bot.published_api_datetime)
        self.assertEqual(bot.published_api_codebuild_id, "build1")

        delete_bot_publication("user1", "1")
        bot = find_bot_by_id("1")
        self.assertIsNone(bot.published_api_stack_name)
        self.assertIsNone(bot.published_api_datetime)
        self.assertIsNone(bot.published_api_codebuild_id)

        delete_bot_by_id("user1", "1")

    def test_update_knowledge_base_id(self):
        bot = create_test_private_bot(
            "1",
            False,
            "user1",
            bedrock_knowledge_base=BedrockKnowledgeBaseModel(
                type="dedicated",
                embeddings_model="titan_v2",
                open_search=OpenSearchParamsModel(
                    analyzer=AnalyzerParamsModel(
                        character_filters=["icu_normalizer"],
                        tokenizer="kuromoji_tokenizer",
                        token_filters=["kuromoji_baseform"],
                    )
                ),
                search_params=SearchParamsModelKB(
                    max_results=20,
                    search_type="hybrid",
                ),
                chunking_configuration=FixedSizeParamsModel(
                    chunking_strategy="fixed_size",
                ),
            ),
        )
        store_bot(bot)
        update_knowledge_base_id("user1", "1", "kb1", ["ds1", "ds2"])
        bot = find_bot_by_id("1")
        self.assertEqual(bot.bedrock_knowledge_base.knowledge_base_id, "kb1")
        self.assertEqual(bot.bedrock_knowledge_base.data_source_ids, ["ds1", "ds2"])
        delete_bot_by_id("user1", "1")

    def test_update_bot(self):
        bot = create_test_private_bot("1", False, "user1")
        store_bot(bot)
        update_bot(
            "user1",
            "1",
            title="Updated Title",
            description="Updated Description",
            instruction="Updated Instruction",
            generation_params=GenerationParamsModel(
                max_tokens=2500,
                top_k=250,
                top_p=0.99,
                temperature=0.2,
                stop_sequences=["Human: ", "Assistant: "],
                reasoning_params=ReasoningParamsModel(budget_tokens=2048),
            ),
            agent=AgentModel(
                tools=[
                    PlainToolModel(
                        tool_type="plain",
                        name="updated_tool",
                        description="updated description",
                    ),
                ]
            ),
            knowledge=KnowledgeModel(
                source_urls=["https://updated.com/"],
                sitemap_urls=["https://updated.xml"],
                filenames=["updated.txt"],
                s3_urls=["s3://test-user/test-bot/"],
            ),
            prompt_caching_enabled=True,
            sync_status="RUNNING",
            sync_status_reason="reason",
            display_retrieved_chunks=False,
            conversation_quick_starters=[
                ConversationQuickStarterModel(title="QS title", example="QS example")
            ],
            bedrock_knowledge_base=BedrockKnowledgeBaseModel(
                type="dedicated",
                embeddings_model="titan_v2",
                open_search=OpenSearchParamsModel(
                    analyzer=AnalyzerParamsModel(
                        character_filters=["icu_normalizer"],
                        tokenizer="kuromoji_tokenizer",
                        token_filters=["kuromoji_baseform"],
                    )
                ),
                search_params=SearchParamsModelKB(
                    max_results=20,
                    search_type="hybrid",
                ),
                chunking_configuration=FixedSizeParamsModel(
                    chunking_strategy="fixed_size",
                    max_tokens=2500,
                    overlap_percentage=20,
                ),
            ),
            bedrock_guardrails=BedrockGuardrailsModel(
                is_guardrail_enabled=True,
                hate_threshold=1,
                insults_threshold=2,
                sexual_threshold=3,
                violence_threshold=4,
                misconduct_threshold=5,
                grounding_threshold=0.1,
                relevance_threshold=0.2,
                guardrail_arn="arn:aws:guardrail",
                guardrail_version="v1",
            ),
            active_models=ActiveModelsModel(),
        )

        bot = find_bot_by_id("1")
        self.assertEqual(bot.title, "Updated Title")
        self.assertEqual(bot.description, "Updated Description")
        self.assertEqual(bot.instruction, "Updated Instruction")

        self.assertEqual(bot.generation_params.max_tokens, 2500)
        self.assertEqual(bot.generation_params.top_k, 250)
        self.assertEqual(bot.generation_params.top_p, 0.99)
        self.assertEqual(bot.generation_params.temperature, 0.2)
        self.assertEqual(bot.generation_params.reasoning_params.budget_tokens, 2048)

        self.assertEqual(bot.agent.tools[0].name, "updated_tool")
        self.assertEqual(bot.agent.tools[0].description, "updated description")

        self.assertEqual(bot.knowledge.source_urls, ["https://updated.com/"])
        self.assertEqual(bot.knowledge.sitemap_urls, ["https://updated.xml"])
        self.assertEqual(bot.knowledge.filenames, ["updated.txt"])
        self.assertEqual(bot.prompt_caching_enabled, True)
        self.assertEqual(bot.sync_status, "RUNNING")
        self.assertEqual(bot.sync_status_reason, "reason")
        self.assertEqual(bot.display_retrieved_chunks, False)
        self.assertEqual(len(bot.conversation_quick_starters), 1)
        self.assertEqual(bot.conversation_quick_starters[0].title, "QS title")
        self.assertEqual(bot.conversation_quick_starters[0].example, "QS example")

        self.assertEqual(bot.bedrock_knowledge_base.type, "dedicated")
        self.assertEqual(bot.bedrock_knowledge_base.embeddings_model, "titan_v2")
        self.assertEqual(
            bot.bedrock_knowledge_base.chunking_configuration.max_tokens, 2500
        )
        self.assertEqual(
            bot.bedrock_knowledge_base.chunking_configuration.overlap_percentage, 20
        )
        self.assertEqual(
            bot.bedrock_knowledge_base.open_search.analyzer.character_filters,
            ["icu_normalizer"],
        )
        self.assertEqual(
            bot.bedrock_knowledge_base.open_search.analyzer.tokenizer,
            "kuromoji_tokenizer",
        )
        self.assertEqual(
            bot.bedrock_knowledge_base.open_search.analyzer.token_filters,
            ["kuromoji_baseform"],
        )
        self.assertEqual(bot.bedrock_knowledge_base.search_params.max_results, 20)
        self.assertEqual(bot.bedrock_knowledge_base.search_params.search_type, "hybrid")
        self.assertEqual(bot.bedrock_guardrails.is_guardrail_enabled, True)
        self.assertEqual(bot.bedrock_guardrails.hate_threshold, 1)
        self.assertEqual(bot.bedrock_guardrails.insults_threshold, 2)
        self.assertEqual(bot.bedrock_guardrails.sexual_threshold, 3)
        self.assertEqual(bot.bedrock_guardrails.violence_threshold, 4)
        self.assertEqual(bot.bedrock_guardrails.misconduct_threshold, 5)
        self.assertEqual(bot.bedrock_guardrails.grounding_threshold, 0.1)
        self.assertEqual(bot.bedrock_guardrails.relevance_threshold, 0.2)
        # The Guardrail is recorded only by the embedding state machine (`update_guardrails_params`).
        self.assertEqual(bot.bedrock_guardrails.guardrail_arn, "")
        self.assertEqual(bot.bedrock_guardrails.guardrail_version, "")

        delete_bot_by_id("user1", "1")

    def _update_bot_knowledge_base(
        self,
        bot_id: str,
        knowledge: KnowledgeModel,
        bedrock_knowledge_base: BedrockKnowledgeBaseModel,
        bedrock_guardrails: BedrockGuardrailsModel | None = None,
    ):
        update_bot(
            "user1",
            bot_id,
            title="Updated Title",
            description="",
            instruction="",
            generation_params=GenerationParamsModel(
                max_tokens=2000,
                top_k=250,
                top_p=0.999,
                temperature=0.6,
                stop_sequences=[],
                reasoning_params=ReasoningParamsModel(budget_tokens=1024),
            ),
            agent=AgentModel(tools=[]),
            knowledge=knowledge,
            prompt_caching_enabled=False,
            sync_status="QUEUED",
            sync_status_reason="",
            display_retrieved_chunks=True,
            conversation_quick_starters=[],
            bedrock_knowledge_base=bedrock_knowledge_base,
            bedrock_guardrails=bedrock_guardrails,
            active_models=ActiveModelsModel(),
        )

    @staticmethod
    def _shared_knowledge_base(
        search_type: str = "hybrid",
        knowledge_base_id: str | None = None,
        data_source_ids: list[str] | None = None,
    ) -> BedrockKnowledgeBaseModel:
        return BedrockKnowledgeBaseModel(
            type="shared",
            embeddings_model="titan_v2",
            open_search=OpenSearchParamsModel(analyzer=None),
            search_params=SearchParamsModelKB(
                max_results=20,
                search_type=search_type,  # type: ignore[arg-type]
            ),
            chunking_configuration=None,
            knowledge_base_id=knowledge_base_id,
            data_source_ids=data_source_ids,
        )

    def test_update_bot_keeps_knowledge_base_ids(self):
        # The embedding state machine writes the IDs after the bot was read for the update.
        knowledge = KnowledgeModel(
            source_urls=[], sitemap_urls=[], filenames=["a.txt"], s3_urls=[]
        )
        store_bot(
            create_test_private_bot(
                "kb-keep",
                False,
                "user1",
                knowledge=knowledge,
                bedrock_knowledge_base=self._shared_knowledge_base(),
            )
        )
        update_knowledge_base_id("user1", "kb-keep", "kb1", ["ds1"])
        self._update_bot_knowledge_base(
            "kb-keep", knowledge, self._shared_knowledge_base(search_type="semantic")
        )

        bot = find_bot_by_id("kb-keep")
        self.assertEqual(bot.title, "Updated Title")
        self.assertEqual(
            bot.bedrock_knowledge_base.search_params.search_type, "semantic"
        )
        self.assertEqual(bot.bedrock_knowledge_base.knowledge_base_id, "kb1")
        self.assertEqual(bot.bedrock_knowledge_base.data_source_ids, ["ds1"])
        delete_bot_by_id("user1", "kb-keep")

    def test_update_bot_keeps_guardrail_ids(self):
        # The embedding state machine writes the IDs. Values passed by the caller are ignored.
        def guardrails(arn: str, version: str) -> BedrockGuardrailsModel:
            return BedrockGuardrailsModel(
                is_guardrail_enabled=True,
                hate_threshold=1,
                insults_threshold=0,
                sexual_threshold=0,
                violence_threshold=0,
                misconduct_threshold=0,
                grounding_threshold=0,
                relevance_threshold=0,
                guardrail_arn=arn,
                guardrail_version=version,
            )

        knowledge = KnowledgeModel(
            source_urls=[], sitemap_urls=[], filenames=["a.txt"], s3_urls=[]
        )
        store_bot(
            create_test_private_bot(
                "gr-keep",
                False,
                "user1",
                knowledge=knowledge,
                bedrock_knowledge_base=self._shared_knowledge_base(),
                bedrock_guardrails=guardrails("", ""),
            )
        )
        update_guardrails_params("user1", "gr-keep", "arn:aws:guardrail", "1")
        self._update_bot_knowledge_base(
            "gr-keep",
            knowledge,
            self._shared_knowledge_base(),
            guardrails("arn:aws:guardrail:other", "DRAFT"),
        )

        bot = find_bot_by_id("gr-keep")
        self.assertEqual(bot.bedrock_guardrails.hate_threshold, 1)
        self.assertEqual(bot.bedrock_guardrails.guardrail_arn, "arn:aws:guardrail")
        self.assertEqual(bot.bedrock_guardrails.guardrail_version, "1")
        delete_bot_by_id("user1", "gr-keep")

    def test_update_bot_adds_knowledge_base(self):
        store_bot(create_test_private_bot("kb-add", False, "user1"))
        self._update_bot_knowledge_base(
            "kb-add",
            KnowledgeModel(
                source_urls=[], sitemap_urls=[], filenames=["a.txt"], s3_urls=[]
            ),
            self._shared_knowledge_base(),
        )

        bot = find_bot_by_id("kb-add")
        self.assertEqual(bot.bedrock_knowledge_base.type, "shared")
        self.assertIsNone(bot.bedrock_knowledge_base.knowledge_base_id)
        delete_bot_by_id("user1", "kb-add")

    def test_update_bot_clears_knowledge_base_id_if_not_needed(self):
        store_bot(
            create_test_private_bot(
                "kb-clear",
                False,
                "user1",
                knowledge=KnowledgeModel(
                    source_urls=[], sitemap_urls=[], filenames=["a.txt"], s3_urls=[]
                ),
                bedrock_knowledge_base=self._shared_knowledge_base(),
            )
        )
        update_knowledge_base_id("user1", "kb-clear", "kb1", ["ds1"])
        self._update_bot_knowledge_base(
            "kb-clear",
            KnowledgeModel(source_urls=[], sitemap_urls=[], filenames=[], s3_urls=[]),
            self._shared_knowledge_base(
                knowledge_base_id="kb1", data_source_ids=["ds1"]
            ),
        )

        bot = find_bot_by_id("kb-clear")
        self.assertIsNone(bot.bedrock_knowledge_base.type)
        self.assertIsNone(bot.bedrock_knowledge_base.knowledge_base_id)
        delete_bot_by_id("user1", "kb-clear")

    def test_update_bot_not_found(self):
        with self.assertRaises(RecordNotFoundError):
            self._update_bot_knowledge_base(
                "kb-missing",
                KnowledgeModel(
                    source_urls=[], sitemap_urls=[], filenames=["a.txt"], s3_urls=[]
                ),
                self._shared_knowledge_base(),
            )

    def test_update_bot_stats(self):
        # Note: default count is 0
        bot = create_test_private_bot("1", False, "user1")
        store_bot(bot)
        update_bot_stats("user1", "1", 3)

        bot = find_bot_by_id("1")
        self.assertEqual(bot.usage_stats.usage_count, 3)

        delete_bot_by_id("user1", "1")


class TestBotAliasRepository(unittest.TestCase):
    def setUp(self) -> None:
        bot1 = create_test_private_bot("1", False, "user1")
        alias1 = BotAliasModel.from_bot_for_initial_alias(bot1)
        store_alias("user2", alias1)

    def tearDown(self) -> None:
        delete_alias_by_id("user2", "1")

    def test_alias_exists(self):
        self.assertTrue(alias_exists("user2", "1"))
        self.assertFalse(alias_exists("user2", "2"))

    def test_find_alias_by_bot_id(self):
        # Test finding an existing alias
        alias = find_alias_by_bot_id("user2", "1")
        self.assertEqual(alias.original_bot_id, "1")
        self.assertEqual(alias.owner_user_id, "user1")
        self.assertEqual(alias.title, "Test Bot")
        self.assertEqual(alias.description, "Test Bot Description")
        self.assertTrue(alias.is_origin_accessible)

        # Test finding a non-existent alias
        with self.assertRaises(RecordNotFoundError):
            find_alias_by_bot_id("user2", "non_existent_id")


class TestFindAllBots(unittest.TestCase):
    def setUp(self) -> None:
        # Bots owned by user1
        bot1 = create_test_private_bot(
            id="1", is_starred=False, owner_user_id="user1", last_used_time=1627984899.9
        )
        bot2 = create_test_private_bot(
            id="2",
            is_starred=True,
            owner_user_id="user1",
            last_used_time=1627984879.9,
        )
        bot3 = create_test_public_bot(
            id="3", is_starred=False, owner_user_id="user1", last_used_time=1627984859.9
        )

        # Bots owned by user2
        bot4 = create_test_private_bot(
            id="4",
            is_starred=False,
            owner_user_id="user2",
            last_used_time=1627984839.9,
        )
        # Note: latest last used time
        bot5 = create_test_public_bot(
            id="5", is_starred=False, owner_user_id="user2", last_used_time=1627984999.9
        )
        # Pinned public bot (push)
        bot6 = create_test_pinned_public_bot(
            id="6", is_starred=False, owner_user_id="user2", last_used_time=1627984899.9
        )
        # Published bot
        bot7 = create_test_published_bot(
            id="7", is_starred=False, owner_user_id="user2", last_used_time=1627984899.9
        )

        store_bot(bot1)
        store_bot(bot2)
        store_bot(bot3)
        store_bot(bot4)
        store_bot(bot5)
        store_bot(bot6)
        store_bot(bot7)

        # Use bot 5 by user1 (pull)
        alias_for_5 = BotAliasModel.from_bot_for_initial_alias(bot5)
        store_alias("user1", alias_for_5)
        # Star alias 5 for user1
        update_alias_star_status("user1", alias_for_5.original_bot_id, True)

    def tearDown(self) -> None:
        delete_bot_by_id("user1", "1")
        delete_bot_by_id("user1", "2")
        delete_bot_by_id("user1", "3")
        delete_bot_by_id("user2", "4")
        delete_bot_by_id("user2", "5")
        delete_alias_by_id("user1", "5")
        delete_bot_by_id("user2", "6")
        delete_bot_by_id("user2", "7")

    def test_find_owned_bots_by_user_id(self):
        result = find_owned_bots_by_user_id(user_id="user1")
        self.assertEqual(len(result), 3)
        # Order by last used time
        self.assertEqual(result[0].id, "1")
        self.assertEqual(result[1].id, "2")
        self.assertEqual(result[2].id, "3")

    def test_find_starred_bots_by_user_id(self):
        result = find_starred_bots_by_user_id(user_id="user1")

        self.assertEqual(len(result), 2)
        # Order by last used time
        self.assertEqual(result[0].id, "5")
        self.assertEqual(result[1].id, "2")

    def test_find_recently_used_bots_by_user_id(self):
        result = find_recently_used_bots_by_user_id(user_id="user1")

        self.assertEqual(len(result), 4)
        # Should contain 1,2,3,5
        bot_ids = [bot.id for bot in result]
        self.assertIn("1", bot_ids)
        self.assertIn("2", bot_ids)
        self.assertIn("3", bot_ids)
        self.assertIn("5", bot_ids)

    def test_limit(self):
        # Only private bots
        bots = find_owned_bots_by_user_id("user1", limit=2)
        self.assertEqual(len(bots), 2)

    def test_find_pinned_public_bots(self):
        result = find_pinned_public_bots()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].id, "6")

    def test_find_all_published_bots(self):
        bots, next_token = find_all_published_bots()
        self.assertEqual(len(bots), 1)

        bot = bots[0]
        self.assertIsNotNone(bot.published_api_stack_name)
        self.assertIsNotNone(bot.published_api_datetime)

        # Next token should be None
        self.assertIsNone(next_token)


class TestUpdateBotSharedStatus(unittest.TestCase):
    def setUp(self) -> None:
        bot1 = create_test_private_bot("1", is_starred=True, owner_user_id="user1")
        store_bot(bot1)

    def tearDown(self) -> None:
        delete_bot_by_id("user1", "1")

    def test_update_bot_shared_status(self):
        # Make public
        update_bot_shared_status(
            owner_user_id="user1",
            bot_id="1",
            shared_scope="all",
            shared_status="shared",
            allowed_group_ids=[],
            allowed_user_ids=[],
        )
        bot = find_bot_by_id("1")
        self.assertEqual(bot.shared_scope, "all")
        self.assertEqual(bot.shared_status, "shared")

        # Make partial shared
        update_bot_shared_status(
            owner_user_id="user1",
            bot_id="1",
            shared_scope="partial",
            shared_status="shared",
            allowed_group_ids=["group1"],
            allowed_user_ids=["user2"],
        )
        bot = find_bot_by_id("1")
        self.assertEqual(bot.shared_scope, "partial")
        self.assertEqual(bot.shared_status, "shared")
        self.assertEqual(bot.allowed_cognito_groups, ["group1"])
        self.assertEqual(bot.allowed_cognito_users, ["user2"])


class TestRemoveFromRecentlyUsed(unittest.TestCase):
    def setUp(self) -> None:
        # Create a bot owned by user1
        self.owned_bot = create_test_private_bot(
            id="owned_bot", is_starred=False, owner_user_id="user1"
        )
        store_bot(self.owned_bot)
        update_bot_last_used_time("user1", "owned_bot")  # Ensure it has LastUsedTime

        # Create a bot owned by user2 that user1 will use via alias
        self.shared_bot = create_test_public_bot(
            id="shared_bot", is_starred=False, owner_user_id="user2"
        )
        store_bot(self.shared_bot)

        # Create an alias for user1 to access user2's bot
        alias_for_shared = BotAliasModel.from_bot_for_initial_alias(self.shared_bot)
        store_alias("user1", alias_for_shared)
        update_alias_last_used_time("user1", "shared_bot")  # Ensure it has LastUsedTime

    def tearDown(self) -> None:
        delete_bot_by_id("user1", "owned_bot")
        delete_bot_by_id("user2", "shared_bot")
        delete_alias_by_id("user1", "shared_bot")

    def test_remove_bot_last_used_time(self):
        # Verify the bot is in recently used bots before removal
        recently_used_before = find_recently_used_bots_by_user_id("user1")
        bot_ids_before = [bot.id for bot in recently_used_before]
        self.assertIn("owned_bot", bot_ids_before)

        # Remove the bot from recently used
        remove_bot_last_used_time("user1", "owned_bot")

        # Verify the bot is no longer in recently used bots
        recently_used_after = find_recently_used_bots_by_user_id("user1")
        bot_ids_after = [bot.id for bot in recently_used_after]
        self.assertNotIn("owned_bot", bot_ids_after)

    def test_remove_alias_last_used_time(self):
        # Verify the alias is in recently used bots before removal
        recently_used_before = find_recently_used_bots_by_user_id("user1")
        bot_ids_before = [bot.id for bot in recently_used_before]
        self.assertIn("shared_bot", bot_ids_before)

        # Remove the alias from recently used
        remove_alias_last_used_time("user1", "shared_bot")

        # Verify the alias is no longer in recently used bots
        recently_used_after = find_recently_used_bots_by_user_id("user1")
        bot_ids_after = [bot.id for bot in recently_used_after]
        self.assertNotIn("shared_bot", bot_ids_after)


class TestBotIdUniqueness(unittest.TestCase):
    BOT_ID = "01MB7F4AE6EM3KG3F713RRZGA3"

    def setUp(self) -> None:
        store_bot(create_test_private_bot(self.BOT_ID, False, "user1"))

    def tearDown(self) -> None:
        delete_bot_by_id("user1", self.BOT_ID)

    def test_exists_bot_by_id(self):
        self.assertTrue(exists_bot_by_id(self.BOT_ID))
        self.assertFalse(exists_bot_by_id("01MB7F4AE6EM3KG3F713RRZGA4"))

    def test_find_owner_user_ids_by_bot_id(self):
        self.assertEqual(find_owner_user_ids_by_bot_id(self.BOT_ID), ["user1"])
        # A bot created before the uniqueness of bot IDs was checked.
        store_bot(create_test_private_bot(self.BOT_ID, False, "user2"))
        try:
            self.assertCountEqual(
                find_owner_user_ids_by_bot_id(self.BOT_ID), ["user1", "user2"]
            )
        finally:
            delete_bot_by_id("user2", self.BOT_ID)
        self.assertEqual(
            find_owner_user_ids_by_bot_id("01MB7F4AE6EM3KG3F713RRZGA4"), []
        )

    def test_store_bot_does_not_overwrite(self):
        bot = create_test_private_bot(self.BOT_ID, False, "user1")
        bot.title = "Overwritten"
        with self.assertRaises(ResourceConflictError):
            store_bot(bot)
        self.assertNotEqual(find_bot_by_id(self.BOT_ID).title, "Overwritten")


if __name__ == "__main__":
    unittest.main()
