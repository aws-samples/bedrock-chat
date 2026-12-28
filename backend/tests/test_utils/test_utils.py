import logging
import sys
import unittest

import boto3
from botocore.stub import Stubber
from unittest.mock import patch

logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

sys.path.append(".")


class TestUtils(unittest.TestCase):
    def test_get_bedrock_client_default(self):
        from app.utils import get_bedrock_client

        client = get_bedrock_client()
        assert client is not None

        cli_dict = client.__dict__

        reg = cli_dict["_client_config"].region_name

        logger.debug("Region: ")
        logger.debug(reg)

        assert reg == "us-east-1"

    def test_get_bedrock_client_alt(self):
        from app.utils import get_bedrock_client

        client = get_bedrock_client("us-west-2")
        assert client is not None

        cli_dict = client.__dict__

        reg = cli_dict["_client_config"].region_name

        logger.debug("Region: ")
        logger.debug(reg)

        assert reg == "us-west-2"


class TestDeleteFromS3(unittest.TestCase):
    """S3 lists at most 1,000 objects per request."""

    def setUp(self):
        self.client = boto3.client("s3", region_name="us-east-1")
        self.stubber = Stubber(self.client)
        self.addCleanup(self.stubber.deactivate)

    def _add_page(self, prefix, key, token=None, next_token=None):
        params = {"Bucket": "documents", "Prefix": prefix}
        if token:
            params["ContinuationToken"] = token
        response = {"Contents": [{"Key": key}], "IsTruncated": bool(next_token)}
        if next_token:
            response["NextContinuationToken"] = next_token
        self.stubber.add_response("list_objects_v2", response, params)

    def test_delete_files_with_prefix_reads_every_page(self):
        from app.utils import delete_files_with_prefix_from_s3

        for key, token, next_token in [("p/a", None, "t"), ("p/b", "t", None)]:
            self._add_page("p/", key, token, next_token)
            self.stubber.add_response(
                "delete_object", {}, {"Bucket": "documents", "Key": key}
            )
        self.stubber.activate()

        with patch("app.utils.boto3.client", return_value=self.client):
            delete_files_with_prefix_from_s3("documents", "p/")

        self.stubber.assert_no_pending_responses()

    def test_bot_removal_reads_every_page(self):
        from app import bot_remove

        for key, token, next_token in [
            ("user/bot/a", None, "t"),
            ("user/bot/b", "t", None),
        ]:
            self._add_page("user/bot/", key, token, next_token)
            self.stubber.add_response(
                "delete_objects",
                {},
                {"Bucket": "documents", "Delete": {"Objects": [{"Key": key}]}},
            )
        self.stubber.activate()

        with (
            patch.object(bot_remove, "s3_client", self.client),
            patch.object(bot_remove, "DOCUMENT_BUCKET", "documents"),
        ):
            bot_remove.delete_from_s3("user", "bot")

        self.stubber.assert_no_pending_responses()


if __name__ == "__main__":
    unittest.main()
