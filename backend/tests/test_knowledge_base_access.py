import sys

sys.path.insert(0, ".")

import unittest
from unittest.mock import MagicMock, patch

from app import knowledge_base_access
from app.knowledge_base_access import (
    ExistingKnowledgeBaseNotAllowedError,
    get_allowed_existing_knowledge_base_ids,
    get_shared_knowledge_base_ids,
    is_managed_knowledge_base,
    is_managed_stack_name,
    validate_existing_knowledge_base_id,
)
from botocore.exceptions import ClientError

ALLOWED_KB_ID = "ALLOWED001"
SHARED_KB_ID = "SHARED0001"
MANAGED_KB_ID = "MANAGED001"
PARAMETER_NAME = "/bedrock-chat/default/allowed-existing-knowledge-base-ids"


def _describe_stacks_response(outputs: list[dict]) -> dict:
    return {"Stacks": [{"StackName": "BrChatSharedKbStack", "Outputs": outputs}]}


class TestGetAllowedExistingKnowledgeBaseIds(unittest.TestCase):
    def setUp(self):
        knowledge_base_access._allowed_existing_knowledge_base_ids_cache = None
        self.addCleanup(
            setattr,
            knowledge_base_access,
            "_allowed_existing_knowledge_base_ids_cache",
            None,
        )
        patcher = patch.object(knowledge_base_access.boto3, "client")
        self.mock_client_factory = patcher.start()
        self.addCleanup(patcher.stop)
        self.ssm = MagicMock()
        self.mock_client_factory.return_value = self.ssm

    def _parameter(self, value: str):
        self.ssm.get_parameter.return_value = {"Parameter": {"Value": value}}

    @patch.object(
        knowledge_base_access,
        "ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME",
        None,
    )
    def test_parameter_not_configured_allows_nothing(self):
        self.assertEqual(get_allowed_existing_knowledge_base_ids(), frozenset())
        self.ssm.get_parameter.assert_not_called()

    @patch.object(
        knowledge_base_access,
        "ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME",
        PARAMETER_NAME,
    )
    def test_valid_array(self):
        self._parameter('["ALLOWED001", "ALLOWED002"]')

        self.assertEqual(
            get_allowed_existing_knowledge_base_ids(),
            frozenset(["ALLOWED001", "ALLOWED002"]),
        )
        self.ssm.get_parameter.assert_called_once_with(Name=PARAMETER_NAME)

    @patch.object(
        knowledge_base_access,
        "ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME",
        PARAMETER_NAME,
    )
    def test_invalid_values_allow_nothing(self):
        for value in ["[]", "not json", '"ALLOWED001"', "[1]"]:
            with self.subTest(value=value):
                knowledge_base_access._allowed_existing_knowledge_base_ids_cache = None
                self._parameter(value)

                self.assertEqual(get_allowed_existing_knowledge_base_ids(), frozenset())

    @patch.object(
        knowledge_base_access,
        "ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME",
        PARAMETER_NAME,
    )
    def test_errors_are_raised(self):
        self.ssm.get_parameter.side_effect = ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "denied"}},
            "GetParameter",
        )

        with self.assertRaises(ClientError):
            get_allowed_existing_knowledge_base_ids()

    @patch.object(
        knowledge_base_access,
        "ALLOWED_EXISTING_KNOWLEDGE_BASE_IDS_PARAMETER_NAME",
        PARAMETER_NAME,
    )
    def test_result_is_cached(self):
        self._parameter('["ALLOWED001"]')

        get_allowed_existing_knowledge_base_ids()
        get_allowed_existing_knowledge_base_ids()

        self.ssm.get_parameter.assert_called_once()


class TestGetSharedKnowledgeBaseIds(unittest.TestCase):
    def setUp(self):
        knowledge_base_access._shared_knowledge_base_ids_cache = None
        patcher = patch.object(knowledge_base_access.boto3, "client")
        self.mock_client_factory = patcher.start()
        self.addCleanup(patcher.stop)
        self.cfn = MagicMock()
        self.mock_client_factory.return_value = self.cfn

    def tearDown(self):
        knowledge_base_access._shared_knowledge_base_ids_cache = None

    def test_returns_only_knowledge_base_ids(self):
        self.cfn.describe_stacks.return_value = _describe_stacks_response(
            [
                {"OutputKey": "KnowledgeBaseIdHASH1", "OutputValue": SHARED_KB_ID},
                {"OutputKey": "KnowledgeBaseIdHASH2", "OutputValue": "SHARED0002"},
                {
                    "OutputKey": "KnowledgeBaseArnHASH1",
                    "OutputValue": f"arn:aws:bedrock:us-east-1:123456789012:knowledge-base/{SHARED_KB_ID}",
                },
                {"OutputKey": "DataSourceHASH10", "OutputValue": "DATASOURCE"},
            ]
        )

        self.assertEqual(
            get_shared_knowledge_base_ids(), frozenset([SHARED_KB_ID, "SHARED0002"])
        )
        self.cfn.describe_stacks.assert_called_once_with(
            StackName="BrChatSharedKbStack"
        )

    def test_uses_stack_of_environment(self):
        self.cfn.describe_stacks.return_value = _describe_stacks_response([])
        with patch.dict(
            "os.environ",
            {"SHARED_KNOWLEDGE_BASES_STACK_NAME": "dev-BrChatSharedKbStack"},
        ):
            get_shared_knowledge_base_ids()
        self.cfn.describe_stacks.assert_called_once_with(
            StackName="dev-BrChatSharedKbStack"
        )

    def test_stack_not_exist_returns_empty(self):
        self.cfn.describe_stacks.side_effect = ClientError(
            {
                "Error": {
                    "Code": "ValidationError",
                    "Message": "Stack with id BrChatSharedKbStack does not exist",
                }
            },
            "DescribeStacks",
        )

        self.assertEqual(get_shared_knowledge_base_ids(), frozenset())

    def test_other_errors_are_raised(self):
        self.cfn.describe_stacks.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied", "Message": "denied"}},
            "DescribeStacks",
        )

        with self.assertRaises(ClientError):
            get_shared_knowledge_base_ids()

    def test_result_is_cached(self):
        self.cfn.describe_stacks.return_value = _describe_stacks_response(
            [{"OutputKey": "KnowledgeBaseIdHASH1", "OutputValue": SHARED_KB_ID}]
        )

        get_shared_knowledge_base_ids()
        get_shared_knowledge_base_ids()

        self.cfn.describe_stacks.assert_called_once()


