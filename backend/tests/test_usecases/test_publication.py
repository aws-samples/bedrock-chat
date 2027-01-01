import sys

sys.path.insert(0, ".")
import unittest
from unittest.mock import MagicMock, patch

from app.routes.schemas.api_publication import ApiKeyInput
from app.usecases import publication
from app.user import User
from app.routes.schemas.api_publication import (
    BotPublishInput,
    PublishedApiQuota,
    PublishedApiThrottle,
)
from tests.test_repositories.utils.bot_factory import (
    create_test_partial_shared_bot,
    create_test_public_bot,
    create_test_published_bot,
)

BOT_ID = "bot1"
OWNER_ID = "owner"
API_KEY_ID = "key1"


def _user(user_id: str, groups: list[str]) -> User:
    return User(id=user_id, name=user_id, email=f"{user_id}@example.com", groups=groups)


OWNER = _user(OWNER_ID, ["PublishAllowed"])
ADMIN = _user("admin", ["Admin"])
OTHER_PUBLISHER = _user("other", ["PublishAllowed"])


class TestPublicationPermission(unittest.TestCase):
    """Publication endpoints must be restricted to the bot owner and admins."""

    def setUp(self):
        self.bot = create_test_published_bot(BOT_ID, OWNER_ID, is_starred=False)

        stack = MagicMock(
            stack_status="CREATE_COMPLETE",
            api_usage_plan_id="plan1",
            api_stage="api",
            api_id="restapi1",
            api_allowed_origins=["*"],
        )
        usage_plan = MagicMock(id="plan1", key_ids=[API_KEY_ID])
        usage_plan.quota.limit = None
        usage_plan.quota.offset = None
        usage_plan.quota.period = None
        usage_plan.throttle.rate_limit = None
        usage_plan.throttle.burst_limit = None
        api_key = MagicMock(
            id=API_KEY_ID,
            value="secret-value",
            description="desc",
            enabled=True,
            created_date=1627984879,
        )

        self.mocks = {}
        targets = {
            "find_bot_by_id": MagicMock(side_effect=lambda _: self.bot),
            "find_stack_by_bot_id": MagicMock(return_value=stack),
            "find_usage_plan_by_id": MagicMock(return_value=usage_plan),
            "find_api_key_by_id": MagicMock(return_value=api_key),
            "find_build_status_by_build_id": MagicMock(return_value="SUCCEEDED"),
            "create_api_key": MagicMock(return_value=api_key),
            "delete_api_key": MagicMock(),
            "delete_stack_by_bot_id": MagicMock(),
            "delete_bot_publication": MagicMock(),
        }
        for name, mock in targets.items():
            patcher = patch.object(publication, name, mock)
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)

    def _operations(self):
        return {
            "fetch_bot_publication": lambda u: publication.fetch_bot_publication(
                u, BOT_ID
            ),
            "remove_bot_publication": lambda u: publication.remove_bot_publication(
                u, BOT_ID
            ),
            "fetch_api_key": lambda u: publication.fetch_api_key(u, BOT_ID, API_KEY_ID),
            "create_new_api_key": lambda u: publication.create_new_api_key(
                u, BOT_ID, ApiKeyInput(description="desc")
            ),
            "remove_api_key": lambda u: publication.remove_api_key(
                u, BOT_ID, API_KEY_ID
            ),
        }

    def _assert_no_side_effects(self):
        for name in [
            "find_stack_by_bot_id",
            "find_api_key_by_id",
            "create_api_key",
            "delete_api_key",
            "delete_stack_by_bot_id",
            "delete_bot_publication",
        ]:
            self.mocks[name].assert_not_called()

    def test_non_owner_publisher_is_denied_on_bot_shared_with_all(self):
        for name, op in self._operations().items():
            with self.subTest(operation=name):
                with self.assertRaises(PermissionError):
                    op(OTHER_PUBLISHER)
                self._assert_no_side_effects()

    def test_non_owner_in_partial_share_is_denied(self):
        self.bot = create_test_partial_shared_bot(
            BOT_ID,
            False,
            OWNER_ID,
            allowed_cognito_users=[OTHER_PUBLISHER.id],
        )
        for name, op in self._operations().items():
            with self.subTest(operation=name):
                with self.assertRaises(PermissionError):
                    op(OTHER_PUBLISHER)
                self._assert_no_side_effects()

    def test_owner_can_fetch_api_key(self):
        key = publication.fetch_api_key(OWNER, BOT_ID, API_KEY_ID)
        self.assertEqual(key.value, "secret-value")

    def test_admin_can_fetch_api_key(self):
        key = publication.fetch_api_key(ADMIN, BOT_ID, API_KEY_ID)
        self.assertEqual(key.value, "secret-value")

    def test_owner_and_admin_are_allowed_for_all_operations(self):
        for user in [OWNER, ADMIN]:
            for name, op in self._operations().items():
                with self.subTest(user=user.id, operation=name):
                    op(user)


class TestCreateBotPublicationBotId(unittest.TestCase):
    """Only bots whose IDs are ULIDs can be published."""

    def _publish(self, bot_id: str):
        bot = create_test_public_bot(bot_id, is_starred=False, owner_user_id=OWNER_ID)
        publish_input = BotPublishInput(
            stage=None,
            quota=PublishedApiQuota(limit=None, offset=None, period=None),
            throttle=PublishedApiThrottle(rate_limit=None, burst_limit=None),
            allowed_origins=["*"],
        )
        with patch.object(
            publication, "find_bot_by_id", return_value=bot
        ), patch.object(
            publication, "start_codebuild_project", return_value="build1"
        ) as start_codebuild_project, patch.object(
            publication, "update_bot_publication"
        ) as update_bot_publication:
            try:
                publication.create_bot_publication(OWNER, bot_id, publish_input)
            finally:
                self.start_codebuild_project = start_codebuild_project
                self.update_bot_publication = update_bot_publication

    def test_ulid_bot_id_is_published(self):
        self._publish("01MB7F4AE6EM3KG3F713RRZGA3")
        self.start_codebuild_project.assert_called_once()
        self.assertEqual(
            self.start_codebuild_project.call_args.kwargs["environment_variables"][
                "PUBLISHED_API_ID"
            ],
            "01MB7F4AE6EM3KG3F713RRZGA3",
        )

    def test_non_ulid_bot_id_is_rejected(self):
        with self.assertRaises(ValueError):
            self._publish("bot1")
        self.start_codebuild_project.assert_not_called()
        self.update_bot_publication.assert_not_called()


if __name__ == "__main__":
    unittest.main()
