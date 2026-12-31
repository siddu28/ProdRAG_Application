import os
import sys
import uuid
import json
import logfire
from pathlib import Path
import shutil
from qdrant_client import QdrantClient
from qdrant_client.http import models

# Import local modules
from app.config import settings
from app.services.retrieval.embedding import embed_texts
from app.ingestion.loaders.pdf import parse_pdf
from app.ingestion.loaders.html import parse_html
from app.ingestion.loaders.text import parse_text
from app.ingestion.chunking.splitter import chunk_text

if __name__ == "__main__":
    from app.tracing import configure
    configure("enterprise-ingestion")

if not settings.LOCAL_RAG:
    from google.cloud import storage
    storage_client = storage.Client(project=settings.PROJECT_ID)

# Initialize Qdrant Client
qdrant_client = QdrantClient(
    url=settings.QDRANT_URL,
    api_key=settings.QDRANT_API_KEY
)

def store_file(data, bucket_name: str, destination_blob_name: str, is_json: bool = False):
    """
    Save raw documents and parsed JSON locally or in GCS.
    """
    if settings.LOCAL_RAG:
        root = Path("storage", "processed" if is_json else "raw").resolve()
        dest = (root / destination_blob_name).resolve()
        dest.relative_to(root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if is_json:
            dest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            if Path(data).resolve() != dest:
                shutil.copyfile(data, dest)
        return dest.as_uri()
    with logfire.span("GCS Upload", bucket=bucket_name, blob=destination_blob_name):
        try:
            bucket = storage_client.bucket(bucket_name)
            blob = bucket.blob(destination_blob_name)
            if is_json:
                blob.upload_from_string(json.dumps(data), content_type='application/json')
            else:
                blob.upload_from_filename(data)
            logfire.info(f"Uploaded to {bucket_name}")
        except Exception as e:
            logfire.error(f"GCS Upload Failed: {e}")
            raise e

def extract_text(file_path, filename):
    with logfire.span("Extract document text"):
        if settings.LOCAL_RAG:
            from app.ingestion.file_security import extract
            return extract(file_path, filename)
        # 2. Extract Text based on extension
        ext = filename.lower().split('.')[-1]
        if ext == 'pdf':
            full_text = parse_pdf(file_path)
        elif ext in ['html', 'htm']:
            full_text = parse_html(file_path)
        elif ext in ('txt', 'md', 'csv'):
            full_text = parse_text(file_path)
        elif ext in ['docx', 'pptx']:
            from app.ingestion.loaders.office import parse_office
            full_text = parse_office(file_path)
        else:
            logfire.warning(f"Skipping unsupported file type: {filename}")
            return

    if not full_text or not full_text.strip():
        logfire.warning(f"No text extracted from {filename}")
        return
    return full_text


def prepare_chunks(file_path, filename, private_upload):
    full_text = extract_text(file_path, filename)
    if not full_text:
        return
    if private_upload or settings.LOCAL_RAG:
        from app.guardrails.frameworks import upload_text
        full_text = upload_text(full_text)
    return split_chunks(full_text)


def split_chunks(full_text):
    with logfire.span("Split document into chunks"):
        # 3. Chunk Text
        if settings.TOKEN_INDEX:
            from app.services.retrieval.token_budget import split_document
            chunks = split_document(full_text)
        elif settings.LOCAL_RAG:
            from langchain_text_splitters import RecursiveCharacterTextSplitter
            chunks = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=120).split_text(full_text)
        else:
            chunks = chunk_text(full_text)
    return chunks


