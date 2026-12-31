"""Single-use local parser. Only guarded by resource limits, not an OS sandbox."""
from io import BytesIO
import os
from pathlib import PurePosixPath
import re
import sys
from zipfile import ZipFile, ZIP_STORED, ZIP_DEFLATED

MAX_TEXT = 2_000_000
MAX_PAGES = 500
MAX_EXPANDED = 64 * 1024**2
MEMORY = 512 * 1024**2


def restrict_calls(event, args):
    # Defense in depth for Python libraries. This is not native-code containment.
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen", "os.system"}:
        raise PermissionError("Offline parsing only")


def limits():
    sys.addaudithook(restrict_calls)
    if os.name == "nt":
        import win32api
        import win32job as job
        handle = job.CreateJobObject(None, "")
        info = job.QueryInformationJobObject(handle, job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = (job.JOB_OBJECT_LIMIT_PROCESS_MEMORY |
                                                       job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
        info["BasicLimitInformation"]["ActiveProcessLimit"] = 1
        info["ProcessMemoryLimit"] = MEMORY
        job.SetInformationJobObject(handle, job.JobObjectExtendedLimitInformation, info)
        job.AssignProcessToJobObject(handle, win32api.GetCurrentProcess())
        return handle
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (25, 25))


def joined(parts):
    size = 0
    lines = []
    for part in parts:
        size += len(part) + 2
        if size > MAX_TEXT + 2:
            raise SystemExit(13)
        lines.append(part)
    return "\n\n".join(lines)


def pdf(data):
    from pypdf import PdfReader
    from pypdf.generic import IndirectObject
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise SystemExit(10)
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise SystemExit(11)
    if len(reader.pages) > MAX_PAGES:
        raise SystemExit(13)
    pending = [reader.trailer["/Root"]]
    seen = set()
    while pending:
        obj = pending.pop()
        if isinstance(obj, IndirectObject):
            key = obj.idnum, obj.generation
            if key in seen:
                continue
            seen.add(key)
            if len(seen) > 100_000:
                raise SystemExit(13)
            obj = obj.get_object()
        if isinstance(obj, dict):
            if (obj.keys() & {"/JS", "/JavaScript", "/EmbeddedFiles", "/EF", "/AA", "/XFA", "/RichMediaContent"}
                    or obj.get("/S") in ("/JavaScript", "/Launch", "/SubmitForm", "/ImportData", "/GoToE", "/GoToR")
                    or obj.get("/Type") == "/EmbeddedFile" or obj.get("/Subtype") == "/FileAttachment"):
                raise SystemExit(12)
            pending.extend(obj.values())
        elif isinstance(obj, list):
            pending.extend(obj)
    return joined(page.extract_text() or "" for page in reader.pages)


def office(data, ext):
    from lxml import etree
    if not data.startswith(b"PK\x03\x04"):
        raise SystemExit(11 if data.startswith(bytes.fromhex("d0cf11e0")) else 10)
    main = "word/document.xml" if ext == ".docx" else "ppt/presentation.xml"
    with ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
        if len(members) > 2048 or sum(m.file_size for m in members) > MAX_EXPANDED:
            raise SystemExit(13)
        names = set()
        for entry in members:
            name = entry.filename.lower()
            if entry.flag_bits & 1:
                raise SystemExit(11)
            if (name in names or "\\" in name or ":" in name or ".." in PurePosixPath(name).parts
                    or name.startswith("/") or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                raise SystemExit(10)
            names.add(name)
            if ("/embeddings/" in name or "/activex/" in name or "vbaproject" in name
                    or name.endswith((".exe", ".dll", ".js", ".vbs", ".zip", ".ps1", ".bat"))):
                raise SystemExit(12)
            if entry.file_size > max(1024**2, entry.compress_size * 250):
                raise SystemExit(13)
            if name.endswith((".xml", ".rels")):
                raw = archive.read(entry)
                parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
                root = etree.fromstring(raw, parser)
                if root.getroottree().docinfo.doctype:
                    raise SystemExit(12)
                if name == "[content_types].xml":
                    if any(any(bad in el.get("ContentType", "").lower() for bad in
                               ("macroenabled", "vbaproject", "activex", "oleobject")) for el in root):
                        raise SystemExit(12)
                if name.endswith(".rels"):
                    for rel in root:
                        kind = rel.get("Type", "").lower()
                        if (kind.endswith(("/oleobject", "/package", "/vbaproject", "/control"))
                                or (rel.get("TargetMode", "").lower() == "external"
                                    and not kind.endswith(("/hyperlink", "/image")))):
                            raise SystemExit(12)
        if not {"[content_types].xml", "_rels/.rels", main} <= names:
            raise SystemExit(10)
    if ext == ".docx":
        from docx import Document
        from itertools import chain
        doc = Document(BytesIO(data))
        parts = chain((p.text for p in doc.paragraphs),
                      (" | ".join(c.text for c in row.cells) for table in doc.tables for row in table.rows))
    else:
        from pptx import Presentation
        slides = Presentation(BytesIO(data)).slides
        if len(slides) > MAX_PAGES:
            raise SystemExit(13)
        parts = (shape.text for slide in slides for shape in slide.shapes if shape.has_text_frame)
    return joined(p.strip() for p in parts if p.strip())


def extract(data, ext):
    if ext == ".pdf":
        return pdf(data)
    if ext in (".docx", ".pptx"):
        return office(data, ext)
    if data.startswith((b"%PDF-", b"MZ", b"PK\x03\x04", b"\x7fELF")):
        raise SystemExit(10)
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f]", text):
        raise SystemExit(10)
    html = ext in (".htm", ".html")
    if not html and re.match(r"(?is)^\s*(?:<!doctype\s+html|<html\b)", text):
        raise SystemExit(10)
    if html:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text, "html.parser")
        if not soup.find():
            raise SystemExit(10)
        if soup.find(["script", "iframe", "object", "embed", "applet"]) or any(
                key.lower().startswith("on") or re.match(r"(?i)^\s*(?:javascript|vbscript):", str(val))
                for tag in soup.find_all(True) for key, val in tag.attrs.items()):
            raise SystemExit(12)
        lines = (line.strip() for line in soup.get_text(separator="\n").splitlines())
        text = "\n".join(piece.strip() for line in lines for piece in line.split("  ") if piece.strip())
    return text


if __name__ == "__main__":
    try:
        job_handle = limits()
    except Exception:
        sys.exit(15)
    try:
        result = extract(sys.stdin.buffer.read(), sys.argv[1])
        if len(result) > MAX_TEXT:
            sys.exit(13)
        sys.stdout.buffer.write(result.encode("utf-8"))
    except MemoryError:
        sys.exit(13)
    except ImportError:
        sys.exit(15)
    except Exception:
        sys.exit(14)
