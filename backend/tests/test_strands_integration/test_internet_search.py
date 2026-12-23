import os
import sys

os.environ["BEDROCK_REGION"] = "us-east-1"
os.environ["ENABLE_BEDROCK_GLOBAL_INFERENCE"] = "true"
os.environ["ENABLE_BEDROCK_CROSS_REGION_INFERENCE"] = "true"
sys.path.append(".")

import unittest

from app.strands_integration.tools.internet_search import (
    _summarize_content_standalone,
)


class TestSummarizeContentStandalone(unittest.TestCase):
    def test_summarization(self):
        content = "Amazon Bedrock offers foundation models through a single API. " * 50
        summary = _summarize_content_standalone(
            content, "Test Title", "https://example.com", "What is Amazon Bedrock?"
        )
        # On any Bedrock error the function falls back to the truncated content
        self.assertNotEqual(summary, content[:1000] + "...")
        self.assertGreater(len(summary), 0)


if __name__ == "__main__":
    unittest.main()
