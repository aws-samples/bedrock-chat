import sys

sys.path.insert(0, ".")

import unittest

from app.repositories.models.conversation import AttachmentContentModel
from app.strands_integration.converters.content_converter import (
    content_model_to_strands_content_blocks,
)

LATEX = b"\\documentclass{article}\n\\begin{document}\nHello $x^2$\n\\end{document}\n"


def _attachment(file_name: str, body: bytes) -> AttachmentContentModel:
    return AttachmentContentModel(
        content_type="attachment", file_name=file_name, body=body
    )


class TestAttachmentConversion(unittest.TestCase):
    """Issue #1080: attachments without a Converse document format."""

    def _both_paths(self, attachment: AttachmentContentModel) -> list[list]:
        return [
            attachment.to_contents_for_converse(),
            content_model_to_strands_content_blocks(attachment),
        ]

    def test_tex_file_is_sent_as_text(self):
        for blocks in self._both_paths(_attachment("paper.tex", LATEX)):
            self.assertEqual(len(blocks), 1)
            self.assertNotIn("document", blocks[0])
            self.assertEqual(
                blocks[0]["text"],
                '<attached_file name="paper.tex">\n'
                + LATEX.decode()
                + "\n</attached_file>",
            )

    def test_url_encoded_file_name_is_decoded(self):
        for blocks in self._both_paths(_attachment("my%20paper.tex", LATEX)):
            self.assertIn('name="my paper.tex"', blocks[0]["text"])

    def test_utf8_bom_is_stripped(self):
        for blocks in self._both_paths(_attachment("main.py", b"\xef\xbb\xbfprint(1)")):
            self.assertIn("\nprint(1)\n", blocks[0]["text"])

    def test_supported_format_stays_document(self):
        for blocks in self._both_paths(_attachment("notes.txt", b"hello")):
            self.assertEqual(
                blocks,
                [
                    {
                        "document": {
                            "format": "txt",
                            "name": "notes",
                            "source": {"bytes": b"hello"},
                        }
                    }
                ],
            )

    def test_uppercase_extension_is_recognised(self):
        for blocks in self._both_paths(_attachment("Report.PDF", b"%PDF-1.4")):
            self.assertEqual(blocks[0]["document"]["format"], "pdf")

    def test_file_name_without_valid_characters_gets_a_valid_name(self):
        for file_name in ["報告書.pdf", "報告 書.pdf", "отчёт.pdf", "___.pdf"]:
            with self.subTest(file_name=file_name):
                for blocks in self._both_paths(_attachment(file_name, b"%PDF-1.4")):
                    self.assertRegex(
                        blocks[0]["document"]["name"],
                        r"\A[a-zA-Z0-9\-]{1,200}\Z",
                    )

    def test_files_without_valid_characters_get_different_names(self):
        first = self._both_paths(_attachment("報告書.pdf", b"%PDF-1.4 first"))
        second = self._both_paths(_attachment("提案書.pdf", b"%PDF-1.4 second"))
        for first_blocks, second_blocks in zip(first, second):
            self.assertNotEqual(
                first_blocks[0]["document"]["name"],
                second_blocks[0]["document"]["name"],
            )

    def test_binary_file_without_format_is_skipped(self):
        for blocks in self._both_paths(_attachment("data.bin", b"\xff\xfe\x00\x81")):
            self.assertEqual(blocks, [])


if __name__ == "__main__":
    unittest.main()
