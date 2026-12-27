"""Freeze the local ingestion text without indexing anything."""
import hashlib
import json
import os
from pathlib import Path
import logging
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.update(LOCAL_RAG="true", LOGFIRE_IGNORE_NO_CONFIG="1")
from app.ingestion.loaders.html import parse_html
from app.ingestion.loaders.office import parse_office
from app.ingestion.loaders.text import parse_text
from app.ingestion.loaders.pdf import parse_pdf
from pypdf import PdfReader
from pptx import Presentation
from tokenizers import Tokenizer

HERE = Path(__file__).resolve().parent
CACHE = ROOT / "storage" / "golden_v1"
SELECTION = dict(paging="*Revision 1.1*.pdf", numa="A NUMA API*.pdf", database="*OLAP*.pdf",
                 svm="A Practical Guide to Support*.pdf", latex="A Quick Guide To LaTeX.pdf")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode())


def extract(path):
    loc = []
    if path.suffix == ".pdf":
        text = parse_pdf(str(path))
        units = [p.extract_text() or "" for p in PdfReader(path).pages]
        kind = "page"
    elif path.suffix == ".pptx":
        text = parse_office(str(path))
        units = ["\n\n".join(s.text.strip() for s in slide.shapes if s.has_text_frame and s.text.strip())
                 for slide in Presentation(path).slides]
        kind = "slide"
    else:
        return {".txt": parse_text, ".html": parse_html, ".docx": parse_office}[path.suffix](str(path)), loc
    cursor = 0
    for number, unit in enumerate(units, 1):
        start = text.index(unit, cursor)
        cursor = start + len(unit)
        loc.append({kind: number, "start": start, "end": cursor, "chars": len(unit.strip())})
    return text, loc


def audit():
    # The selected PDF files emit very large repeated CFF font warnings.
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    data = ROOT / "DATA"
    paths = {p.stem: p for p in sorted((data / "true_data").glob("*")) if p.is_file()}
    for key, pattern in SELECTION.items():
        paths[key], = (data / "noisy_data").glob(pattern)
    CACHE.mkdir(parents=True, exist_ok=True)
    tok = Tokenizer.from_file(str(ROOT / "storage/models/bge/tokenizer.json"))
    tok.no_truncation()
    tok.no_padding()
    docs = {}
    snapshots = {}
    for key, path in paths.items():
        text, units = extract(path)
        assert text.strip(), path
        raw = text.encode()
        snapshots[key] = raw
        docs[key] = dict(path=path.relative_to(ROOT).as_posix(), sha256=sha(path.read_bytes()),
                         text_sha256=sha(raw), chars=len(text), lines=text.count("\n")+1,
                         tokens=len(tok.encode(text, add_special_tokens=False).ids),
                         replacement_chars=text.count("\ufffd"), units=units)
        print(key, len(text), docs[key]["tokens"], len(units), "empty", [u for u in units if not u["chars"]])
    assert len(set(d["text_sha256"] for d in docs.values())) == len(docs)
    manifest = dict(version=1, files=docs, available_pdfs=len(list((data / "noisy_data").glob("*.pdf"))),
                    tokenizer_sha256=sha((ROOT/"storage/models/bge/tokenizer.json").read_bytes()))
    frozen = HERE / "manifest.json"
    if frozen.exists() and json.loads(frozen.read_text(encoding="utf8")) != manifest:
        raise ValueError("Corpus or extraction changed. Review before creating a new dataset version.")
    for key, raw in snapshots.items():
        (CACHE / (key + ".txt")).write_bytes(raw)
    write(frozen, manifest)


if __name__ == "__main__":
    audit()
