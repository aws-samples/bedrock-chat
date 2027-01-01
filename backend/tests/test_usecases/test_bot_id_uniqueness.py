import sys

sys.path.insert(0, ".")

import unittest
from unittest.mock import patch

from app.repositories.common import ResourceConflictError
from app.usecases import bot as bot_usecase
from app.user import User
from tests.test_usecases.test_bot_knowledge_base import BOT_ID, _bot_input, _kb_input

USER = User(
    id="user-1",
    name="user-1",
    email="user-1@example.com",
    groups=["CreatingBotAllowed"],
)


@patch.object(bot_usecase, "start_embedding_state_machine")
@patch.object(bot_usecase, "delete_files_with_prefix_from_s3")
@patch.object(bot_usecase, "_update_s3_documents_by_diff")
@patch.object(bot_usecase, "store_bot")
@patch.object(bot_usecase, "exists_bot_by_id")
class TestCreateNewBotIdUniqueness(unittest.TestCase):
    def test_existing_bot_id_is_rejected(
        self,
        exists_bot_by_id,
        store_bot,
        update_s3_documents_by_diff,
        delete_files_with_prefix_from_s3,
        start_embedding_state_machine,
    ):
        # A bot with the same ID exists, whether it is owned by the user or not.
        exists_bot_by_id.return_value = True
        with self.assertRaises(ResourceConflictError):
            bot_usecase.create_new_bot(USER, _bot_input(_kb_input()))
        exists_bot_by_id.assert_called_once_with(BOT_ID)
        # Rejected before any file is moved or the state machine is started.
        update_s3_documents_by_diff.assert_not_called()
        delete_files_with_prefix_from_s3.assert_not_called()
        store_bot.assert_not_called()
        start_embedding_state_machine.assert_not_called()

    def test_new_bot_id_is_accepted(
        self,
        exists_bot_by_id,
        store_bot,
        update_s3_documents_by_diff,
        delete_files_with_prefix_from_s3,
        start_embedding_state_machine,
    ):
        exists_bot_by_id.return_value = False
        bot_usecase.create_new_bot(USER, _bot_input(_kb_input()))
        store_bot.assert_called_once()
        start_embedding_state_machine.assert_called_once()

    def test_conflict_on_store_does_not_start_state_machine(
        self,
        exists_bot_by_id,
        store_bot,
        update_s3_documents_by_diff,
        delete_files_with_prefix_from_s3,
        start_embedding_state_machine,
    ):
        # The bot of the same owner was created after `exists_bot_by_id`.
        exists_bot_by_id.return_value = False
        store_bot.side_effect = ResourceConflictError("exists")
        with self.assertRaises(ResourceConflictError):
            bot_usecase.create_new_bot(USER, _bot_input(_kb_input()))
        start_embedding_state_machine.assert_not_called()


if __name__ == "__main__":
    unittest.main()
