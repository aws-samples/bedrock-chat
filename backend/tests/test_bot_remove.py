import sys

sys.path.insert(0, ".")

import unittest
from unittest.mock import MagicMock, patch

from app import bot_remove
from app.repositories.common import RecordNotFoundError

BOT_ID = "01MB7F4AE6EM3KG3F713RRZGA3"


def _event(pk: str, sk: str) -> dict:
    return {
        "Records": [
            {
                "eventName": "REMOVE",
                "dynamodb": {"Keys": {"PK": {"S": pk}, "SK": {"S": sk}}},
            }
        ]
    }


class TestBotRemoveHandler(unittest.TestCase):
    def setUp(self):
        self.mocks: dict[str, MagicMock] = {}
        for name in [
            "delete_from_s3",
            "delete_api_key_from_secret_manager",
            "delete_custom_bot_stack_by_bot_id",
            "find_owner_user_ids_by_bot_id",
            "find_stack_by_bot_id",
            "find_usage_plan_by_id",
            "delete_api_key",
            "delete_stack_by_bot_id",
        ]:
            patcher = patch.object(bot_remove, name)
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)
        # The deleted bot is no longer in `BotIdIndex`.
        self.mocks["find_owner_user_ids_by_bot_id"].return_value = []
        stack = MagicMock(api_usage_plan_id="plan1")
        self.mocks["find_stack_by_bot_id"].return_value = stack
        self.mocks["find_usage_plan_by_id"].return_value = MagicMock(key_ids=["key1"])

    def _assert_files_deleted(self, user_id: str, bot_id: str):
        self.mocks["delete_from_s3"].assert_called_once_with(user_id, bot_id)
        self.mocks["delete_api_key_from_secret_manager"].assert_called_once_with(
            user_id, bot_id, "firecrawl"
        )

    def _assert_stacks_not_deleted(self):
        self.mocks["delete_custom_bot_stack_by_bot_id"].assert_not_called()
        self.mocks["delete_api_key"].assert_not_called()
        self.mocks["delete_stack_by_bot_id"].assert_not_called()

    def test_deletes_all_resources(self):
        bot_remove.handler(_event("user1", f"BOT#{BOT_ID}"), None)

        self._assert_files_deleted("user1", BOT_ID)
        self.mocks["delete_custom_bot_stack_by_bot_id"].assert_called_once_with(BOT_ID)
        self.mocks["delete_api_key"].assert_called_once_with("key1")
        self.mocks["delete_stack_by_bot_id"].assert_called_once_with(BOT_ID)

    def test_not_published(self):
        self.mocks["find_stack_by_bot_id"].side_effect = RecordNotFoundError()
        bot_remove.handler(_event("user1", f"BOT#{BOT_ID}"), None)

        self.mocks["delete_custom_bot_stack_by_bot_id"].assert_called_once_with(BOT_ID)
        self.mocks["delete_stack_by_bot_id"].assert_not_called()

    def test_deleted_bot_still_in_index(self):
        # `BotIdIndex` is eventually consistent.
        self.mocks["find_owner_user_ids_by_bot_id"].return_value = ["user1"]
        bot_remove.handler(_event("user1", f"BOT#{BOT_ID}"), None)

        self.mocks["delete_custom_bot_stack_by_bot_id"].assert_called_once_with(BOT_ID)
        self.mocks["delete_stack_by_bot_id"].assert_called_once_with(BOT_ID)

    def test_keeps_stacks_used_by_other_users(self):
        self.mocks["find_owner_user_ids_by_bot_id"].return_value = ["user1", "user2"]
        bot_remove.handler(_event("user1", f"BOT#{BOT_ID}"), None)

        self._assert_files_deleted("user1", BOT_ID)
        self._assert_stacks_not_deleted()

    def test_bot_id_not_usable_in_stack_names(self):
        for bot_id in ["a b", "a_b", "a/b", "a#b", ""]:
            with self.subTest(bot_id=bot_id):
                for mock in self.mocks.values():
                    mock.reset_mock()
                bot_remove.handler(_event("user1", f"BOT#{bot_id}"), None)

                # The whole ID is used, even if it contains `#`.
                self._assert_files_deleted("user1", bot_id)
                self._assert_stacks_not_deleted()
                self.mocks["find_owner_user_ids_by_bot_id"].assert_not_called()

    def test_ignores_aliases(self):
        bot_remove.handler(_event("user1", f"ALIAS#{BOT_ID}"), None)

        self.mocks["delete_from_s3"].assert_not_called()
        self._assert_stacks_not_deleted()


if __name__ == "__main__":
    unittest.main()
