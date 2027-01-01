import os
import sys

sys.path.append(".")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

import unittest
from unittest.mock import patch

from app.config import DEFAULT_GENERATION_CONFIG
from app.dependencies import get_current_user, security
from app.main import app
from app.user import User
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

VALID_BOT_ID = "01MB7F4AE6EM3KG3F713RRZGA3"

INVALID_BOT_IDS = [
    VALID_BOT_ID.lower(),
    VALID_BOT_ID[:-1],
    VALID_BOT_ID + "C",
    # Crockford's Base32 does not use I, L, O and U.
    VALID_BOT_ID[:-1] + "I",
    VALID_BOT_ID[:-1] + "U",
    VALID_BOT_ID[:-1] + " ",
    VALID_BOT_ID[:-1] + "-",
    VALID_BOT_ID[:-1] + "/",
    VALID_BOT_ID + "\n",
    VALID_BOT_ID + " X",
    "",
]

USERS = {
    "creator": User(
        id="carol",
        name="carol",
        email="carol@example.com",
        groups=["CreatingBotAllowed", "PublishAllowed"],
    ),
    "admin": User(id="dave", name="dave", email="dave@example.com", groups=["Admin"]),
}


def fake_get_current_user(token: HTTPAuthorizationCredentials) -> User:
    return USERS[token.credentials]


def fake_dependency_current_user(
    token: HTTPAuthorizationCredentials = Depends(security),
) -> User:
    return USERS[token.credentials]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bot_input_body(bot_id: str) -> dict:
    return {
        "id": bot_id,
        "title": "Test Bot",
        "instruction": "",
        "description": "",
        "generationParams": None,
        "knowledge": None,
        "displayRetrievedChunks": True,
        "conversationQuickStarters": [],
        "activeModels": {field: True for field in DEFAULT_GENERATION_CONFIG},
    }


class _RouteTestCase(unittest.TestCase):
    def setUp(self):
        # Exercise the real middleware and exception handlers in app.main;
        # only JWT verification is replaced.
        patcher = patch("app.main.get_current_user", side_effect=fake_get_current_user)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Permission checks such as `check_admin` verify the token themselves.
        app.dependency_overrides[get_current_user] = fake_dependency_current_user
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)
        self.client = TestClient(app, raise_server_exceptions=False)

    def patch_usecase(self, target: str, **kwargs):
        patcher = patch(target, **kwargs)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock


class TestCreateBotId(_RouteTestCase):
    def setUp(self):
        super().setUp()
        self.create_new_bot = self.patch_usecase("app.routes.bot.create_new_bot")

    def test_valid_bot_id_is_accepted(self):
        self.client.post(
            "/bot", json=bot_input_body(VALID_BOT_ID), headers=auth("creator")
        )
        # The mocked usecase does not return a `BotOutput`, so the response itself
        # is not checked. The request passed the validation.
        self.create_new_bot.assert_called_once()
        self.assertEqual(self.create_new_bot.call_args.args[1].id, VALID_BOT_ID)

    def test_invalid_bot_id_is_rejected(self):
        for bot_id in INVALID_BOT_IDS:
            with self.subTest(bot_id=bot_id):
                response = self.client.post(
                    "/bot", json=bot_input_body(bot_id), headers=auth("creator")
                )
                self.assertEqual(response.status_code, 422, response.text)
        self.create_new_bot.assert_not_called()


