"""Fail-closed local file gate. No user-controlled paths in scanner arguments."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

from fastapi import HTTPException
import logfire

from app.services import audit

MAX_BYTES = 10 * 1024**2
MAX_LOCAL_BYTES = 32 * 1024**2
MIME = {
    ".pdf": {"application/pdf"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    ".pptx": {"application/vnd.openxmlformats-officedocument.presentationml.presentation"},
    ".txt": {"text/plain"},
    ".csv": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"},
    ".md": {"text/markdown", "text/x-markdown", "text/plain"},
    ".html": {"text/html"}, ".htm": {"text/html"},
}
SLOTS = BoundedSemaphore(2)
WORKER = Path(__file__).with_name("parse_worker.py").resolve()
ERRORS = {
    10: (422, "The file contents do not match a supported document format."),
    11: (422, "Encrypted documents are not supported. Upload an unencrypted copy."),
    12: (422, "Document contains blocked active content or embedded files."),
    13: (413, "Document exceeds the page, archive or extracted text limits."),
    14: (422, "Document is damaged or could not be parsed safely."),
    15: (503, "The protected parser is unavailable. Try again later."),
}


def reject(code, reason, message):
    audit.annotate(blocked=True, file_check=reason)
    raise HTTPException(code, message)


def check_mime(ext, declared):
    media = (declared or "").partition(";")[0].strip().lower()
    if ext not in MIME or (media and media != "application/octet-stream" and media not in MIME[ext]):
        reject(415, "media_type", "The declared file type does not match the extension.")


def scan_stream(path, host):
    # ClamD INSTREAM uses big-endian lengths and a zero-length terminator.
    with socket.create_connection((host, 3310), timeout=60) as sock, path.open("rb") as source:
        sock.sendall(b"zINSTREAM\0")
        while chunk := source.read(65536):
            sock.sendall(len(chunk).to_bytes(4, "big") + chunk)
        sock.sendall(bytes(4))
        reply = b""
        while len(reply) < 4096 and not reply.endswith(b"\0"):
            data = sock.recv(4096)
            if not data:
                break
            reply += data
        if reply.endswith(b" FOUND\0"):
            reject(422, "malware", "Antivirus detected a threat. Upload rejected.")
        if reply != b"stream: OK\0":
            reject(503, "scan_not_clean", "Antivirus could not confirm a clean file. Indexing stopped.")


def antivirus(path):
    if host := os.getenv("RAG_CLAMD_HOST"):
        with logfire.span("Scan document for malware", engine="clamav"):
            try:
                scan_stream(Path(path), host)
            except OSError:
                reject(503, "scanner_unavailable", "Antivirus scan unavailable. Indexing stopped.")
            audit.annotate(antivirus="clamav")
        return
    defender = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender/MpCmdRun.exe"
    if os.name == "nt" and defender.is_file():
        engine = "defender"
        cmd = [str(defender), "-Scan", "-ScanType", "3", "-File", str(path), "-DisableRemediation"]
    else:
        engine = "clamav"
        scanner = shutil.which("clamdscan") or shutil.which("clamscan")
        if not scanner:
            reject(503, "scanner_missing", "No antivirus scanner is available. Indexing stopped.")
        cmd = [scanner, "--no-summary", str(path)]
    with logfire.span("Scan document for malware", engine=engine):
        try:
            result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            reject(503, "scanner_unavailable", "Antivirus scan unavailable. Indexing stopped.")
        if result.returncode:
            if engine == "clamav" and result.returncode == 1:
                reject(422, "malware", "Antivirus detected a threat. Upload rejected.")
            # Defender exit 2 covers both detections and scan errors.
            reject(503, "scan_not_clean", "Antivirus could not confirm a clean file. Indexing stopped.")
        audit.annotate(antivirus=engine)


def parse(data, ext, directory):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "LANG") if k in os.environ}
    env.update(TEMP=directory, TMP=directory, TMPDIR=directory)
    try:
        result = subprocess.run([sys.executable, "-I", str(WORKER), ext], input=data, cwd=directory,
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
    except subprocess.TimeoutExpired:
        reject(422, "parse_timeout", "Parsing took longer than 30 seconds. Split the document and retry.")
    except OSError:
        reject(503, "parser_start", ERRORS[15][1])
    if result.returncode:
        reject_reason = {10:"format", 11:"encrypted", 12:"active_content", 13:"limit",
                         14:"malformed", 15:"parser_unavailable"}.get(result.returncode, "parser_failed")
        code, message = ERRORS.get(result.returncode, ERRORS[14])
        reject(code, reject_reason, message)
    return result.stdout.decode("utf-8")


def extract(path, filename):
    ext = Path(filename).suffix.lower()
    check_mime(ext, None)
    with SLOTS, TemporaryDirectory() as directory:
        with Path(path).open("rb") as source:
            data = source.read(MAX_LOCAL_BYTES + 1)
        if len(data) > MAX_LOCAL_BYTES:
            reject(413, "size", "Local ingestion supports files up to 32 MB.")
        if not data:
            reject(422, "empty", "The file is empty.")
        snapshot = Path(directory) / ("document" + ext)
        snapshot.write_bytes(data)
        antivirus(snapshot)
        if not snapshot.is_file() or snapshot.read_bytes() != data:
            reject(422, "file_changed", "File changed during antivirus scanning.")
        with logfire.span("Validate and parse document", extension=ext):
            text = parse(data, ext, directory)
            audit.annotate(file_check="passed")
            return text
