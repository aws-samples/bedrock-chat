import os
import sys

sys.path.append(".")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

import unittest
from unittest.mock import patch

from app.main import app
from app.user import User, UserGroup, UserWithoutGroups
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

# Users keyed by the bearer token the test client sends.
USERS = {
    "no-group": User(id="alice", name="alice", email="alice@example.com", groups=[]),
    "creator": User(
        id="carol",
        name="carol",
        email="carol@example.com",
        groups=["CreatingBotAllowed"],
    ),
    "admin": User(id="dave", name="dave", email="dave@example.com", groups=["Admin"]),
}

BOB = UserWithoutGroups(id="bob", name="bob", email="bob@example.com")
ALICE = UserWithoutGroups(id="alice", name="alice", email="alice@example.com")
DIRECTORY = {"bob": BOB, "alice": ALICE}


def fake_get_current_user(token: HTTPAuthorizationCredentials) -> User:
    return USERS[token.credentials]


def fake_get_user_by_id(id: str) -> UserWithoutGroups | None:
    return DIRECTORY.get(id)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class TestUserRoutes(unittest.TestCase):
    def setUp(self):
        # Exercise the real middleware and exception handlers in app.main;
        # only JWT verification and the Cognito lookups are replaced.
        patchers = [
            patch("app.main.get_current_user", side_effect=fake_get_current_user),
            patch("app.routes.user.get_user_by_id", side_effect=fake_get_user_by_id),
            patch("app.routes.user.search_user_by_email_prefix", return_value=[BOB]),
            patch(
                "app.routes.user.search_group_by_name_prefix",
                return_value=[UserGroup(name="team", description="")],
            ),
        ]
        self.mocks = {}
        for p in patchers:
            self.mocks[p.attribute] = p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(app, raise_server_exceptions=False)

    # GET /user/{user_id}

    def test_get_user_other_user_without_group_is_forbidden(self):
        res = self.client.get("/user/bob", headers=auth("no-group"))
        self.assertEqual(res.status_code, 403)
        self.mocks["get_user_by_id"].assert_not_called()

    def test_get_user_nonexistent_without_group_is_forbidden_not_404(self):
        # Unauthorized callers must not learn whether a user ID exists.
        res = self.client.get("/user/nobody", headers=auth("no-group"))
        self.assertEqual(res.status_code, 403)
        self.mocks["get_user_by_id"].assert_not_called()

    def test_get_user_self_without_group_is_allowed(self):
        res = self.client.get("/user/alice", headers=auth("no-group"))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["email"], "alice@example.com")

    def test_get_user_as_creating_bot_allowed(self):
        res = self.client.get("/user/bob", headers=auth("creator"))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json(), {"id": "bob", "name": "bob", "email": "bob@example.com"}
        )

    def test_get_user_as_admin(self):
        res = self.client.get("/user/bob", headers=auth("admin"))
        self.assertEqual(res.status_code, 200)

    def test_get_user_not_found_as_creating_bot_allowed(self):
        res = self.client.get("/user/nobody", headers=auth("creator"))
        self.assertEqual(res.status_code, 404)

    # GET /user/search

    def test_search_user_without_group_is_forbidden(self):
        res = self.client.get("/user/search?prefix=bob", headers=auth("no-group"))
        self.assertEqual(res.status_code, 403)
        self.mocks["search_user_by_email_prefix"].assert_not_called()

    def test_search_user_as_creating_bot_allowed(self):
        res = self.client.get("/user/search?prefix=bob", headers=auth("creator"))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()[0]["email"], "bob@example.com")

    def test_search_user_as_admin(self):
        res = self.client.get("/user/search?prefix=bob", headers=auth("admin"))
        self.assertEqual(res.status_code, 200)

    # GET /user/group/search

    def test_search_group_without_group_is_forbidden(self):
        res = self.client.get("/user/group/search?prefix=te", headers=auth("no-group"))
        self.assertEqual(res.status_code, 403)
        self.mocks["search_group_by_name_prefix"].assert_not_called()

    def test_search_group_as_creating_bot_allowed(self):
        res = self.client.get("/user/group/search?prefix=te", headers=auth("creator"))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()[0]["name"], "team")

    def test_search_group_as_admin(self):
        res = self.client.get("/user/group/search?prefix=te", headers=auth("admin"))
        self.assertEqual(res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