class TestIsManagedKnowledgeBase(unittest.TestCase):
    def setUp(self):
        knowledge_base_access._managed_knowledge_base_cache.clear()
        patcher = patch.object(knowledge_base_access.boto3, "client")
        self.mock_client_factory = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(knowledge_base_access._managed_knowledge_base_cache.clear)
        self.client = MagicMock()
        self.mock_client_factory.return_value = self.client
        self.arn = (
            f"arn:aws:bedrock:us-east-1:123456789012:knowledge-base/{MANAGED_KB_ID}"
        )
        self.client.get_knowledge_base.return_value = {
            "knowledgeBase": {"knowledgeBaseArn": self.arn}
        }

    def _tags(self, stack_name: str | None) -> dict:
        tags = {"CDKEnvironment": "default"}
        if stack_name is not None:
            tags["aws:cloudformation:stack-name"] = stack_name
        return {"tags": tags}

    def test_dedicated(self):
        self.client.list_tags_for_resource.return_value = self._tags(
            "BrChatKbStack01JC21TBS5EGGEMJQ8STWBNS7A"
        )

        self.assertTrue(is_managed_knowledge_base(MANAGED_KB_ID))
        self.client.get_knowledge_base.assert_called_once_with(
            knowledgeBaseId=MANAGED_KB_ID
        )
        self.client.list_tags_for_resource.assert_called_once_with(resourceArn=self.arn)

    def test_shared(self):
        self.client.list_tags_for_resource.return_value = self._tags(
            "BrChatSharedKbStack"
        )

        self.assertTrue(is_managed_knowledge_base(MANAGED_KB_ID))

    def test_not_created_by_cloudformation(self):
        self.client.list_tags_for_resource.return_value = self._tags(None)

        self.assertFalse(is_managed_knowledge_base(MANAGED_KB_ID))

    def test_created_by_other_stack(self):
        self.client.list_tags_for_resource.return_value = self._tags("MyKbStack")

        self.assertFalse(is_managed_knowledge_base(MANAGED_KB_ID))

    def test_errors_are_raised(self):
        self.client.get_knowledge_base.side_effect = ClientError(
            {"Error": {"Code": "ResourceNotFoundException", "Message": "not found"}},
            "GetKnowledgeBase",
        )

        with self.assertRaises(ClientError):
            is_managed_knowledge_base(MANAGED_KB_ID)

    def test_result_is_cached(self):
        self.client.list_tags_for_resource.return_value = self._tags(None)

        is_managed_knowledge_base(MANAGED_KB_ID)
        is_managed_knowledge_base(MANAGED_KB_ID)

        self.client.list_tags_for_resource.assert_called_once()


class TestIsManagedStackName(unittest.TestCase):
    def test_managed(self):
        for name in [
            "BrChatKbStack01JC21TBS5EGGEMJQ8STWBNS7A",
            "dev-BrChatKbStack01JC21TBS5EGGEMJQ8STWBNS7A",
            "BrChatSharedKbStack",
            "dev-BrChatSharedKbStack",
        ]:
            with self.subTest(name=name):
                self.assertTrue(is_managed_stack_name(name))

    def test_not_managed(self):
        for name in [
            None,
            "",
            "BedrockChatStack",
            "MyKbStack",
            "BrChatSharedKbStackOther",
            "brchatkbstack01",  # case-sensitive, like IAM StringLike
        ]:
            with self.subTest(name=name):
                self.assertFalse(is_managed_stack_name(name))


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
class TestValidateExistingKnowledgeBaseId(unittest.TestCase):
    def test_allowed(self, *_):
        validate_existing_knowledge_base_id(ALLOWED_KB_ID)

    def test_not_listed_is_rejected(self, *_):
        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            validate_existing_knowledge_base_id("UNLISTED01")

    def test_shared_is_rejected_even_if_listed(self, *_):
        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            validate_existing_knowledge_base_id(SHARED_KB_ID)

    def test_managed_is_rejected_even_if_listed(self, *_):
        with self.assertRaises(ExistingKnowledgeBaseNotAllowedError):
            validate_existing_knowledge_base_id(MANAGED_KB_ID)

    def test_fails_closed_if_managed_is_unknown(self, is_managed, *_):
        is_managed.side_effect = RuntimeError("ListTagsForResource failed")

        with self.assertRaises(RuntimeError):
            validate_existing_knowledge_base_id(ALLOWED_KB_ID)

    def test_error_is_permission_error(self, *_):
        # Mapped to 403 by the exception handler of the API.
        self.assertTrue(
            issubclass(ExistingKnowledgeBaseNotAllowedError, PermissionError)
        )


if __name__ == "__main__":
    unittest.main()
