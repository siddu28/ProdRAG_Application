from io import BytesIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
from pypdf import PdfWriter

from app.ingestion import file_security as gate


class FileSecurityTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name

    def denied(self, payload, ext, code):
        with self.assertRaises(HTTPException) as failure:
            gate.parse(payload, ext, self.folder)
        self.assertEqual(failure.exception.status_code, code)

    @patch.dict(os.environ, RAG_CLAMD_HOST="clamav")
    @patch.object(gate.socket, "create_connection")
    def test_clamd_stream(self, connect):
        sample = Path(self.folder) / "sample.txt"
        sample.write_bytes(b"abc")
        stream = connect.return_value.__enter__.return_value
        stream.recv.side_effect = [b"stream:", b" OK\0"]
        gate.antivirus(sample)
        connect.assert_called_once_with(("clamav", 3310), timeout=60)
        self.assertEqual(b"".join(c.args[0] for c in stream.sendall.call_args_list),
                         b"zINSTREAM\0\0\0\0\x03abc\0\0\0\0")
        for reply, status in [(b"stream: Example FOUND\0", 422), (b"", 503),
                              (b"stream: ERROR\0", 503), (TimeoutError(), 503)]:
            stream.recv.side_effect = [reply]
            with self.assertRaises(HTTPException) as failure:
                gate.antivirus(sample)
            self.assertEqual(failure.exception.status_code, status)

    def test_text_format(self):
        for ext in (".txt", ".csv", ".md"):
            self.assertEqual(gate.parse(b"hello,world", ext, self.folder), "hello,world")
        self.assertEqual(gate.parse(b"<p>hello</p>", ".htm", self.folder), "hello")
        for data, ext in [(b"plain text", ".pdf"), (b"%PDF-1.5", ".txt"), (b"data\x00", ".md"),
                          (b"not office", ".docx"), (b"not markup", ".html"),
                          (b"<p>content</p><script></script>", ".html")]:
            self.denied(data, ext, 422)

    def test_declared_type(self):
        for mime in (None, "application/octet-stream", "application/pdf; charset=utf-8"):
            gate.check_mime(".pdf", mime)
        with self.assertRaises(HTTPException):
            gate.check_mime(".pdf", "text/plain")

    def test_pdf(self):
        for mode in ("ordinary", "encrypted", "attached", "long"):
            writer = PdfWriter()
            for _ in range(501 if mode == "long" else 1):
                writer.add_blank_page(80, 80)
            if mode == "encrypted":
                writer.encrypt("sample")
            if mode == "attached":
                writer.add_attachment("note.txt", b"ordinary text")
            data = BytesIO()
            writer.write(data)
            if mode == "ordinary":
                self.assertEqual(gate.parse(data.getvalue(), ".pdf", self.folder), "")
            else:
                self.denied(data.getvalue(), ".pdf", 413 if mode == "long" else 422)

    def test_office_container(self):
        for name, size, status in [("word/embeddings/note.txt", 2, 422), ("word/vbaProject.bin", 2, 422),
                                  ("word/document.xml", 2_000_000, 413), ("readme.txt", 2, 422)]:
            data = BytesIO()
            with ZipFile(data, "w", ZIP_DEFLATED) as archive:
                archive.writestr(name, b"A"*size)
            self.denied(data.getvalue(), ".docx", status)

    def test_text_limit_and_timeout(self):
        self.denied(b"x"*2_000_001, ".txt", 413)
        with patch.object(gate.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 30)):
            self.denied(b"hello", ".txt", 422)

    def test_failed_scan_never_calls_parser(self):
        path = Path(self.folder) / "test.txt"
        path.write_bytes(b"sample")
        with patch.object(gate, "parse") as parse, patch.object(gate.shutil, "which", return_value="clamdscan"), \
                patch.object(gate.subprocess, "run") as command:
            for outcome in (1, 2, 99):
                command.return_value.returncode = outcome
                with self.assertRaises(HTTPException):
                    gate.extract(path, path.name)
            command.side_effect = subprocess.TimeoutExpired("antivirus", 60)
            with self.assertRaises(HTTPException):
                gate.extract(path, path.name)
            parse.assert_not_called()
