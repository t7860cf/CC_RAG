import io
import sys
import unittest
import zipfile
from pathlib import Path


API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_DIR))

from rag_fusion_api.chunk_preview import (
    analyze_chunk_quality,
    build_chunk_previews,
    split_text,
    summarize_chunk_quality,
)


class ChunkPreviewTest(unittest.TestCase):
    def test_split_text_creates_stable_chunks(self):
        chunks = split_text("alpha\n\nbeta\n\ngamma", max_chars=10)

        self.assertEqual(
            chunks,
            [
                {"chunk_index": 0, "content": "alpha", "source_name": ""},
                {"chunk_index": 1, "content": "beta", "source_name": ""},
                {"chunk_index": 2, "content": "gamma", "source_name": ""},
            ],
        )

    def test_text_file_preview_uses_filename_as_source(self):
        chunks, error = build_chunk_previews(
            filename="demo.md",
            content=b"# Title\n\nalpha beta",
            content_type="text/markdown",
        )

        self.assertIsNone(error)
        self.assertEqual(chunks[0]["source_name"], "demo.md")
        self.assertIn("Title", chunks[0]["content"])

    def test_docx_preview_extracts_document_xml_text(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(
                "word/document.xml",
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    "<w:body><w:p><w:r><w:t>联合治疗</w:t></w:r></w:p></w:body></w:document>"
                ),
            )

        chunks, error = build_chunk_previews(
            filename="demo.docx",
            content=buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

        self.assertIsNone(error)
        self.assertIn("联合治疗", chunks[0]["content"])

    def test_binary_without_extractor_returns_readable_error(self):
        chunks, error = build_chunk_previews(
            filename="demo.bin",
            content=b"\x00\x01\x02",
            content_type="application/octet-stream",
        )

        self.assertEqual(chunks, [])
        self.assertIsNotNone(error)
        self.assertIn("chunk", error)

    def test_garbled_detection_has_no_replacement_character_literal_in_source(self):
        source = (API_DIR / "rag_fusion_api" / "chunk_preview.py").read_text(encoding="utf-8")

        self.assertNotIn(chr(0xFFFD), source)
        self.assertIn("possible_garbled", analyze_chunk_quality(chr(0xFFFD) + " text"))


    def test_chunk_quality_uses_lightweight_flags_and_summary(self):
        chunks = [
            {"content": "short"},
            {"content": "x" * 1301},
            {"content": "References\n[1] Alpha\n[2] Beta"},
            {"content": "\ufffd\ufffd\ufffd text"},
        ]

        self.assertIn("short", analyze_chunk_quality(chunks[0]["content"]))
        self.assertIn("long", analyze_chunk_quality(chunks[1]["content"]))
        self.assertIn("possible_noise", analyze_chunk_quality(chunks[2]["content"]))
        self.assertIn("possible_garbled", analyze_chunk_quality(chunks[3]["content"]))

        summary = summarize_chunk_quality(chunks)

        self.assertEqual(summary["total_chunks"], 4)
        self.assertEqual(summary["min_chars"], 5)
        self.assertEqual(summary["max_chars"], 1301)
        self.assertEqual(summary["short_chunks"], 1)
        self.assertEqual(summary["long_chunks"], 1)
        self.assertEqual(summary["possible_noise_chunks"], 1)
        self.assertEqual(summary["possible_garbled_chunks"], 1)
        self.assertTrue(summary["warnings"])

if __name__ == "__main__":
    unittest.main()
