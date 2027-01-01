import sys

sys.path.insert(0, ".")

import unittest
from unittest.mock import call, patch

from app.routes.schemas.bot import KnowledgeDiffInput
from app.usecases import bot as bot_usecase
from app.user import User
from tests.test_usecases.test_bot_knowledge_base import (
    BOT_ID,
    _existing_bot,
    _kb_input,
    _modify_input,
)

OWNER_ID = "user-1"
ADMIN = User(id="admin-1", name="admin-1", email="admin@example.com", groups=["Admin"])
OWNER = User(id=OWNER_ID, name=OWNER_ID, email="owner@example.com", groups=[])


def _modify_files_input():
    return _modify_input(_kb_input()).model_copy(
        update={
            "knowledge": KnowledgeDiffInput(
                source_urls=[],
                sitemap_urls=[],
                added_filenames=["added.txt"],
                deleted_filenames=["test.txt"],
                unchanged_filenames=[],
                s3_urls=[],
            )
        }
    )


@patch.object(bot_usecase, "start_embedding_state_machine")
@patch.object(bot_usecase, "update_bot")
@patch.object(bot_usecase, "delete_files_with_prefix_from_s3")
@patch.object(bot_usecase, "delete_file_from_s3")
@patch.object(bot_usecase, "move_file_in_s3")
@patch.object(bot_usecase, "find_bot_by_id")
class TestModifyOwnedBotDocuments(unittest.TestCase):
    def test_admin_edit_puts_documents_in_owner_directory(
        self,
        find_bot_by_id,
        move_file_in_s3,
        delete_file_from_s3,
        delete_files_with_prefix_from_s3,
        update_bot,
        start_embedding_state_machine,
    ):
        find_bot_by_id.return_value = _existing_bot()
        bot_usecase.modify_owned_bot(ADMIN, BOT_ID, _modify_files_input())

        # Uploaded by the admin, to the directory of the owner.
        move_file_in_s3.assert_called_once_with(
            bot_usecase.DOCUMENT_BUCKET,
            f"admin-1/{BOT_ID}/_temp/added.txt",
            f"{OWNER_ID}/{BOT_ID}/documents/added.txt",
        )
        delete_file_from_s3.assert_called_once_with(
            bot_usecase.DOCUMENT_BUCKET,
            f"{OWNER_ID}/{BOT_ID}/documents/test.txt",
            ignore_not_exist=True,
        )
        delete_files_with_prefix_from_s3.assert_called_once_with(
            bot_usecase.DOCUMENT_BUCKET, f"admin-1/{BOT_ID}/_temp/"
        )
        self.assertEqual(update_bot.call_args.args[0], OWNER_ID)
        self.assertEqual(
            start_embedding_state_machine.call_args.kwargs["user_id"], OWNER_ID
        )

    def test_owner_edit_uses_owner_directory(
        self,
        find_bot_by_id,
        move_file_in_s3,
        delete_file_from_s3,
        delete_files_with_prefix_from_s3,
        update_bot,
        start_embedding_state_machine,
    ):
        find_bot_by_id.return_value = _existing_bot()
        bot_usecase.modify_owned_bot(OWNER, BOT_ID, _modify_files_input())

        self.assertEqual(
            move_file_in_s3.call_args_list,
            [
                call(
                    bot_usecase.DOCUMENT_BUCKET,
                    f"{OWNER_ID}/{BOT_ID}/_temp/added.txt",
                    f"{OWNER_ID}/{BOT_ID}/documents/added.txt",
                )
            ],
        )
        delete_files_with_prefix_from_s3.assert_called_once_with(
            bot_usecase.DOCUMENT_BUCKET, f"{OWNER_ID}/{BOT_ID}/_temp/"
        )


if __name__ == "__main__":
    unittest.main()