def index_chunks(file_path, filename, source_type, workspace, chunks, local_uri=None, version=None):
    raw_gcs_path = f"{source_type}/{filename}"
    if local_uri is None:
        local_uri = store_file(file_path, settings.RAW_BUCKET, raw_gcs_path)
    # 4. Upload PROCESSED metadata to GCS
    processed_data = {"filename": filename, "chunks": chunks, "source_type": source_type}
    processed_gcs_path = f"{source_type}/{filename}.json"
    if settings.TOKEN_INDEX:
        processed_gcs_path = f"{settings.PROFILE}/{processed_gcs_path}"
    if not version or version["version_number"] == 1:
        store_file(processed_data, settings.PROCESSED_BUCKET, processed_gcs_path, is_json=True)

    # 5. Embed and Index in Qdrant
    with logfire.span("Vectorizing & Indexing"):
        with logfire.span("Embed document chunks"):
            embeddings = embed_texts(chunks)
        if len(embeddings) != len(chunks):
            raise RuntimeError("Incomplete chunk embeddings")
        points = []
        for i, (chunk, vector) in enumerate(zip(chunks, embeddings)):
            points.append(models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{raw_gcs_path}/{i}") if settings.LOCAL_RAG else uuid.uuid4()),
                vector=vector,
                payload={
                    **({**version, "chunk_index": i} if version else {}),
                    "text": chunk,
                    "source": filename,
                    "source_type": source_type,
                    **({"workspace": workspace} if workspace else {}),
                    **({"raw_path": local_uri} if settings.LOCAL_RAG else
                       {"raw_gcs_path": f"gs://{settings.RAW_BUCKET}/{raw_gcs_path}"})
                }
            ))

        with logfire.span("Upsert vectors into Qdrant"):
            if settings.HYBRID:
                from app.services.retrieval.hybrid import named_points
                with logfire.span("Encode BM25 passages", chunks=len(points)):
                    named = named_points(points)
                # Keep new uploads available on the dense rollback path.
                qdrant_client.upsert(settings.DENSE_COLLECTION, points=points, wait=True)
                qdrant_client.upsert(settings.HYBRID_COLLECTION, points=named, wait=True)
            else:
                qdrant_client.upsert(collection_name=settings.QDRANT_COLLECTION, points=points)
            if version:
                from app.ingestion.publication import verify_points
                verify_points(qdrant_client, points)
        logfire.info(f"Indexed {len(points)} points to Qdrant")
        return len(points)


def process_file(file_path: str, filename: str, source_type: str, workspace: str | None = None):
    """
    Orchestrates the parsing, chunking, embedding, and indexing of a single file.
    """
    with logfire.span("Processing File", file=filename, source=source_type):
        try:
            # 1. Upload RAW file to GCS
            raw_gcs_path = f"{source_type}/{filename}"
            private_upload = settings.LOCAL_RAG and bool(workspace)
            local_uri = None
            if not private_upload:
                if settings.TOKEN_INDEX:
                    # CLI re-ingestion must not overwrite an immutable baseline or strip its tags.
                    first = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{raw_gcs_path}/0"))
                    records = qdrant_client.retrieve(settings.QDRANT_COLLECTION, ids=[first],
                                                     with_payload=True, with_vectors=False)
                    if records and records[0].payload.get("version_id"):
                        from hashlib import sha256
                        original = Path("storage/raw") / raw_gcs_path
                        if sha256(original.read_bytes()).digest() != sha256(Path(file_path).read_bytes()).digest():
                            raise ValueError("Shared document already published. Preserve the existing source.")
                        logfire.info("Skipping published baseline")
                        return
                if not settings.LOCAL_RAG:
                    local_uri = store_file(file_path, settings.RAW_BUCKET, raw_gcs_path)
            chunks = prepare_chunks(file_path, filename, private_upload)
            if chunks:
                return index_chunks(file_path, filename, source_type, workspace, chunks, local_uri)
        except Exception as e:
            logfire.error(f"Failed to process {filename}: {e}")
            if settings.LOCAL_RAG:
                raise

