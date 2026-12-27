import sys

sys.path.insert(0, ".")
import unittest
from unittest.mock import patch

from app.repositories.models.custom_bot import KnowledgeModel
from app.repositories.models.custom_bot_kb import BedrockKnowledgeBaseModel
from app.routes.schemas.bot import BotModifyInput
from app.routes.schemas.bot_kb import BedrockKnowledgeBaseInput
from app.usecases import bot as bot_usecase
from app.user import User
from tests.test_repositories.utils.bot_factory import create_test_private_bot

_KB = '{"type":"shared","embeddings_model":"titan_v2","open_search":{"analyzer":null},"chunking_configuration":{"chunking_strategy":"default"},"search_params":{"max_results":10,"search_type":"hybrid"},"knowledge_base_id":null}'


class TestSharedKbFileOnlyModify(unittest.TestCase):
    def test_file_only_modify_keeps_id_and_requests_sync(self):
        kb_input = BedrockKnowledgeBaseInput.model_validate_json(_KB)
        stored = kb_input.model_dump()
        stored.update(
            knowledge_base_id="shared-kb-id", data_source_ids=["ds-1", "ds-2"]
        )
        bot = create_test_private_bot(
            "bot1",
            False,
            "user1",
            knowledge=KnowledgeModel.model_validate_json(
                '{"source_urls":[],"sitemap_urls":[],"filenames":["old.txt"],"s3_urls":[]}'
            ),
            bedrock_knowledge_base=BedrockKnowledgeBaseModel.model_validate(stored),
        )
        modify_input = BotModifyInput.model_validate_json(
            '{"title":"Test Bot","instruction":"","description":null,"generation_params":null,'
            '"agent":{"tools":[]},"display_retrieved_chunks":true,"prompt_caching_enabled":false,'
            '"conversation_quick_starters":null,"active_models":{},'
            '"knowledge":{"source_urls":[],"sitemap_urls":[],"s3_urls":[],'
            '"added_filenames":["new.txt"],"deleted_filenames":[],"unchanged_filenames":["old.txt"]},'
            '"bedrock_knowledge_base":%s}' % kb_input.model_dump_json()
        )
        user = User(id="user1", name="user1", email="user1@example.com", groups=[])
        with (
            patch.object(bot_usecase, "find_bot_by_id", return_value=bot),
            patch.object(bot_usecase, "update_bot") as update_bot,
            patch.object(bot_usecase, "_update_s3_documents_by_diff"),
            patch.object(bot_usecase, "delete_files_with_prefix_from_s3"),
            patch.object(bot_usecase, "start_embedding_state_machine") as start,
        ):
            bot_usecase.modify_owned_bot(user, "bot1", modify_input)

        updated = update_bot.call_args.kwargs["bedrock_knowledge_base"]
        self.assertEqual(
            (
                updated.knowledge_base_id,
                updated.data_source_ids,
                start.call_args.kwargs["sync_shared_knowledge_bases_required"],
            ),
            ("shared-kb-id", ["ds-1", "ds-2"], True),
        )