# Requests whose path contains the bot ID: (method, path, usecase, kwargs).
PATH_REQUESTS = [
    (
        "patch",
        "/bot/{}",
        "app.routes.bot.modify_owned_bot",
        {
            "json": {
                **{k: v for k, v in bot_input_body(VALID_BOT_ID).items() if k != "id"},
                "promptCachingEnabled": True,
            }
        },
    ),
    (
        "patch",
        "/bot/{}/visibility",
        "app.routes.bot.modify_bot_visibility",
        {"json": {"targetSharedScope": "private"}},
    ),
    (
        "post",
        "/bot/{}/publication",
        "app.routes.api_publication.create_bot_publication",
        {
            "json": {
                "stage": None,
                "quota": {"limit": None, "offset": None, "period": None},
                "throttle": {"rateLimit": None, "burstLimit": None},
                "allowedOrigins": ["*"],
            }
        },
    ),
    (
        "post",
        "/bot/{}/publication/api-key",
        "app.routes.api_publication.create_new_api_key",
        {"json": {"description": "key"}},
    ),
    (
        "patch",
        "/admin/bot/{}/pushed",
        "app.routes.admin.modify_pinning_status",
        {"json": {"toPinned": False}},
    ),
    (
        "patch",
        "/bot/{}/starred",
        "app.routes.bot.modify_star_status",
        {"json": {"starred": True}},
    ),
    ("get", "/bot/private/{}", "app.routes.bot.find_bot_by_id", {}),
    ("get", "/bot/summary/{}", "app.routes.bot.fetch_bot_summary", {}),
    ("delete", "/bot/{}", "app.routes.bot.remove_bot_by_id", {}),
    (
        "get",
        "/bot/{}/presigned-url?filename=a.txt&contentType=text/plain",
        "app.routes.bot.issue_presigned_url",
        {},
    ),
    (
        "delete",
        "/bot/{}/uploaded-file?filename=a.txt",
        "app.routes.bot.remove_uploaded_file",
        {},
    ),
    (
        "delete",
        "/bot/{}/recently-used",
        "app.routes.bot.remove_bot_from_recently_used",
        {},
    ),
    (
        "get",
        "/bot/{}/publication",
        "app.routes.api_publication.fetch_bot_publication",
        {},
    ),
    (
        "delete",
        "/bot/{}/publication",
        "app.routes.api_publication.remove_bot_publication",
        {},
    ),
    (
        "get",
        "/bot/{}/publication/api-key/KEY",
        "app.routes.api_publication.fetch_api_key",
        {},
    ),
    (
        "delete",
        "/bot/{}/publication/api-key/KEY",
        "app.routes.api_publication.remove_api_key",
        {},
    ),
    ("get", "/admin/bot/public/{}", "app.routes.admin.find_bot_by_id", {}),
]

# Bot IDs that can be written in a path segment.
INVALID_PATH_BOT_IDS = [
    bot_id
    for bot_id in INVALID_BOT_IDS
    if bot_id and "/" not in bot_id and "\n" not in bot_id
]


class TestPathBotId(_RouteTestCase):
    def test_invalid_bot_id_in_path_is_rejected(self):
        for method, path, usecase, kwargs in PATH_REQUESTS:
            mock = self.patch_usecase(usecase)
            for bot_id in INVALID_PATH_BOT_IDS:
                with self.subTest(path=path, bot_id=bot_id):
                    response = getattr(self.client, method)(
                        path.format(bot_id), headers=auth("admin"), **kwargs
                    )
                    self.assertEqual(response.status_code, 422, response.text)
            mock.assert_not_called()

    def test_valid_bot_id_in_path_reaches_usecase(self):
        for method, path, usecase, kwargs in PATH_REQUESTS:
            with self.subTest(path=path):
                mock = self.patch_usecase(usecase)
                getattr(self.client, method)(
                    path.format(VALID_BOT_ID), headers=auth("admin"), **kwargs
                )
                # The mocked usecases do not return valid outputs, so the responses
                # are not checked. The requests passed the validation.
                mock.assert_called_once()
                call = mock.call_args
                self.assertIn(VALID_BOT_ID, [*call.args, *call.kwargs.values()])

    def test_available_tools_accepts_new(self):
        # The frontend calls this with `new` before the bot is created.
        self.patch_usecase(
            "app.routes.bot.fetch_available_agent_tools", return_value=[]
        )
        response = self.client.get(
            "/bot/new/agent/available-tools", headers=auth("creator")
        )
        self.assertEqual(response.status_code, 200, response.text)


if __name__ == "__main__":
    unittest.main()