def run_universal_ingestion(base_dir: str, explicit_source_type: str = None, wipe: bool = False, sample: bool = False):
    """
    Automatically scans the directory.
    If it has subfolders, maps them to source_types.
    If it has no subfolders, uses the explicit_source_type or infers from the folder name.
    """
    with logfire.span("Universal Ingestion Started", base_directory=base_dir):
        if settings.HYBRID and (wipe or not qdrant_client.collection_exists(settings.HYBRID_COLLECTION)):
            raise RuntimeError("Stage the hybrid collection from the dense profile before ingesting.")
        # Handle Collection Wipe
        if wipe:
            with logfire.span("Wiping Collection"):
                if qdrant_client.collection_exists(settings.QDRANT_COLLECTION):
                    qdrant_client.delete_collection(settings.QDRANT_COLLECTION)
                    logfire.info(f"Collection {settings.QDRANT_COLLECTION} deleted")

        # Ensure Collection Exists
        if not qdrant_client.collection_exists(settings.QDRANT_COLLECTION):
            qdrant_client.create_collection(
                collection_name=settings.QDRANT_COLLECTION,
                vectors_config=models.VectorParams(size=settings.VECTOR_SIZE, distance=models.Distance.COSINE)
            )
            logfire.info(f"Created collection {settings.QDRANT_COLLECTION}")

        if sample:
            root = Path(base_dir)
            files = sorted((root / "true_data").glob("*"))
            for pattern in ("5-Level Paging*1.1*.pdf", "A NUMA API*.pdf"):
                files.append(next((root / "noisy_data").glob(pattern)))
            for path in files:
                if path.is_file() and not path.name.startswith("."):
                    count = process_file(str(path), path.name, path.parent.name.split("_")[0])
                    if not count:
                        raise ValueError(f"No chunks extracted from {path}")
                    print(path.name, count, flush=True)
            return

        # Scan for subfolders
        subdirs = [d for d in os.listdir(base_dir) if os.path.isdir(os.path.join(base_dir, d))]

        if not subdirs:
            # If no subdirs, use explicit type or infer from the base directory name
            if explicit_source_type:
                source_type = explicit_source_type
            else:
                base_name = os.path.basename(os.path.normpath(base_dir)).lower()
                source_type = "true" if "true" in base_name else "noisy" if "noisy" in base_name else "general"

            logfire.info(f"No subdirectories found, processing {base_dir} as '{source_type}'")
            process_directory(base_dir, source_type)
        else:
            for subdir in subdirs:
                source_type = "true" if "true" in subdir.lower() else "noisy" if "noisy" in subdir.lower() else subdir
                dir_path = os.path.join(base_dir, subdir)
                process_directory(dir_path, source_type)

def process_directory(dir_path: str, source_type: str):
    """
    Processes all files in a specific directory.
    """
    with logfire.span("Scanning Directory", path=dir_path, source=source_type):
        files = [f for f in os.listdir(dir_path) if os.path.isfile(os.path.join(dir_path, f))]
        logfire.info(f"Found {len(files)} files")

        for filename in files:
            file_path = os.path.join(dir_path, filename)
            process_file(file_path, filename, source_type)

if __name__ == "__main__":
    # Usage: python -m app.ingestion.processor [dir_path] [source_type] [--wipe]
    wipe_requested = "--wipe" in sys.argv
    sample = "--sample" in sys.argv
    if sample and not settings.LOCAL_RAG:
        sys.exit("--sample requires LOCAL_RAG=true")
    clean_args = [a for a in sys.argv if a not in ("--wipe", "--sample")]

    # Default to DATA/ if no path provided
    target_dir = clean_args[1] if len(clean_args) > 1 else "DATA"
    explicit_type = clean_args[2] if len(clean_args) > 2 else None

    if not os.path.exists(target_dir):
        print(f"Error: Path {target_dir} does not exist.")
        sys.exit(1)

    try:
        run_universal_ingestion(target_dir, explicit_source_type=explicit_type, wipe=wipe_requested, sample=sample)
        print("Ingestion complete")
    finally:
        if settings.LOCAL_RAG:
            from app.guardrails.frameworks import shutdown
            shutdown()
        print("Logfire flush:", logfire.force_flush())
