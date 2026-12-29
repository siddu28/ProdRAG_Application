import hashlib
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from app.accounts import current_user
from app.config import settings
from app.guardrails.frameworks import issue, Unavailable
from app.services import database
from zipfile import ZipFile

from fastapi import APIRouter, Depends, HTTPException, UploadFile
import logfire

from app.ingestion.processor import process_file
from app.ingestion.versioning import classify_upload
from app.services import answer_cache

router = APIRouter()
MAX_BYTES = 10 * 1024 * 1024
EXTENSIONS = {".txt", ".md", ".csv", ".pdf", ".docx", ".pptx", ".html", ".htm"}


def workspace_key(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:24] if value else ""


@router.post("/documents")
def upload(file: UploadFile, user=Depends(current_user), choice: str | None = None):
    name = file.filename or ""
    ext = Path(name).suffix.lower()
    if (not name or len(name) > 110 or issue(name) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or Path(name).is_reserved() or ext not in EXTENSIONS):
        raise HTTPException(400, "Use a valid PDF, DOCX, PPTX, HTML, TXT, Markdown or CSV filename.")
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "Maximum file size is 10 MB.")
    if not content:
        raise HTTPException(422, "The file is empty.")
    workspace = workspace_key(user)
    digest = hashlib.sha256(content).hexdigest()
    folder = f"uploads/{workspace}/{digest[:16]}"
    root = Path("storage/processed/uploads") / workspace
    if not settings.TOKEN_INDEX and any(
            p.parent.name != digest[:16] and p.name.casefold() == f"{name}.json".casefold()
            for p in root.glob("*/*.json")):
        raise HTTPException(409, "A different file already uses this name. Rename the new file before uploading.")
    with logfire.span("Ingest uploaded document", extension=ext, size_bytes=len(content)):
        try:
            with TemporaryDirectory() as temp:
                path = Path(temp) / name
                path.write_bytes(content)
                if ext in (".docx", ".pptx"):
                    with ZipFile(path) as archive:
                        if sum(item.file_size for item in archive.infolist()) > 64 * 1024 * 1024:
                            raise HTTPException(413, "Expanded document exceeds 64 MB.")
                if settings.TOKEN_INDEX:
                    with database.pool.connection() as db, db.transaction():
                        result = classify_upload(db, user, name, digest, path, workspace, choice)
                    if result["action"] == "new":
                        answer_cache.invalidate(user)
                    logfire.info("Upload classified", action=result["action"], version=result["version"])
                    return result
                count = process_file(str(path), name, folder, workspace=workspace)
        except (HTTPException, Unavailable):
            raise
        except ValueError as error:
            raise HTTPException(422, "Check the document format and remove credentials, sensitive details or unsafe instructions.") from error
        except Exception as error:
            logfire.error("Document processing failed", kind=type(error).__name__)
            raise HTTPException(422, "Could not parse or index the document. Check the format and Qdrant.") from error
        if not count:
            raise HTTPException(422, "No readable text found. Scanned PDFs require OCR.")
        database.uploaded(user, name, count)
        answer_cache.invalidate(user)
        return {"name": name, "chunks": count}
